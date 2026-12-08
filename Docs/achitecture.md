# Movie Buddy — System Architecture

> **Derived from:** [`Docs/problemStatement.md`](problemStatement.md)  
> **Runtime & Hosting Constraints:** Python `3.11`, FastEmbed (`BAAI/bge-small-en-v1.5` ONNX — no PyTorch / no `sentence-transformers`), local persistent ChromaDB, Groq free tier (`.env` secrets), Render free web service (`512 MB` RAM, `< 5s` warm response latency).

---

## 1. High-Level System Split: Offline Ingestion vs. Online Retrieval

Movie Buddy separates heavy data cleaning and embedding generation (**Offline Ingestion**) from low-latency user query handling (**Online Retrieval**) so the deployed Render web service stays well within its **512 MB RAM** limit and responds in **under 5 seconds** once warm.

```mermaid
flowchart LR
    subgraph offline["Offline Ingestion (Build / Precompute)"]
        src["Excel Workbook<br/>Data/movie_buddy_starter_3000.xlsx<br/>3,000 Titles + 8,886 Where-to-Watch Rows"]
        clean["Phase 1: Load & Clean<br/>Normalize certificates & platform_group"]
        prep["Phase 2: Document & Metadata Prep<br/>search_text (77-1,103 chars) + Filter Fields"]
        embed["Phase 3: FastEmbed ONNX<br/>BAAI/bge-small-en-v1.5"]
        chroma["Local Persistent ChromaDB<br/>3,000 Title Vectors + Metadata"]
        wtw_store["Local Watch-Options Lookup<br/>Joined by title_id (IN, as_of 2026-11-21)"]

        src --> clean --> prep --> embed --> chroma
        clean --> wtw_store
    end

    subgraph online["Online Retrieval & Generation (Render 512 MB)"]
        ui["Web Chat UI<br/>Welcome, 4 Prompts, Cards, TMDB/JustWatch Footer"]
        guard_in["Phase 6: Input Guardrails<br/>Domain Check, Anti-Piracy, Injection Defense"]
        parse["Phase 4a: Query & Filter Parser<br/>Language, Type, Era, Length, Platform, Avoid, More Like"]
        q_embed["FastEmbed Query Encoder<br/>BAAI/bge-small-en-v1.5 (ONNX)"]
        retrieve["Phase 4b: ChromaDB Hybrid Search<br/>Vector Similarity + Metadata Filters + Relaxation"]
        enrich["Phase 4c: Enrich with Watch Data<br/>platform_group, access_type, as_of"]
        groq["Phase 5: Groq Free-Tier LLM<br/>Grounded Picks, Hook, Why It Matches, No Spoilers"]
        guard_out["Phase 6: Output Guardrails<br/>Dataset-Only Verification & Card Formatting"]

        ui --> guard_in --> parse --> q_embed --> retrieve --> enrich --> groq --> guard_out --> ui
    end

    chroma -.->|"Mounted / Bundled<br/>Read-Only at Runtime"| retrieve
    wtw_store -.->|"In-Memory / SQLite Lookup<br/>by title_id"| enrich
```

---

## 2. Offline Ingestion Architecture (Phases 1–3)

Offline ingestion runs locally or during the build step — **never** on every user request and **never** calling live TMDB or JustWatch APIs.

```mermaid
flowchart TD
    wb["Starter Workbook<br/>Data/movie_buddy_starter_3000.xlsx"]

    t_sheet["Titles Sheet<br/>3,000 rows, 39 columns<br/>2,477 Movies / 523 Series"]
    w_sheet["Where to watch Sheet<br/>8,886 rows, 7 columns<br/>Region: IN, as_of: 2026-11-21"]

    clean_t["Clean Titles Table<br/>1. Empty certification_in becomes Unknown<br/>2. Strip whitespace and unify UA / U/A<br/>3. Parse numeric year, runtime, rating<br/>4. Split multi-value tags (genres, mood, themes, watch_with, content_notes)"]
    clean_w["Clean Where-to-Watch Table<br/>1. Validate title_id joins (all 3,000 covered)<br/>2. Index by platform_group (22 groups)<br/>3. Keep access_type & as_of date"]

    doc_build["Build Indexable Documents<br/>Use prebuilt search_text column<br/>Length: 77 to 1,103 chars (avg 423)<br/>1 document = 1 title (no plot splitting)"]
    meta_build["Build Filter & Display Payloads<br/>Scalar fields: type, language, industry, era,<br/>release_year, runtime_min, seasons, certification_in,<br/>intensity, free_to_watch, rating, popularity<br/>Multi-value flags & platform_group set"]

    fe_model["FastEmbed (ONNX Runtime)<br/>BAAI/bge-small-en-v1.5<br/>Lightweight CPU inference, no PyTorch"]
    chroma_persist["ChromaDB Persistent Collection<br/>Cosine / L2 Vector Index + Metadata<br/>3,000 vectors stored on disk"]
    json_sqlite["Serialized Title & Watch Lookup<br/>Fast O(1) fetch by title_id for<br/>full card fields + Where-to-watch rows"]

    wb --> t_sheet --> clean_t
    wb --> w_sheet --> clean_w

    clean_t --> doc_build --> fe_model --> chroma_persist
    clean_t --> meta_build --> chroma_persist
    clean_t --> json_sqlite
    clean_w --> json_sqlite
```

### Key Offline Design Decisions

1. **Single-chunk-per-title strategy (Phase 2):**
   - `search_text` ranges from **77 to 1,103 characters** (average **423 characters**), so each of the 3,000 titles fits comfortably inside a single `BAAI/bge-small-en-v1.5` embedding without splitting plot overviews across chunks.
2. **Certificate normalization & safety (Phase 1):**
   - `certification_in` is empty in **1,226 of 3,000 rows** and has minor inconsistencies (`'UA '` with trailing whitespace, `'U/A'` vs `'UA'`).
   - All empty values are explicitly mapped to **`Unknown`** — never inferred as `U` or family-safe.
3. **Platform normalization via `platform_group`:**
   - The `Where to watch` sheet maps 53 raw `platform` strings into **22 clean `platform_group` values** (e.g., `Netflix`, `Amazon Prime Video`, `JioHotstar`, `ZEE5`, `SonyLIV`, `Sun NXT`, `YouTube`, `Prime Video add on`). Filtering uses `platform_group` rather than `streaming_in` alone so `Rent`, `Buy`, `Free`, `Free with ads`, and add-on channels are accurately represented.
4. **Derived & multi-value filter readiness:**
   - Comma-separated fields (`genres`, `mood`, `themes`, `watch_with`, `content_notes`) and joined `platform_group` / `access_type` values are normalized during ingestion so ChromaDB metadata filters or deterministic Python post-filters operate cleanly without string-matching ambiguity.
5. **Precomputed artifacts for low-RAM deployment:**
   - Persisting the ChromaDB directory and a compact title/watch lookup (e.g., SQLite or compact JSON/Parquet) avoids loading Excel files or computing 3,000 embeddings on Render startup.

---

## 3. Online Retrieval & Generation Architecture (Phases 4–7)

The online pipeline processes a user's natural-language prompt, enforces safety and closed-world guardrails, retrieves up to **5 matching titles**, enriches them with legal India watch options, and formats the response for the card-based UI.

```mermaid
flowchart TD
    req["User Message in Chat UI<br/>e.g. Light Kannada/Hindi friendship film,<br/>under 2 hrs, free to watch"]

    in_guard["Input Guardrail Gate<br/>1. Prompt-injection check (ignore rule overrides)<br/>2. Non-movie/series domain check: polite decline<br/>3. Piracy request check (torrents/free links): refuse and redirect"]

    intent["Query and Filter Extraction<br/>Extract structured filters:<br/>type, language/industry, era/year, length,<br/>platform_group, free_to_watch, certification_in,<br/>intensity, content_to_avoid, watch_with<br/>Detect 'more like X' seed title"]

    anchor_check{"Is query<br/>'more like X'?"}
    anchor_lookup["Resolve Seed Title in Dataset<br/>Fetch stored embedding / search_text<br/>If missing: state not in dataset"]

    q_vec["Encode Vibe Query<br/>FastEmbed BAAI/bge-small-en-v1.5 (ONNX)"]

    search["ChromaDB Semantic Search + Filter Enforcement<br/>Top-K candidates filtered by hard constraints<br/>Exclude avoided content_notes<br/>Respect certification_in (never treat Unknown as safe)"]

    hit_check{"At least 1 match<br/>found?"}
    relax["No-Match & Filter Relaxation Path<br/>Identify which strict filter(s) caused 0 results<br/>Return 'Nothing in dataset matches' +<br/>actionable filter-relaxation suggestions"]

    rank_enrich["Rank & Enrich Top 5 Picks<br/>Blend semantic similarity + rating/popularity<br/>Join Where to watch by title_id:<br/>platform_group, access_type, as_of (2026-11-21)"]

    llm["Groq Free-Tier LLM Generation<br/>Strict system prompt: use ONLY retrieved context<br/>Generate one-line 'why it matches'<br/>No spoilers (hook + overview only)"]

    out_guard["Output Verification Gate<br/>Verify every title_id, year, rating,<br/>platform_group, access_type, as_of, tmdb_url<br/>matches retrieved dataset records"]

    cards["Render UI Response<br/>Up to 5 Result Cards + TMDB Links<br/>+ Mandatory TMDB & JustWatch Footer"]

    req --> in_guard --> intent --> anchor_check
    anchor_check -->|"Yes"| anchor_lookup --> search
    anchor_check -->|"No"| q_vec --> search
    search --> hit_check
    hit_check -->|"No (0 matches)"| relax --> cards
    hit_check -->|"Yes (1-5 picks)"| rank_enrich --> llm --> out_guard --> cards
```

### Key Online Pipeline Stages

1. **Input Guardrails (Phase 6 — Pre-Retrieval):**
   - **Domain check:** Declines non-movie/series queries before hitting the LLM or vector search.
   - **Anti-piracy:** Detects requests for torrents, downloads, or free links to paid titles; refuses piracy and directs users to legal Indian platforms.
   - **Prompt-injection defense:** System instructions treat user messages as untrusted data; attempts to override dataset-only rules are ignored.
2. **Structured Filter Extraction + Vibe Encoding (Phase 4):**
   - **Hard/soft filters:** Maps user phrases to dataset fields (`language`, `industry`, `type`, `era`, `release_year`, `runtime_min`, `length_bucket`, `seasons`, `platform_group`, `free_to_watch`, `certification_in`, `intensity`, `content_notes` exclusions, `watch_with`).
   - **"More like `<title>`" flow:** Looks up the seed title inside the 3,000-title catalog first; uses its embedding/overview to find vibe-similar titles in the dataset. If the seed title is not in the dataset, Movie Buddy states so clearly rather than hallucinating.
   - **Empty-filter default:** `era` and other optional filters are only applied when requested by the user.
3. **Hybrid Retrieval & Filter Relaxation (Phase 4):**
   - Retrieves top-K vibe candidates from ChromaDB using FastEmbed cosine similarity, applies exact metadata & `Where to watch` filters, and excludes titles matching `content_to_avoid`.
   - **Safety rule on certificates:** When a user requests family-safe / kids-safe / `U`-rated content, titles with `certification_in = Unknown` are **excluded** (never assumed safe).
   - **Zero-match handling:** If strict filters yield 0 titles, Movie Buddy runs diagnostic checks (e.g., dropping one filter at a time) to tell the user *nothing in the dataset matches* and recommend which specific filter(s) to relax (such as `free_to_watch`, `platform_group`, or `runtime_min`).
4. **Grounded Generation & Output Validation (Phases 5–6):**
   - Passes only the top 5 verified title records (including `hook`, `overview`, `Where to watch` entries, `as_of`, and `tmdb_url`) to the Groq free-tier model.
   - LLM output is constrained to generating conversational framing and *"why it matches"* explanations without spoilers, while structured card fields (`title`, `type`, `release_year`, `language`, `runtime_min`/`seasons`, `rating`, `hook`, `platform_group`, `access_type`, `as_of`, `tmdb_url`) are rendered directly from verified dataset records so the model cannot fabricate metadata.

---

## 4. Data Model & Runtime Lookup Schema

```mermaid
flowchart LR
    title_rec["Titles Record (title_id)<br/>title, type, release_year, language, industry,<br/>runtime_min, seasons, rating, certification_in,<br/>intensity, watch_with, content_notes,<br/>hook, overview, tmdb_url, free_to_watch"]
    vec_rec["ChromaDB Vector Record (title_id)<br/>embedding: BAAI/bge-small-en-v1.5 (ONNX)<br/>document: search_text<br/>metadata: filterable attributes"]
    wtw_rec["Where-to-Watch Records (title_id)<br/>1-to-many rows in region IN<br/>platform_group, access_type, as_of"]

    title_rec ---|"1 : 1 join on title_id"| vec_rec
    title_rec ---|"1 : N join on title_id"| wtw_rec
```

---

## 5. Deployment, Memory & Latency Budget (Render Free Tier)

| Component | Target Resource Usage | Why It Fits Render Free Tier (512 MB RAM / < 5s Warm) |
| :--- | :--- | :--- |
| **Python Runtime & Web App** | Python `3.11` + lean web framework | Avoids heavy ML frameworks (`PyTorch`, `sentence-transformers`) |
| **FastEmbed (`BAAI/bge-small-en-v1.5`)** | ONNX Runtime CPU inference (no PyTorch / `sentence-transformers`) | Loaded **once** at app startup as a singleton to stay within the 512 MB RAM limit |
| **ChromaDB (Local Persistent)** | 3,000 title vectors + metadata on disk | Prebuilt offline so startup does zero indexing and avoids batch-embedding memory spikes |
| **Watch Options Lookup** | 8,886 India rows indexed by `title_id` | Instant O(1) dictionary / SQLite lookup with negligible memory |
| **Groq Free-Tier LLM** | External free API call via `.env` `GROQ_API_KEY` | Offloads LLM memory to Groq; fast token generation keeps total warm latency `< 5s` |

---

## 6. UI & Attribution Architecture (Phase 7)

- **Initial screen:** Welcome message explaining the 3,000-title India dataset + **4 clickable example prompt chips**.
- **Chat & Results:** Chat input box returning up to **5 structured result cards**, each displaying:
  - `title` (`Movie` or `Series`), `release_year`, `language`, `runtime_min` (or `seasons`)
  - `rating` (`/ 10`), `hook` (one-line pitch), *"Why it matches"*
  - Legal India streaming/rent/buy list (`platform_group`, `access_type`, `as_of`)
  - `tmdb_url` citation link
- **Persistent Footer:**
  > `This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability by JustWatch.`

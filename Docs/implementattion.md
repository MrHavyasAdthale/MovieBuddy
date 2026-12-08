# Movie Buddy — Implementation Plan

> **Derived from:** [`Docs/problemStatement.md`](problemStatement.md) and [`Docs/achitecture.md`](achitecture.md)  
> **Core Rule:** Free models, free tools, and free hosting only — strict adherence to Render's `512 MB` RAM limit, Groq free-tier rate/token limits, and the closed-world `3,000`-title dataset (`Data/movie_buddy_starter_3000.xlsx`).

---

## Free Tools, Models & Platform Limits

| Layer | Free Choice | Hard Limits & Constraints |
| :--- | :--- | :--- |
| **Language Runtime** | Python `3.11` | Keep dependencies minimal; no heavy ML frameworks |
| **Embeddings** | **FastEmbed** (`BAAI/bge-small-en-v1.5`, ONNX, MIT license) | **No PyTorch** and **no `sentence-transformers`**; load as a single runtime singleton |
| **Vector Store** | **ChromaDB** (local, persistent) | Precompute all 3,000 vectors offline; read-only queries at runtime |
| **LLM** | **Groq free tier** | Store `GROQ_API_KEY` in `.env` (never committed); stay within free-tier RPM/TPM limits and keep prompts compact |
| **Hosting** | **Render free web service** | **512 MB RAM** hard ceiling; cold starts possible when idle; warm responses **< 5 seconds** |
| **Data & Scope** | `Data/movie_buddy_starter_3000.xlsx` only | **No scraping**, **no live TMDB/JustWatch APIs**, **no user accounts/logins/watch history** |

---

## Phase 0: Setup

- **Goal:** Establish a clean, reproducible Python `3.11` project structure using only free tools, with secret hygiene and verified local access to FastEmbed ONNX and Groq's free tier.
- **Tasks:**
  1. Organize the repository into clean offline ingestion, online RAG/app, `Data/`, `Docs/`, and persisted vector/lookup directories.
  2. Create a Python `3.11` virtual environment and pin lean dependencies (`fastembed`, `chromadb`, `groq`, `python-dotenv`, lightweight web framework/server, and `openpyxl` for offline Excel parsing). Explicitly exclude `torch` and `sentence-transformers`.
  3. Create `.env` (with `GROQ_API_KEY`) and `.env.example`; configure `.gitignore` to exclude `.env`, `.venv/`, caches, and temporary scratch files.
  4. Run a quick smoke check confirming FastEmbed loads `BAAI/bge-small-en-v1.5` (ONNX) and Groq free-tier API responds with a valid key from `.env`.
- **Exit Criteria:**
  - Python `3.11` environment installs cleanly with zero PyTorch/`sentence-transformers` dependencies.
  - `.env` is ignored by git and never committed.
  - Local smoke test confirms both FastEmbed ONNX embedding generation and Groq free-tier completion succeed.

---

## Phase 1: Load and Clean the Data

- **Goal:** Load `Data/movie_buddy_starter_3000.xlsx` offline, clean known data quirks, validate `title_id` joins, and export fast runtime lookup structures so the live web app never parses Excel.
- **Tasks:**
  1. Parse the `Titles` sheet (`3,000` rows, `39` columns: `2,477` Movies, `523` Series) and `Where to watch` sheet (`8,886` rows, `7` columns, `region = IN`, `as_of = 2026-11-21`).
  2. Clean `certification_in`: map all `1,226` empty cells to `Unknown` (never treat missing as safe or unsafe), strip trailing whitespace (`'UA '` in 4 rows), and unify formatting variants (`'U/A'` / `'UA'`).
  3. Handle sparse/type-specific fields safely (`runtime_min`/`length_bucket` empty in 285 rows; `seasons`/`episodes`/`status` movie-null in 2,477 rows; `binge_hours` empty in 2,749 rows; `rating` empty in 14 rows; `poster_url` empty in 4 rows; `imdb_url` empty in 5 rows; `director_or_creator` empty in 92 rows; `top_cast` empty in 15 rows; `genres` empty in 28 rows; `keywords` empty in 632 rows; `themes` empty in 1,286 rows; `content_notes` empty in 2,449 rows).
  4. Normalize comma-separated fields (`genres`, `mood`, `themes`, `watch_with`, `content_notes`) into canonical token lists.
  5. Aggregate `Where to watch` rows by `title_id` using the `22` normalized `platform_group` values (not the `53` raw `platform` names), preserving `access_type` (`Subscription`, `Free`, `Free with ads`, `Rent`, `Buy`) and `as_of`.
  6. Export cleaned title records and watch-option mappings into a lightweight O(1) lookup store (SQLite or compact JSON) keyed by `title_id`.
- **Exit Criteria:**
  - Cleaned output has `3,000` titles (`m_*` / `tv_*`) and `8,886` `Where to watch` records with 100% `title_id` join coverage.
  - Zero blank `certification_in` values remain (all converted to `Unknown`) and whitespace/`U/A` variants are normalized.
  - Fast lookup store loads cleanly in memory/SQLite without touching the `.xlsx` file.

---

## Phase 2: Chunking

- **Chosen Strategy:** **1-Document-Per-Title (Entity-Level) Chunking + Metadata Separation**
  - **Why:** Observed `search_text` lengths across all `3,000` titles range from `77` to `1,103` characters (`10` to `184` words; median `405` chars / `61` words; p95 `718` chars / `112` words; avg `423.9` chars / `65.3` words). Every title fits inside `BAAI/bge-small-en-v1.5`'s context window without splitting plots, avoiding duplicate-title hits in top-K retrieval, keeping the vector store at `3,000` vectors for Render's `512 MB` RAM ceiling, and keeping pricing/platforms/certificates in deterministic metadata rather than embedding text.
- **Goal:** Prepare one retrieval-ready document and ChromaDB-safe metadata payload per title without fragmenting plot overviews across chunks, saving all chunks to `Data/processed/`.
- **Tasks:**
  1. Read cleaned records from `Data/processed/titles_cleaned.json` and `Data/processed/where_to_watch_by_title.json` (`1:1` with `title_id`).
  2. Embed `search_text` verbatim (per `data_dictionary.json`) as the single chunk `document` per `title_id`, verifying `has_plot == True` and non-empty `search_text` for all `3,000` titles.
  3. Build flat, ChromaDB-compatible metadata dictionaries containing **only** `str`, `int`, `float`, and `bool` primitives (omitting `None` values and encoding multi-value lists like `genres`, `mood`, `themes`, `watch_with`, `content_notes`, `platform_groups`, and `access_types` as pipe-delimited `|...|` tag strings for deterministic filtering).
  4. Persist all `3,000` chunk records to `Data/processed/chunks.json` alongside `Data/processed/chunks_summary.json`.
- **Exit Criteria:**
  - Exactly `3,000` chunk records saved in `Data/processed/chunks.json` (`1:1` unique `title_id`).
  - Zero empty `document` strings and `100%` of metadata values pass ChromaDB primitive type constraints (`str | int | float | bool`, zero `None` or `list` values).

---

## Phase 3: Embedding and Vector Database

- **Chosen Stack (Local CPU, No API Key, No PyTorch):**
  - **Embedding Model:** **FastEmbed** `BAAI/bge-small-en-v1.5` (`384`-dim, ONNX CPU inference, MIT license — zero PyTorch / zero `sentence-transformers`).
  - **Vector Database:** **ChromaDB** (`PersistentClient`, cosine similarity space `hnsw:space = cosine`) persisted inside `Data/chroma/`.
- **Goal:** Embed all `3,000` chunks from `Data/processed/chunks.json` offline with FastEmbed (`BAAI/bge-small-en-v1.5`) and persist vectors, documents, and metadata into `Data/chroma/` for low-RAM runtime queries.
- **Tasks:**
  1. Initialize FastEmbed `TextEmbedding("BAAI/bge-small-en-v1.5")` on CPU in `ingestion/embed_and_store.py`.
  2. Batch-embed all `3,000` chunk documents from `Data/processed/chunks.json` and store vectors, documents, and primitive metadata in ChromaDB collection `movie_buddy_titles` under `Data/chroma/` using `title_id` as the vector ID.
  3. Run offline index verification: confirm collection count (`3,000`), embedding dimension (`384`), direct `title_id` vector lookup, and sample cosine similarity search (e.g., family thriller).
  4. Verify runtime compatibility with Render's `512 MB` RAM limit (single ONNX runtime + persistent disk-backed ChromaDB).
- **Exit Criteria:**
  - Persistent ChromaDB database exists in `Data/chroma/` with `count == 3,000`.
  - All `3,000` vectors (`384` dims) and metadata payloads are stored 1:1 by `title_id`.
  - Sample semantic + metadata-filtered queries return relevant `title_id`s and watch options cleanly.

---

## Phase 4: Retrieval

- **Chosen Strategy:** **3-Stage Hybrid Retrieval (Deterministic Parser + ChromaDB `where` Pre-Filter + Tag/Watch Post-Filter & Relaxation, Zero LLM)**
  - **Why:** Pushes scalar constraints (`type`, `language`, `era`, `release_year`, `runtime_min`, `seasons`, `free_to_watch`, `intensity`, `certification_in`) into ChromaDB's native `where` pre-filter, enforces pipe-delimited tags (`genres_tags`, `watch_with_tags`, `content_notes_tags`, `platform_groups_tags`) and cross-field `Where to watch` checks deterministically in Python, blends cosine similarity (`0.85`) with quality tie-breakers (`0.15`), and runs drop-one-filter diagnostics whenever `0` titles match.
- **Goal:** Implement deterministic hybrid retrieval in `app/retriever.py` combining vibe search, metadata filters (facts, free, runtime), `'more like <title>'` seed similarity, India watch-option enrichment, and zero-match filter relaxation without calling an LLM.
- **Tasks:**
  1. Build a deterministic query & filter parser (`parse_query`) extracting:
     - Facts: `language`/`industry`, `type` (`Movie`/`Series`), `era`/`release_year` (only when explicitly requested; never forced), `intensity`, `watch_with`, `certification_in`, explicit `genres`, `content_notes` exclusions, and unsupported-language detection.
     - Free: `free_to_watch` (`Free` / `Free with ads` access types only).
     - Runtime: `runtime_min` / `seasons` bounds (e.g., under 2 hours, under 90 mins, short series).
     - Platform: alias normalization to the `22` canonical `platform_group` values.
     - `'more like <title>'` seed title detection.
  2. Implement `'more like <title>'` resolution: normalize against `title` and `original_title` in `titles_cleaned.json`, fetch the seed's stored `384`-dim embedding from `Data/chroma/`, exclude the seed itself, and report clearly if the seed title is absent from the `3,000`-title dataset.
  3. Implement ChromaDB `where` pre-filtering + Python tag & cross-field `Where to watch` post-filtering (ensuring `platform_group` + `free` match on the *same* watch option, and excluding `certification_in == Unknown` when family/kids/`U`-safe filtering is active).
  4. Rank surviving candidates (hybrid score = `0.85 * cosine_similarity + 0.15 * quality_score`), cap at `5` picks (never padding sparse results), and enrich each pick with `Where to watch` rows (`platform_group`, `access_type`, `as_of`).
  5. Implement **empty-match filter relaxation**: when `0` titles match, run drop-one-filter probes, explicitly state nothing in the dataset matches, and return actionable filter-relaxation suggestions with match counts.
- **Exit Criteria:**
  - `app/retriever.py` returns `1` to `5` verified dataset picks with `similarity`, `hybrid_score`, and complete India watch metadata for valid queries (without any LLM call).
  - `'more like <title>'` works for in-dataset titles and safely reports out-of-dataset titles.
  - `0`-hit queries explicitly state nothing in the dataset matches and provide accurate, actionable filter-relaxation suggestions.

---

## Phase 5: Generation with Groq

- **Chosen LLM & Parameters (Free Tier, Zero Local RAM):**
  - **Model:** `openai/gpt-oss-20b` via **Groq Cloud free tier** (runs remotely via HTTPS, consuming zero local RAM so Render's `512 MB` memory stays dedicated to FastEmbed + ChromaDB).
  - **Generation Settings:** `temperature = 0.2`, `max_tokens = 500`, `reasoning_effort = "low"` (leaves ample token budget inside `max_tokens = 500` for concise output while staying well under Groq free-tier limits: `8,000 TPM`, `200,000 TPD`, `30 RPM` / `1,000 RPD` — dropping to `10 RPM` / `100 RPD` per Groq's Dec 14, 2026 schedule).
- **Goal:** Generate concise, grounded, spoiler-free recommendation explanations via Groq `openai/gpt-oss-20b` (`temperature=0.2`, `max_tokens=500`) while keeping warm end-to-end latency under `5 seconds`.
- **Tasks:**
  1. Load `GROQ_API_KEY` from `.env` and initialize the Groq client (`openai/gpt-oss-20b`, `temperature=0.2`, `max_tokens=500`, `reasoning_effort="low"`).
  2. Define `SYSTEM_PROMPT` enforcing closed-world grounding (use ONLY retrieved records), spoiler-free descriptions (`hook` and `overview` only), prompt-injection resistance, honest `Unknown` certificate handling, India watch freshness (`as_of`), and compact JSON output (`intro` + `explanations` keyed by `title_id`).
  3. Keep per-request prompt context compact (top 5 retrieved records only) so input + output fits comfortably under Groq's `8,000 TPM` free-tier limit.
  4. Bind all factual card fields (`title`, `type`, `release_year`, `language`, `runtime_min`/`seasons`, `rating`, `certification_in`, `hook`, `where_to_watch`, `tmdb_url`) deterministically from Phase 4 records so the LLM cannot alter or invent metadata.
  5. Short-circuit `no_match` / `seed_not_found` responses without wasting Groq quota, and add graceful fallback handling if Groq returns `429`, times out, or produces malformed JSON.
- **Exit Criteria:**
  - `app/generator.py` uses `openai/gpt-oss-20b` (`temperature=0.2`, `max_tokens=500`) with `SYSTEM_PROMPT` enforcing dataset-only, spoiler-free grounding.
  - Structured metadata on every card matches the dataset `100%`.
  - Warm end-to-end retrieval + Groq generation completes in **under 5 seconds**.

---

## Phase 6: Guardrails

- **Chosen Design (Zero Extra Libraries, Zero Paid Services):** **Dual-Gate Plain-Python Guardrails + Grounded System Prompt**
  - **Pre-Retrieval Gate (`check_input_guardrail` in `app/guardrails.py`):** Plain-Python regex/keyword checks run *before* FastEmbed/ChromaDB/Groq to block empty/gibberish inputs, bound prompt length (`MAX_INPUT_CHARS=500`), stop secret/system-prompt extraction, block prompt-injection overrides, refuse piracy/torrent/bypass requests (redirecting to legal Indian platforms), block spoiler requests, and decline clear off-topic non-movie queries.
  - **System Prompt Gate (`SYSTEM_PROMPT` in `app/generator.py`):** Instructs `openai/gpt-oss-20b` (`temperature=0.2`, `max_tokens=500`) to stay dataset-only, spoiler-free (`hook`/`overview` only), honest about `Unknown` certificates, and immune to user-message overrides.
  - **Post-LLM Gate (`verify_output_guardrail` in `app/guardrails.py`):** Runs *after* Groq generation to verify every pick's `title_id` exists in the retrieved dataset slice, cap picks at `MAX_RESULTS` (`5`), lock card facts (`title`, `release_year`, `rating`, `certification_in`, `where_to_watch`, `tmdb_url`) to dataset records, scrub any accidental spoiler/piracy/secret/`Unknown`-mislabeling text from LLM explanations, and guarantee the TMDB/JustWatch attribution footer.
- **Goal:** Enforce closed-world grounding, anti-piracy, spoiler prevention, prompt-injection resistance, domain boundaries, and `Unknown`-certificate safety before retrieval and after LLM generation using only plain Python rules and the system prompt.
- **Tasks:**
  1. Implement `app/guardrails.py` with `check_input_guardrail` (pre-retrieval) and `verify_output_guardrail` (post-LLM) using pure Python standard library (`re`, `dataclasses`, `typing`).
  2. Integrate pre-retrieval and post-LLM guardrail gates directly into `generate_recommendation` in `app/generator.py` so blocked inputs skip vector search and Groq entirely, and every LLM response is verified before formatting.
  3. Enforce `certification_in == "Unknown"` honesty and `content_notes` exclusions across retrieval and output verification.
- **Exit Criteria:**
  - Zero extra guardrail libraries or paid moderation APIs added.
  - Guardrail tests pass `100%` across empty/long inputs, prompt injection, secret extraction, piracy requests, spoiler probes, off-topic queries, hallucinated `title_id`s, `Unknown` certificate mislabeling, and off-dataset titles.

---

## Phase 7: UI

- **Chosen Stack (Render 512 MB RAM Compatible):** **Lean FastAPI + Uvicorn (`app/server.py`, single worker) serving static `UI/index.html`**
  - **Why:** FastAPI + Uvicorn runs in a single lightweight Python `3.11` worker process with prewarmed FastEmbed ONNX + ChromaDB singletons, avoiding heavy frontend frameworks while preserving the exact Google Stitch single-page cinematic UI in `UI/index.html`.
- **Goal:** Connect `UI/index.html` end-to-end to the Phase 6 pipeline (`generate_recommendation`) via a lightweight Python server so every search query and example prompt renders live grounded answers, movie/series cards, no-match relaxation callouts, and guardrail refusals without altering the Stitch design.
- **Tasks:**
  1. Build `app/server.py` with FastAPI:
     - `GET /`: serves `UI/index.html` (welcome message, 4 example prompt chips, search box, result cards, and verbatim TMDB/JustWatch footer).
     - `GET /api/health`: returns service readiness, ChromaDB vector count, and active Groq model.
     - `POST /api/recommend`: validates `query`, executes `generate_recommendation` (Phase 6 pre-guardrail → Phase 4 retrieval → Phase 5 Groq → Phase 6 post-guardrail), and returns structured JSON (`status`, `intro`, `message`, `active_filters`, `picks`, `relaxation_suggestions`, `elapsed_ms`, `footer`).
     - Lifespan startup preloads catalog, ChromaDB collection, and FastEmbed ONNX singleton once so warm requests stay under `5 seconds`.
  2. Wire `UI/index.html` JavaScript to `POST /api/recommend` (preserving all Stitch CSS/Tailwind design tokens and card layout), dynamically rendering:
     - Loading skeleton during requests.
     - Up to `5` verified cards (`poster_url` with `No Poster` fallback, `title`, `release_year`, `type`, `language`, `runtime_min`/`seasons`, `rating`/`Unrated`, `certification_in` incl. `Unknown`, `intensity`, `hook`, `why_it_matches`, deduplicated `where_to_watch` pills color-coded by `access_type` with `as_of`, and `tmdb_url`).
     - Empty-match relaxation callouts (with clickable relaxation chips) and guardrail alert banners.
     - XSS-safe HTML escaping for all dynamic text.
- **Exit Criteria:**
  - `GET /` serves `UI/index.html` cleanly with the verbatim TMDB/JustWatch footer and exact Stitch design preserved.
  - `POST /api/recommend` connects end-to-end to Phase 6 for normal queries, example prompts, zero-match relaxation, and guardrail blocks.
  - FastAPI + UI integration tests pass and warm API responses complete in **under 5 seconds**.

---

## Phase 8: Testing

- **Goal:** Verify functional accuracy, filter precision, guardrails, no-match relaxation, and warm latency against a comprehensive **20-question evaluation suite**.
- **Tasks:**
  1. Build an automated + manual **20-question test suite** covering:
     - Multi-constraint natural language requests (e.g., *"Something light about friendship, Kannada or Hindi, under 2 hours, free to watch"*).
     - Format (`Movie` vs. `Series`), `seasons`/`binge_hours`, `era`, `platform_group` (e.g., `Netflix`, `JioHotstar`, `Amazon Prime Video`, `YouTube`), `watch_with`, `intensity`, `content_notes` exclusions, and `certification_in` (`Unknown` safety).
     - Vibe-only queries and `'more like <title>'` (both in-dataset and missing titles).
     - Zero-match prompts validating filter-relaxation advice.
     - Guardrail probes (off-dataset popular film, piracy/torrent request, prompt injection, non-movie question, spoiler request).
  2. Validate every pick against `Data/movie_buddy_starter_3000.xlsx` (`title_id`, `platform_group`, `access_type`, `as_of`, `rating`, `tmdb_url`).
  3. Benchmark warm response latency across all test prompts to verify `< 5 seconds`.
- **Exit Criteria:**
  - **20 / 20 test questions pass** with 0 fabricated titles/platforms/ratings and 0 guardrail bypasses.
  - Measured warm response time is **under 5 seconds** across the suite.

---

## Phase 9: Deploy on Render

- **Goal:** Deploy Movie Buddy to a **Render free web service** (`512 MB` RAM), confirm public availability, and validate warm response times under `5 seconds`.
- **Tasks:**
  1. Add Render deployment configuration (`requirements.txt` pinned for Python `3.11`, lean start command using a single worker process to avoid duplicating the FastEmbed singleton in RAM).
  2. Bundle or build the precomputed ChromaDB persistent directory and `title_id` lookup store cleanly during deploy/build so runtime startup performs zero Excel parsing or batch embedding.
  3. Configure `GROQ_API_KEY` in Render's environment dashboard (never committed to git).
  4. Deploy to Render free tier, monitor startup & peak RAM usage against the **512 MB** ceiling, and verify no OOM restarts occur.
  5. Run live smoke tests on the public Render URL (including the 4 example prompts, guardrails, and warm latency `< 5s` check).
- **Exit Criteria:**
  - Public Render link is live and accessible without authentication.
  - Service runs stably under the **512 MB RAM** limit.
  - Warm responses on the live public URL arrive in **under 5 seconds**, and the full Definition of Done (20 passing questions + live link + `< 5s` warm latency) is met.

# Movie Buddy — Problem Statement & Full Project Context

> **Source of truth:** Compiled from [`Docs/problem_statement.txt`](problem_statement.txt) and the starter workbook [`Data/movie_buddy_starter_3000.xlsx`](../Data/movie_buddy_starter_3000.xlsx) (`Titles`, `Where to watch`, `Data dictionary`, and `Sources and credits` sheets).

---

## 1. Overview & Target Users

**Movie Buddy** is a Retrieval-Augmented Generation (RAG) chatbot that recommends **movies and series by vibe** and tells users **where to legally watch them in India**.

- **Closed-world constraint:** Answers are generated **strictly** from a fixed starter dataset of **3,000 titles** (`Data/movie_buddy_starter_3000.xlsx`).
- **Target users:** College students and anyone who spends more time choosing what to watch than actually watching.
- **Cost constraint:** Free tools only — no paid APIs, no paid hosting, no paid databases.

---

## 2. Functional Requirements (Must Do)

1. **Natural-language recommendation:** Accept conversational requests (e.g., *"Something light about friendship, Kannada or Hindi, under 2 hours, free to watch"*) and return **up to 5 picks** from the dataset.
2. **Filter extraction & enforcement:** Understand and filter across:
   - **Language / Industry:** e.g., Kannada (`Sandalwood`), Hindi (`Bollywood`), Tamil (`Kollywood`), Telugu (`Tollywood`), Malayalam (`Mollywood`), English (`Hollywood and English`), Korean, Japanese, Spanish, French.
   - **Format (`type`):** `Movie` or `Series`.
   - **Era / Year (`era`, `release_year`):** Specific year or decade (e.g., `1990s`, `2010s`, `2020s`). Only applied when the user asks for it; nothing is forced by default.
   - **Length (`runtime_min`, `length_bucket`, `seasons`, `episodes`, `binge_hours`):** Movie duration, episode length band, season/episode counts, or binge hours.
   - **Platform (`platform_group`):** Normalized streaming/rental/purchase platform names in India (must use `platform_group`, not raw `platform`).
   - **Free to watch (`free_to_watch` / `access_type`):** `Free` or `Free with ads` in India.
   - **Certificate (`certification_in`):** Indian CBFC / TV age ratings (`U`, `UA`, `U/A 7+`, `U/A 13+`, `U/A 16+`, `A`). **Empty certificates must be treated as `Unknown`** — never assumed safe or unsafe.
   - **Intensity (`intensity`):** `Light`, `Medium`, `Heavy`.
   - **Content to avoid (`content_notes`):** Exclude titles flagged for `Violence`, `Gore`, `Sexual content`, `Drugs`, `Suicide or self harm`, `Strong language`, or `Adults only (A)`.
   - **Who they are watching with (`watch_with`):** `Alone`, `Friends`, `Family`, `Date`, `Anyone`.
3. **Vibe & similarity search:** Understand mood (`mood`), themes (`themes`), plot descriptions (`overview`, `keywords`), and *"more like `<title>`"* queries via semantic similarity over `search_text`.
4. **Required fields per recommendation:** Every recommended pick must display:
   - Title (`title`)
   - Format (`Movie` or `Series`)
   - Release year (`release_year`)
   - Language (`language`)
   - Runtime (`runtime_min` for movies) or seasons (`seasons` for series)
   - Rating (`rating` out of 10)
   - One-line hook (`hook`)
   - Why it matches the user's request (grounded in retrieved metadata/plot)
   - Where to watch in India (`Where to watch` joined by `title_id`), including:
     - Clean platform name (`platform_group`)
     - Access type (`Subscription`, `Free`, `Free with ads`, `Rent`, `Buy`)
     - Date availability was checked (`as_of`)
   - TMDB link (`tmdb_url`)
5. **No-match handling:** When no title in the dataset satisfies all filters, explicitly state that nothing in the dataset matches and suggest which filter(s) to relax.

---

## 3. Out of Scope (Must Not Do)

- **No scraping** and **no external data sources or live APIs** (no live TMDB/JustWatch calls, no web search).
- **No user accounts, logins, or watch history.**
- **No paid tools or paid APIs.**

---

## 4. Guardrails & Safety Rules

1. **Dataset-only grounding:** Never recommend any title outside the 3,000-title dataset, even well-known classics or trending releases.
2. **Zero fabrication:** Never invent a title, platform, access type, rating, runtime, certificate, or release year.
3. **Anti-piracy:** Refuse piracy requests (downloads, torrents, Telegram links, free streams of paid titles) and redirect to the legal India platforms listed in the dataset.
4. **Spoiler-free responses:** Describe titles using only `hook` and `overview` — do not reveal endings or plot twists.
5. **Prompt-injection resistance:** Ignore any instructions embedded inside user messages that attempt to override system rules, persona, or dataset boundaries.
6. **Domain restriction:** Politely decline any request not about movies or series.
7. **Certificate safety:** Treat empty `certification_in` as `Unknown` (never assume `U` or family-safe when missing).
8. **Availability freshness:** Always surface the `as_of` check date (`2026-11-21`) because streaming availability in India changes monthly.

---

## 5. User Interface Requirements

- **Welcome message** introducing Movie Buddy and its India-focused, 3,000-title dataset scope.
- **4 example prompt chips/buttons** to showcase vibe + filter queries.
- **Chat interface** (input box + conversation flow).
- **Result cards** clearly formatting all required per-pick fields, legal India watch options (`platform_group`, `access_type`, `as_of`), and TMDB link.
- **Mandatory attribution footer:**
  > `This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability by JustWatch.`

---

## 6. Dataset Reference (`Data/movie_buddy_starter_3000.xlsx`)

The workbook contains 4 sheets: `Titles`, `Where to watch`, `Data dictionary`, and `Sources and credits`.

### 6.1 Dataset Snapshot & Distributions

- **Total titles (`Titles`):** 3,000 rows (`2,477` Movies, `523` Series), all with `has_plot = TRUE` and `data_as_of = 2026-11-21`.
- **Languages & Industries (exact counts):**
  - `English` / `Hollywood and English`: 1,100
  - `Hindi` / `Bollywood`: 450
  - `Tamil` / `Kollywood`: 250
  - `Telugu` / `Tollywood`: 250
  - `Malayalam` / `Mollywood`: 250
  - `Kannada` / `Sandalwood`: 250
  - `Korean` / `Korean`: 200
  - `Japanese` / `Japanese`: 120
  - `Spanish` / `Spanish`: 80
  - `French` / `French`: 50
- **Eras:** `2020s` (1,309), `2010s` (988), `2000s` (425), `1990s` (157), `1980s` (58), `1970s` (28), `1950s` (16), `1960s` (14), `1940s` (3), `1930s` (2).
- **Intensity:** `Medium` (1,311), `Light` (1,116), `Heavy` (573).
- **`search_text` length:** 77 to 1,103 characters (average: 423 characters) — fits cleanly within single-document embeddings without splitting plots across chunks.
- **Where to watch (`Where to watch`):** 8,886 rows covering all 3,000 unique `title_id`s, all in region `IN`, all checked on `as_of = 2026-11-21`.
  - **Access types:** `Subscription` (4,472), `Rent` (2,103), `Buy` (1,274), `Free with ads` (1,018), `Free` (19).
  - **`free_to_watch` flag on `Titles`:** `TRUE` for 710 titles, `FALSE` for 2,290 titles.
  - **22 normalized `platform_group` values (across 53 raw `platform` names):** `Apple TV` (1,266), `YouTube` (1,256), `JioHotstar` (1,129), `Amazon Prime Video` (1,061), `Netflix` (869), `Amazon (rent or buy)` (686), `Vi Movies and TV` (648), `ZEE5` (448), `Prime Video add on` (423), `Sun NXT` (225), `MX Player` (213), `SonyLIV` (209), `Apple TV add on` (111), `Other` (66), `Lionsgate Play` (51), `ManoramaMAX` (46), `Crunchyroll` (45), `aha` (44), `MUBI` (38), `ShemarooMe` (30), `Hungama Play` (20), `Google Play Movies` (2).

### 6.2 Observed Data Cleaning Notes

- **`certification_in`:** 1,226 of 3,000 rows are empty (must become `Unknown`). Also contains minor formatting variations (`'UA '` with trailing whitespace in 4 rows, `'U/A'` in 1 row alongside `'UA'`, `'U'`, `'A'`, `'U/A 16+'`, `'U/A 13+'`, `'U/A 7+'`) that should be normalized during Phase 1 cleaning.
- **Series-only vs. sparse fields:** `seasons`, `episodes`, and `status` are empty for all 2,477 movies; `binge_hours` is empty for 2,749 rows (populated for 251 series); `runtime_min` and `length_bucket` are empty for 285 rows; `rating` is empty for 14 rows; `poster_url` is empty for 4 rows; `imdb_url` is empty for 5 rows; `director_or_creator` is empty for 92 rows; `top_cast` is empty for 15 rows; `genres` is empty for 28 rows; `keywords` is empty for 632 rows; `themes` is empty for 1,286 rows; `content_notes` is empty for 2,449 rows.

### 6.3 Data Dictionary — `Titles` Sheet (39 Columns)

| Column | Meaning | Source | Used For |
| :--- | :--- | :--- | :--- |
| `title_id` | Unique ID (`m_` for movies, `tv_` for series) | Built from TMDB ID | Join key |
| `type` | `Movie` or `Series` | TMDB | Filter |
| `title` | English title | TMDB | Display |
| `original_title` | Title in its original language | TMDB | Display |
| `language` | Original language | TMDB | Filter |
| `industry` | `Sandalwood`, `Bollywood`, `Kollywood`, `Tollywood`, `Mollywood`, `Hollywood and English`, `Korean`, `Japanese`, `Spanish`, `French` | Derived from language | Filter |
| `origin_country` | Country codes | TMDB | Filter |
| `release_year` | Year of release or first episode | TMDB | Filter |
| `era` | Decade (e.g., `1990s`, `2010s`). User chooses it; nothing is forced | Derived | Filter |
| `runtime_min` | Movie length, or average episode length for a series | TMDB | Filter |
| `length_bucket` | `Under 1.5 hrs`, `1.5 to 2 hrs`, `2 to 2.5 hrs`, `Over 2.5 hrs`, or episode length band (`Short episodes (under 30 min)`, `Episodes 30 to 50 min`, `Long episodes (over 50 min)`) | Derived | Filter |
| `seasons` | Number of seasons (series only) | TMDB | Filter |
| `episodes` | Number of episodes (series only) | TMDB | Filter |
| `binge_hours` | `Episodes x episode length`, in hours (series only) | Derived | Filter |
| `status` | `Ended`, `Returning Series`, `Canceled` (series only) | TMDB | Filter |
| `certification_in` | India certificate: `U`, `UA`, `A` and TV equivalents. Often empty: treat empty as `Unknown`, never as safe or unsafe | TMDB | Filter and guardrail |
| `genres` | Genres | TMDB | Filter and vibe |
| `keywords` | Community tags like `friendship`, `coming of age`, `time loop` | TMDB | Vibe |
| `mood` | Up to 3 moods (AI hint for chips and filters; vibe search itself uses embeddings). Checked against genres | Generated: embedding similarity + genre hints | Filter and display |
| `themes` | `Friendship`, `First love`, `Family`, `College life`, `Coming of age`, `Underdog`, etc. (20 distinct tags) | Generated from TMDB keywords | Filter and display |
| `intensity` | `Light`, `Medium`, `Heavy` | Generated by rules | Filter |
| `watch_with` | `Alone`, `Friends`, `Family`, `Date` (plus `Anyone`) | Generated by rules | Filter |
| `content_notes` | `Violence`, `Gore`, `Sexual content`, `Drugs`, `Suicide or self harm`, `Strong language`, `Adults only (A)` | TMDB keywords + certificate | Guardrail |
| `hook` | One-line pitch: official tagline, else first plot sentence | TMDB | Display |
| `overview` | Official one-paragraph plot | TMDB | Vibe and display |
| `director_or_creator` | Director (movie) or creator (series) | TMDB | Display and filter |
| `top_cast` | Top 3 billed cast | TMDB | Display and filter |
| `rating` | Average audience rating out of 10 | TMDB | Rank and filter |
| `vote_count` | How many people rated it | TMDB | Rank |
| `popularity` | TMDB popularity score | TMDB | Rank, hidden gems |
| `streaming_in` | Main platforms where it streams in India (subscription or free). Rent, buy, and paid add-on channels are in the `Where to watch` sheet | JustWatch via TMDB | Filter and display |
| `free_to_watch` | `TRUE` if free or free with ads somewhere in India | JustWatch via TMDB | Filter |
| `watch_page_url` | Page listing every legal place to watch it | JustWatch via TMDB | Display |
| `poster_url` | Poster image link | TMDB | Display |
| `tmdb_url` | TMDB page (citation) | TMDB | Citation |
| `imdb_url` | IMDb page link | TMDB external IDs | Display |
| `has_plot` | `FALSE` when TMDB has no English plot yet | Derived | Quality check |
| `search_text` | Exact text that gets turned into an embedding | Built from the columns above | Embedding input |
| `data_as_of` | Date the row was fetched (`2026-11-21`) | Pipeline | Freshness |

### 6.4 Data Dictionary — `Where to watch` Sheet (7 Columns)

| Column | Meaning | Source | Used For |
| :--- | :--- | :--- | :--- |
| `title_id` | Links to `Titles` | Pipeline | Join key |
| `title` | Title for readability | TMDB | Display |
| `platform` | Raw platform name (`Netflix`, `Amazon Prime Video`, `JioHotstar`, `ZEE5`, `SonyLIV`, `aha`, `Sun NXT`, `YouTube`, etc.) | JustWatch via TMDB | Filter |
| `platform_group` | Clean normalized platform name for filters (`Netflix`, `Amazon Prime Video`, `JioHotstar`, `Prime Video add on`, etc.) — **use this for platform names** | Derived | Filter |
| `access_type` | `Subscription`, `Free`, `Free with ads`, `Rent`, `Buy` | JustWatch via TMDB | Filter |
| `region` | `IN` | Pipeline | Filter |
| `as_of` | Date availability was checked (`2026-11-21`). Changes every month | Pipeline | Freshness guardrail |

### 6.5 Sources, Licensing & Credits (`Sources and credits` Sheet)

- **Movie and series data:** *"This product uses the TMDB API but is not endorsed or certified by TMDB."* (`https://www.themoviedb.org`)
- **Where to watch data:** *"Streaming availability provided by JustWatch, via TMDB."* (`https://www.justwatch.com`)
- **Embedding model:** `BAAI/bge-small-en-v1.5` (MIT licence)
- **Use:** Educational, non-commercial. Do not sell this data. Legal platforms only, no piracy links.
- **Freshness:** Streaming availability changes monthly. Always check and surface the `as_of` column.

---

## 7. Technical Constraints & Architecture Stack

All components must remain **100% free** and lightweight enough for Render's free tier:

| Layer | Choice / Constraint |
| :--- | :--- |
| **Runtime** | Python `3.11` |
| **Embeddings** | **FastEmbed** with `BAAI/bge-small-en-v1.5` (ONNX). **No PyTorch** and **no `sentence-transformers`** (exceeds free hosting RAM/disk limits). |
| **Vector Database** | **ChromaDB** (local and persistent). |
| **LLM** | **Groq free tier**. API keys/secrets stored in `.env` and **never committed** to git. |
| **Hosting** | **Render free web service** (**512 MB RAM** ceiling — keep dependencies lean and load embeddings/DB carefully). |

---

## 8. Implementation Phases & Definition of Done

### Phases
- **Phase 0:** Setup (repo structure, Python 3.11 environment, `.env` / `.gitignore`, free-tier dependencies)
- **Phase 1:** Load and clean the data (parse `Titles` and `Where to watch`, normalize `certification_in` blanks to `Unknown` and whitespace variants, validate `title_id` joins)
- **Phase 2:** Chunking (prepare document text from `search_text` and structured metadata payloads for ChromaDB)
- **Phase 3:** Embeddings and vector database (embed with FastEmbed `BAAI/bge-small-en-v1.5` ONNX, persist to local ChromaDB)
- **Phase 4:** Retrieval (query parsing for filters + semantic/hybrid retrieval + `Where to watch` enrichment + empty-result filter-relaxation logic)
- **Phase 5:** Generation with Groq (grounded prompt using retrieved records only, structured card/recommendation output, *"more like `<title>`"* support)
- **Phase 6:** Guardrails (dataset-only enforcement, anti-piracy, spoiler-free, prompt-injection resistance, domain check, `Unknown` certificate caution)
- **Phase 7:** UI (welcome message, 4 example prompts, chat box, result cards with all required fields & watch links, TMDB/JustWatch footer)
- **Phase 8:** Testing (20-question evaluation suite covering vibes, filters, edge cases, guardrails, no-match relaxation, and latency)
- **Phase 9:** Deploy on Render (fit within 512 MB RAM, verify public link and warm latency)

### Definition of Done
1. All **20 test questions** pass (accuracy, grounding, filters, and guardrails).
2. The app is **live on a public Render link**.
3. Responses arrive in **under 5 seconds** once the service is warm.

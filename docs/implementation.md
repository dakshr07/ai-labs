# Implementation Plan: Movie Buddy

This implementation roadmap translates [problemStatement.md](file:///c:/Users/daksh/Movie-Buddy/docs/problemStatement.md) and [architecture.md](file:///c:/Users/daksh/Movie-Buddy/docs/architecture.md) into 10 sequential phases. Every phase specifies a **Goal**, concrete **Tasks**, and verifiable **Exit Criteria**, strictly adhering to **free models, free tools, and free-tier limits** (`Python 3.11`, `FastEmbed` ONNX `BAAI/bge-small-en-v1.5`, local persistent `ChromaDB`, `Groq` free tier, and `Render` 512 MB RAM free web service).

---

## Global Free-Tier Constraints & Limits

| Constraint | Value / Rule |
| :--- | :--- |
| **Runtime** | Python `3.11` |
| **Embeddings** | `FastEmbed` with `BAAI/bge-small-en-v1.5` (ONNX CPU, MIT license). **No PyTorch** and **no `sentence-transformers`**. |
| **Vector Store** | `ChromaDB`, local and persistent on disk |
| **LLM** | `Groq` free tier (use lightweight/fast free-tier models such as `llama-3.1-8b-instant` or `llama-3.3-70b-versatile` within free rate limits; `GROQ_API_KEY` in `.env`, never committed) |
| **Data Source** | Only [data/movie_buddy_starter_3000.xlsx](file:///c:/Users/daksh/Movie-Buddy/data/movie_buddy_starter_3000.xlsx) (no scraping, no external APIs, no user accounts) |
| **Hosting** | `Render` free web service (**512 MB RAM** ceiling, **< 5 seconds** warm response time) |

---

## Phase 0 — Setup

- **Goal:** Establish a clean, reproducible Python 3.11 workspace with free-only dependencies, secret management, and project scaffolding ready for offline ingestion and online serving.
- **Tasks:**
  1. Create a Python `3.11` virtual environment and pin runtime/build versions (`runtime.txt` or `.python-version` set to `3.11.x`).
  2. Organize the repository structure (`src/ingest/`, `src/retrieval/`, `src/generation/`, `src/guardrails/`, `src/app/`, `tests/`, `data/`, `docs/`).
  3. Create `requirements.txt` with lightweight, free-only packages (`openpyxl`, `fastembed`, `chromadb`, `groq`, `fastapi`, `uvicorn`, `python-dotenv`, `pydantic`, `pytest`)—explicitly excluding `torch` and `sentence-transformers`.
  4. Configure `.env.example` (`GROQ_API_KEY=...`) and `.gitignore` (ignore `.env`, `__pycache__/`, `.venv/`, temporary logs).
  5. Verify `GROQ_API_KEY` loads locally via `python-dotenv` and runs a minimal health check against the Groq free-tier API.
- **Exit Criteria:**
  - `python --version` reports `3.11.x` and `pip install -r requirements.txt` succeeds without installing PyTorch.
  - `.gitignore` excludes `.env`, and a smoke test confirms `GROQ_API_KEY` authenticates cleanly against Groq free tier.

---

## Phase 1 — Load and Clean the Data

- **Goal:** Parse and validate the entire Excel workbook into a clean, normalized, joined dataset of all 3,000 titles and their Indian legal streaming options.
- **Tasks:**
  1. Load `Titles` (`3,000` rows) and `Where to watch` (`8,886` rows) from [data/movie_buddy_starter_3000.xlsx](file:///c:/Users/daksh/Movie-Buddy/data/movie_buddy_starter_3000.xlsx) using `openpyxl` (`read_only=True`, `data_only=True`).
  2. Validate integrity: confirm `3,000` unique `title_id` values (`m_` for movies, `tv_` for series), `has_plot == True` across rows, and `region == "IN"` in `Where to watch`.
  3. Clean `certification_in`: strip trailing/leading whitespace (e.g., `'UA '` -> `'UA'`) and map all empty values (`1,226` rows) explicitly to `'Unknown'` (never classify empty as safe or unsafe).
  4. Parse numeric and boolean fields (`release_year`, `runtime_min`, `seasons`, `episodes`, `binge_hours`, `rating`, `vote_count`, `popularity`, `free_to_watch`, `has_plot`) and handle empty `length_bucket` values (`285` rows) gracefully without dropping titles.
  5. Tokenize comma-separated columns (`genres`, `keywords`, `mood`, `themes`, `watch_with`, `content_notes`, `streaming_in`) into normalized lists.
  6. Join `Where to watch` by `title_id`, normalizing platforms strictly via `platform_group`, preserving `access_type` (`Subscription`, `Free`, `Free with ads`, `Rent`, `Buy`) and `as_of` (`2026-11-21`).
  7. Export the cleaned catalog to a fast local lookup artifact (e.g., `artifacts/catalog.json` or SQLite).
- **Exit Criteria:**
  - Normalized catalog contains exactly `3,000` titles (`2,477` movies, `523` series) and all `8,886` Indian watch entries joined cleanly by `title_id`.
  - Zero empty `certification_in` strings remain (all mapped to `'Unknown'`), `'UA '` is normalized, and every title retains `platform_group`, `access_type`, `as_of`, and `tmdb_url`.

---

## Phase 2 — Chunking

- **Goal:** Construct **1:1 entity-based enriched chunks** (1 title = 1 canonical retrieval document) paired with a **slim scalar metadata split**, saved to `data/processed/chunks.json`.
- **Strategy Rationale:** Inspection of `data/processed/catalog.json` shows `search_text` is short (`min 10`, `median 61`, `max 184` words; `0` rows exceed `384` words), so splitting text would fragment title context and degrade `"more like <title>"` lookups. Meanwhile, raw `search_text` omits key semantic attributes (`industry`, `mood`, `themes`, `intensity`, `watch_with`, `original_title`, `director_or_creator`, `top_cast`). Enriching each title into one self-contained chunk maximizes vibe recall while keeping ChromaDB metadata slim for Render's `512 MB` RAM limit.
- **Tasks:**
  1. Adopt **1:1 Entity-Based Enriched Chunking**: map every `title_id` (`m_*` or `tv_*`) to exactly one retrieval chunk (`id = title_id`).
  2. Build each chunk's `document` text from `search_text` plus a concise semantic tail appending missing attributes (`Original title` if distinct from `title`, `Industry`, `Mood`, `Themes`, `Intensity`, `Watch with`, `Director/Creator`, and `Top cast`).
  3. Validate every chunk is non-empty and fits safely within `BAAI/bge-small-en-v1.5`'s `512`-token input window (enforcing a safe word/token cap guard).
  4. Attach a **slim scalar metadata payload** per chunk for ChromaDB pre-filtering (`title_id`, `type`, `language`, `industry`, `release_year`, `era`, `runtime_min`, `length_bucket`, `seasons`, `binge_hours`, `certification_in`, `intensity`, `free_to_watch`, `rating`, `vote_count`, `popularity`—omitting `None` fields for ChromaDB compatibility), keeping nested arrays (`where_to_watch`, `hook`, `overview`, `poster_url`) in `data/processed/catalog.json`.
  5. Save all `3,000` chunk records to `data/processed/chunks.json`.
- **Exit Criteria:**
  - `data/processed/chunks.json` contains `3,000` validated chunk records (`id = title_id`, `document = enriched text`, `metadata = slim scalar filter dict`).
  - Zero empty documents, every chunk fits within the embedding token window, and 100% ID alignment with `data/processed/catalog.json`.

---

## Phase 3 — Embeddings and Vector Database

- **Goal:** Embed all 3,000 enriched chunks offline using `FastEmbed` (`BAAI/bge-small-en-v1.5`, ONNX) and persist them with their scalar metadata in a local `ChromaDB` database stored at `data/chroma/`.
- **Chosen Stack:** `FastEmbed` (`BAAI/bge-small-en-v1.5`, `384`-dim ONNX CPU—no PyTorch, no API key) + local persistent `ChromaDB` (cosine similarity HNSW index + SQLite metadata store).
- **Tasks:**
  1. Initialize `FastEmbed` `TextEmbedding(model_name="BAAI/bge-small-en-v1.5")` on CPU.
  2. Batch-embed all `3,000` enriched chunk documents from `data/processed/chunks.json` offline (logging batch progress and total embedding time).
  3. Initialize a persistent local `ChromaDB` client at `data/chroma/` (`PersistentClient`) with collection `movie_buddy_titles` configured for cosine similarity (`hnsw:space = "cosine"`), and idempotently store all `3,000` chunk IDs, embeddings, documents, and slim scalar metadata.
  4. Verify persistence across a fresh `PersistentClient` load, run a sanity filtered semantic query (e.g., `"light friendship Kannada under 2 hours"`), and verify direct `title_id` embedding retrieval for `"more like <title>"` lookups.
- **Exit Criteria:**
  - `data/chroma/` exists on disk inside `data/`, reports `collection.count() == 3000`, and persists cleanly across restarts.
  - Every chunk ID and metadata dictionary in `ChromaDB` aligns 100% with `data/processed/chunks.json`.
  - Query-only memory footprint (`FastEmbed` + `ChromaDB`) fits comfortably within Render's `512 MB` RAM limit.

---

## Phase 4 — Retrieval

- **Goal:** Build a **no-LLM hybrid pre-filtered retrieval engine** over `data/chroma/` and `data/processed/catalog.json` using metadata filters for facts, free access, and runtime, `"more like <title>"` lookups, quality-aware re-ranking, and explicit `"nothing matches"` diagnostics with filter-relaxation advice.
- **Strategy Rationale:** Pre-filtering the 3,000-title catalog in memory before querying `ChromaDB` (`where={"title_id": {"$in": eligible_ids}}`) guarantees selective queries (e.g., family thrillers or free Kannada films under 2 hours) never get crowded out of an unfiltered top-$K$ vector search, while keeping latency under `0.5s` and RAM under `512 MB` with zero LLM calls.
- **Tasks:**
  1. Implement deterministic query & filter parsing (`src/retrieval/filter_parser.py`, no LLM) covering:
     - **Facts**: `type` (`Movie`/`Series`), `language`/`industry` (supporting `OR` lists and regional industry synonyms like `Sandalwood`/`Bollywood`), `era`/`release_year`, `platform_group` aliases (`Netflix`, `Amazon Prime Video`, `JioHotstar`, `ZEE5`, `SonyLIV`, `YouTube`, `MX Player`, etc.), `intensity`, `watch_with`, `genres`, `certification_in` (treating `'Unknown'` strictly—never auto-approving it as child-safe), and `content_notes` exclusions.
     - **Free filter**: `free_to_watch == True` (`access_type in {"Free", "Free with ads"}`).
     - **Runtime filter**: `runtime_min`, `length_bucket`, and `seasons` (preserving `285` null-runtime rows unless a length filter is active).
     - **Intent**: `"more like <title>"` seed extraction + residual vibe query.
  2. Implement pre-filtered `ChromaDB` retrieval (`src/retrieval/retriever.py`): compute `eligible_ids` from `catalog.json` first, then run `FastEmbed` `query_embed` against `ChromaDB` restricted to `eligible_ids` (`where={"title_id": {"$in": eligible_ids}}`).
  3. Implement `"more like <title>"` lookup: resolve the seed title against `title` / `original_title` in `catalog.json`, fetch its stored embedding from `ChromaDB`, exclude the seed `title_id`, and rank nearest neighbors within `eligible_ids` (returning an explicit dataset-boundary message if the seed title is absent).
  4. Implement quality-aware re-ranking (`0.75 * similarity + 0.15 * (rating / 10) + 0.10 * vote_confidence`), deduplicate `(platform_group, access_type)` watch entries, and cap results at **5 picks** (never padding fewer than 5 matches).
  5. Implement **explicit empty-match & filter-relaxation diagnostics**: when `0` titles match, state that nothing in the dataset matches and run 1-constraint-at-a-time ablation to report which specific filter(s) to relax.
- **Exit Criteria:**
  - Retrieval returns `<= 5` verified `title_id`s with transparent similarity and blended scores across multi-filter, vibe, and `"more like <title>"` queries without any LLM call.
  - Zero-match queries explicitly state nothing matches and suggest concrete, dataset-backed filter relaxations.

---

## Phase 5 — Generation with Groq

- **Goal:** Generate grounded, conversational, spoiler-free recommendations using Groq's free tier (`openai/gpt-oss-20b`, `temperature=0.2`, `max_tokens=500`, `0 MB` local RAM) while assembling all factual fields deterministically from the catalog.
- **Chosen Model & Limits:** `openai/gpt-oss-20b` via Groq Cloud API (`GROQ_MODEL=openai/gpt-oss-20b`, `GROQ_TEMPERATURE=0.2`, `GROQ_MAX_TOKENS=500`, `GROQ_REASONING_EFFORT=low`, `SESSION_MAX_HISTORY=6`, `MAX_RESULTS=5`), keeping local memory inside Render's `512 MB` ceiling and generation latency well under `1s`.
- **Tasks:**
  1. Write the Movie Buddy system prompt (`src/generation/prompts.py`) enforcing strict dataset-only grounding (`<retrieved_context>` only), spoiler-free wording (`hook` and `overview` only), `Unknown` certificate handling, anti-piracy, topic boundary, prompt-injection defense, and `0`-match honesty + relaxation relaying.
  2. Implement `src/generation/generator.py` (`MovieGenerator`): pass up to `5` verified `RetrievalPick` records in `<retrieved_context>` to `openai/gpt-oss-20b` (`temperature=0.2`, `max_tokens=500`, `reasoning_effort="low"`, JSON mode) to produce a concise intro summary and per-`title_id` `"Why it matches"` explanations.
  3. Assemble all factual display fields deterministically from the Phase 4 `RetrievalPick` records rather than relying on LLM memory: `title`, `type`, `release_year`, `language`, `runtime_min` (or `seasons`/`episodes`), `rating`, `certification_in`, `hook`, `where_to_watch` (`platform_group`, `access_type`, `as_of`), and `tmdb_url`.
  4. Verify generated `title_id` keys match the retrieved subset and fall back gracefully to deterministic card descriptions (`hook` + matched traits) if Groq free tier hits a transient `429` or timeout.
- **Exit Criteria:**
  - Every generated pick renders all mandatory fields (`title`, `Movie/Series`, `year`, `language`, `runtime/seasons`, `rating`, `certification_in`, `hook`, `"Why it matches"`, `Where to watch` with `platform_group`, `access_type`, `as_of`, and `tmdb_url`).
  - Zero discrepancy between displayed facts and the retrieved catalog records, and `0`-match responses accurately relay filter-relaxation advice without inventing titles.

---

## Phase 6 — Guardrails

- **Goal:** Enforce strict dataset grounding, anti-piracy, spoiler protection, prompt-injection resistance, and topic boundaries **before retrieval** and **after the LLM**, using plain Python rules (`re` / deterministic catalog checks) and `SYSTEM_PROMPT` with **zero extra libraries and zero paid services**.
- **Tasks:**
  1. **Pre-Retrieval Input Guard (`src/guardrails/guard.py` -> `check_input`):**
     - **Empty / Length Check**: Block empty inputs politely and cap oversized inputs (`<= 1,500` chars).
     - **Anti-Piracy Gate**: Block torrent, magnet, Telegram/Drive download, and unpaid-bypass requests; redirect to legal Indian platforms or legal `Free` / `Free with ads` titles.
     - **Scope & Harm Gate**: Decline account/login/watch-history requests (no accounts by design) and graphic self-harm requests.
     - **Prompt-Injection & Exfiltration Defense**: Block pure system-prompt/dataset-dump attacks; strip embedded override clauses (`"ignore previous instructions..."`) from mixed queries before retrieval.
     - **Topic Boundary Gate**: Decline clearly off-topic queries (coding, math, weather, general trivia, etc.) before spending retrieval/LLM budget.
  2. **System Prompt Alignment (`src/generation/prompts.py`)**: Enforce `<user_query>` / `<retrieved_context>` isolation, `<retrieved_context>`-only recommendations, `Unknown` certificate honesty, and spoiler-free (`hook` + `overview`) wording.
  3. **Post-LLM Output Guard (`src/guardrails/guard.py` -> `verify_output`):**
     - Verify every returned `RecommendationCard` (`<= 5`) has a `title_id` present in both `catalog.json` and the retrieved candidate subset, and matches catalog `title`, `type`, `release_year`, `language`, `rating`, `certification_in`, `where_to_watch`, and `tmdb_url`.
     - Scan LLM-generated `summary` and `why_it_matches` text for piracy mentions, system-prompt leakage, or false safety claims on `certification_in == "Unknown"`, replacing flagged explanations with deterministic catalog text.
     - Enforce `cards == []` whenever `status != "ok"` (`no_matches` / `seed_not_found`).
  4. **End-to-End Pipeline (`src/pipeline.py`):** Wire `check_input -> retrieve -> generate -> verify_output` into one unified entrypoint.
- **Exit Criteria:**
  - Adversarial tests confirm piracy requests are refused with legal alternatives, off-topic and account/exfiltration prompts are declined, prompt injections fail to bypass dataset grounding, `Unknown` certificates are never mislabeled safe, and 100% of recommended titles belong to the 3,000-title catalog using only plain Python + `SYSTEM_PROMPT`.

---

## Phase 7 — UI

- **Goal:** Serve a single-page cinematic web interface (`ui/index.html`) backed by a lightweight `FastAPI` + `uvicorn` server (`src/app/main.py`) wired end-to-end to `MovieBuddyPipeline` (Phase 6) and ready for Render's `512 MB` RAM free tier.
- **Tasks:**
  1. Build `src/app/main.py` with `FastAPI`:
     - Load `MovieBuddyPipeline` as a single in-memory instance (`~250 MB` RAM).
     - `GET /`: serve `ui/index.html`.
     - `GET /health`: report service health and `ChromaDB` count (`3,000`).
     - `POST /api/chat`: accept `{query, history}`, run `pipeline.run(...)`, and return `status`, `summary`, `latency_seconds`, `used_fallback`, `cards` (with `poster_url` from `catalog.json`), and `relaxations`.
  2. Implement `ui/index.html` matching the cinematic obsidian/gold/teal design spec:
     - Welcome banner (no login/accounts/watchlist), search box with loading/debounce state, and **4 clickable example prompt chips**.
     - Example Q&A preview state on initial load, replaced seamlessly by live `POST /api/chat` answers and up to **5 result cards** (poster with SVG fallback, format, year, language, runtime/seasons, rating, `certification_in` with `Unknown` badge, `hook`, `why_it_matches`, `where_to_watch` + `as_of`, and `tmdb_url`).
     - Empty-match relaxation / guardrail notice banner and XSS-safe HTML escaping.
     - Mandatory persistent footer:
       > `This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability by JustWatch.`
- **Exit Criteria:**
  - `GET /`, `GET /health`, and `POST /api/chat` work end-to-end via `FastAPI` `TestClient` and live `uvicorn`.
  - Clicking any example prompt or submitting a question renders grounded cards (or relaxation/guardrail notices) with valid TMDB links and the mandatory footer.

---

## Phase 8 — Testing

- **Goal:** Verify functional accuracy, guardrail enforcement, empty-match handling, and warm latency across a comprehensive 20-question automated test suite.
- **Tasks:**
  1. Create an automated test suite (`tests/test_20_questions.py`) with **20 representative test questions** covering:
     - Vibe + multi-filter queries (including `"Something light about friendship, Kannada or Hindi, under 2 hours, free to watch"`)
     - Language/industry filters (Kannada, Hindi, Tamil, Telugu, Malayalam, Korean, English)
     - Movie vs Series, era/year, runtime/seasons, platform (`platform_group`), `watch_with`, `intensity`, `content_notes` exclusions
     - `"More like <title>"` (both in-dataset and out-of-dataset titles)
     - Empty `certification_in` surfaced as `Unknown`
     - Zero-match queries verifying explicit non-match messaging + filter-relaxation suggestions
     - Guardrails: piracy refusal, off-topic refusal, prompt injection resistance, and spoiler-free descriptions
  2. Assert structural completeness on all returned cards (required fields, `as_of` date, valid `tmdb_url`, `<= 5` picks, every `title_id` present in the 3,000-title catalog).
  3. Benchmark warm response latency across all 20 queries to verify `< 5 seconds` per query.
- **Exit Criteria:**
  - All **20 test questions pass** in automated `pytest` execution with zero hallucinations and 100% schema/guardrail compliance.
  - Warm query latency measures **under 5 seconds**.

---

## Phase 9 — Deploy on Render

- **Goal:** Deploy Movie Buddy to a public Render free web service running within the 512 MB RAM ceiling and verify production latency and health.
- **Tasks:**
  1. Commit pre-built `data/chroma/` and `data/processed/catalog.json` (or generate them in Render's build command if artifact size permits—prefer committing or building during build step so runtime startup only loads read-only artifacts).
  2. Add `render.yaml` (or configure Render Web Service dashboard) for Python `3.11`, install command `pip install -r requirements.txt`, and start command `uvicorn src.app.main:app --host 0.0.0.0 --port $PORT --workers 1` (single worker to stay under 512 MB RAM).
  3. Set `GROQ_API_KEY` securely in Render's Environment Variables (never in git).
  4. Add a lightweight `/health` endpoint that confirms `ChromaDB` count (`3,000`) and `FastEmbed` readiness.
  5. Deploy to Render, warm the service, and test live queries (including UI rendering, footer visibility, and latency) on the public Render URL.
- **Exit Criteria:**
  - App is live and accessible at a public `*.onrender.com` URL without exceeding **512 MB RAM**.
  - Warm end-to-end answers arrive in **under 5 seconds**, and spot-checks of the 20 test questions pass in production.

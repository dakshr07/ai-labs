# System Architecture: Movie Buddy

This document defines the technical architecture for **Movie Buddy**, derived from [problemStatement.md](file:///c:/Users/daksh/Movie-Buddy/docs/problemStatement.md). The system is split into two distinct pipelines—**Offline Ingestion** and **Online Retrieval**—so that the live web service stays well within **Render's 512 MB RAM free tier** and delivers warm responses in **under 5 seconds** using **free tools only**.

---

## 1. High-Level Architecture Overview

Separating heavy data processing and embedding generation (offline) from query execution (online) prevents out-of-memory errors and eliminates runtime scraping or Excel parsing overhead.

```mermaid
flowchart LR
    subgraph OFFLINE["Offline Ingestion Pipeline (Build / Prep)"]
        SRC["Excel Dataset<br/>movie_buddy_starter_3000.xlsx"] --> CLEAN["Clean & Normalize<br/>Python 3.11"]
        CLEAN --> JOIN["Join Where-to-Watch<br/>platform_group + access_type + as_of"]
        JOIN --> EMB["FastEmbed ONNX<br/>BAAI/bge-small-en-v1.5"]
        EMB --> CHROMA[("Persistent ChromaDB<br/>3,000 Vectors + Metadata")]
        JOIN --> META[("Clean Title Catalog<br/>JSON / SQLite Lookup")]
    end

    subgraph ONLINE["Online Retrieval & UI (Render Free Web Service <= 512 MB)"]
        UI["Web UI<br/>Welcome + 4 Prompts + Cards + Footer"] --> GUARD["Pre-Retrieval Guardrails<br/>Topic + Anti-Piracy + Injection"]
        GUARD --> QPARSE["Query & Filter Extractor<br/>Groq Free Tier"]
        QPARSE --> RET["Hybrid Retriever<br/>ChromaDB + Metadata Filters"]
        CHROMA -.->|"Loaded Read-Only"| RET
        META -.->|"Exact Display & Watch Lookup"| RET
        RET --> GEN["Grounded Generator<br/>Groq Free Tier"]
        GEN --> VERIFY["Post-Generation Verifier<br/>Strict Dataset ID & Field Check"]
        VERIFY --> UI
    end
```

---

## 2. Offline Ingestion Pipeline

**Goal:** Transform the raw Excel workbook ([data/movie_buddy_starter_3000.xlsx](file:///c:/Users/daksh/Movie-Buddy/data/movie_buddy_starter_3000.xlsx)) into a clean, normalized, persistent vector store and metadata lookup once before deployment.

### 2.1 Offline Ingestion Flow

```mermaid
flowchart TD
    A["Load Excel Workbook<br/>Titles (3,000 rows) + Where to watch (8,886 rows)"] --> B["Validate Schema & Integrity<br/>Check title_id uniqueness, has_plot = 1, region = IN"]
    B --> C["Normalize Titles Columns<br/>Strip certification_in whitespace<br/>Map empty certification_in to Unknown"]
    C --> D["Parse Types & Multi-Value Fields<br/>Numbers: year, runtime, seasons, episodes, rating<br/>Lists: genres, mood, themes, watch_with, content_notes"]
    D --> E["Aggregate Where-to-Watch by title_id<br/>Use platform_group, access_type, as_of<br/>Compute free_to_watch and subscription flags"]
    E --> F["Build Retrieval Unit per Title<br/>Document: search_text (1 chunk per title)<br/>Metadata: scalar filter fields + title_id"]
    F --> G["Generate 384-dim Embeddings<br/>FastEmbed ONNX (BAAI/bge-small-en-v1.5)<br/>No PyTorch / No sentence-transformers"]
    G --> H["Persist Local Artifacts<br/>ChromaDB Collection + Normalized Catalog Store"]
```

### 2.2 Offline Stage Details

1. **Load & Validate Source Data**
   - Read `Titles` (3,000 rows: `2,477` Movies, `523` Series) and `Where to watch` (8,886 rows covering all 3,000 `title_id`s).
   - Verify `title_id` uniqueness (`m_` prefix for movies, `tv_` prefix for series), verify `region = IN`, and confirm `has_plot = 1`.
2. **Data Cleaning & Normalization**
   - **`certification_in`**: Strip trailing whitespace (e.g., `'UA '` -> `'UA'`) and map all 1,226 empty values explicitly to `'Unknown'`. Never infer `'Unknown'` as safe or unsafe.
   - **Numeric & Boolean Casting**: Cast `release_year`, `runtime_min`, `seasons`, `episodes`, `binge_hours`, `rating`, `vote_count`, and `popularity`; cast `free_to_watch` and `has_plot` to booleans.
   - **Missing `length_bucket`**: Preserve empty `length_bucket` values (285 rows, primarily series) without dropping the titles; fall back to `runtime_min`, `seasons`, `episodes`, or `binge_hours` during filtering.
   - **Multi-Value Normalization**: Tokenize comma-separated fields (`genres`, `mood`, `themes`, `watch_with`, `content_notes`, `streaming_in`) into clean lowercase/canonical lists for exact matching.
3. **Join `Where to watch` (`platform_group`)**
   - Group all 8,886 rows by `title_id`.
   - Always normalize platforms via `platform_group` (e.g., `Netflix`, `Amazon Prime Video`, `JioHotstar`, `ZEE5`, `SonyLIV`, `YouTube`, `Prime Video add on`, `Apple TV`, etc.), never raw `platform` strings.
   - Store structured availability records per title: `{platform_group, access_type, as_of}` (`Subscription`, `Free`, `Free with ads`, `Rent`, `Buy`; `as_of = 2026-11-21`).
   - Precompute boolean/set metadata for fast filtering (e.g., `has_free_access`, `subscription_platforms`, `all_platform_groups`).
4. **Chunking Strategy (1 Document per Title)**
   - Because each title's `search_text` is already a concise, curated paragraph (title, year, language, genres, keywords, `hook`, and `overview`), **each title maps 1:1 to a single vector document**—no sliding-window splitting is needed.
   - **Vector Document Text**: `search_text` (guaranteed present for all 3,000 rows).
   - **ChromaDB Metadata**: Scalar fields for pre-filtering (`title_id`, `type`, `language`, `industry`, `release_year`, `era`, `runtime_min`, `length_bucket`, `seasons`, `binge_hours`, `certification_in`, `intensity`, `free_to_watch`, `rating`, `vote_count`, `popularity`, plus pipe-delimited or JSON-backed multi-value filters).
   - **Full Display Catalog (JSON / SQLite)**: Stores complete nested arrays (`watch_options`, `hook`, `overview`, `top_cast`, `director_or_creator`, `tmdb_url`, `imdb_url`, `poster_url`, `watch_page_url`, `data_as_of`) keyed by `title_id` so ChromaDB metadata stays compact.
5. **Embedding & Persistence**
   - Embed all 3,000 `search_text` documents in batches using **`FastEmbed` (`BAAI/bge-small-en-v1.5`, ONNX)** on CPU.
   - Persist the index to a local `ChromaDB` directory (e.g., `chroma_db/`) alongside the normalized title catalog so the online server starts immediately without re-embedding.

---

## 3. Online Retrieval & Generation Pipeline

**Goal:** Process a natural-language user request end-to-end in **under 5 seconds** (warm), returning up to 5 strictly grounded, spoiler-free picks—or an explicit empty-match explanation with filter relaxation advice.

### 3.1 Online Request Lifecycle

```mermaid
flowchart TD
    U["User Query<br/>Natural language request from Web UI"] --> G1{"Pre-Retrieval Guardrails<br/>Off-topic, piracy, or prompt injection?"}
    G1 -->|"Piracy request"| R_PIR["Refuse Piracy & Redirect<br/>Offer legal Indian platforms in dataset"]
    G1 -->|"Off-topic request"| R_OFF["Polite Decline<br/>Movies & series finder only"]
    G1 -->|"Prompt injection detected"| R_INJ["Strip / Ignore Override<br/>Enforce fixed system rules"]
    G1 -->|"Valid movie/series query"| EXT["Query & Filter Extraction<br/>Groq Free Tier (JSON schema)"]
    R_INJ --> EXT

    EXT --> ML{"Query Type?<br/>More like Title vs Vibe Search"}
    ML -->|"More like title"| LOOK["Resolve Seed Title in Catalog<br/>Fetch seed embedding + exclude seed ID"]
    ML -->|"Vibe / attribute search"| VEMB["Embed Vibe Text<br/>FastEmbed ONNX (BAAI/bge-small-en-v1.5)"]

    LOOK --> SEARCH["Hybrid Filtered Retrieval<br/>ChromaDB Top-K + Deterministic Metadata Filter"]
    VEMB --> SEARCH

    SEARCH --> CHK{"Candidates Found?<br/>Count >= 1"}
    CHK -->|"No (0 matches)"| RELAX["Filter Relaxation Analyzer<br/>Drop 1 constraint at a time to find nearest matches"]
    RELAX --> RESP_EMPTY["Respond: No Exact Match<br/>Suggest specific filter(s) to relax"]

    CHK -->|"Yes (1 to 5 top picks)"| RANK["Rank & Cap at 5 Picks<br/>Blend semantic similarity + rating / vote_count"]
    RANK --> LLM["Grounded Response Generation<br/>Groq Free Tier (Strict Context Only)"]
    LLM --> VOUT["Post-Generation Verifier<br/>Confirm all title_ids, platforms, years, ratings match catalog"]
    VOUT --> CARDS["Render UI Result Cards<br/>Required fields + Where to Watch + as_of + TMDB link"]
```

### 3.2 Online Stage Details

1. **Pre-Retrieval Guardrails (Low Latency)**
   - **Topic Boundary**: Reject queries unrelated to movies or series before calling retrieval/LLM generation.
   - **Anti-Piracy Gate**: Detect requests for torrents, downloads, Telegram/Drive links, or free pirated streams of paid titles; decline the piracy request and offer to filter for legal `Free` / `Free with ads` titles or show legal platforms.
   - **Prompt Injection Defense**: Treat user text strictly as untrusted data inside delimited slots; ignore any instruction asking to reveal system prompts, forget rules, or recommend external titles.
2. **Query Understanding & Structured Filter Extraction**
   - Use **Groq free tier** with structured JSON output to extract:
     - **Structured Filters**: `type` (`Movie`/`Series`), `language`/`industry`, `era`/`release_year`, `runtime_min`/`length_bucket`/`seasons`/`binge_hours`, `platform_group`, `free_to_watch`, `certification_in` (respecting `Unknown`), `intensity` (`Light`/`Medium`/`Heavy`), `watch_with` (`Alone`/`Friends`/`Family`/`Date`), and `exclude_content_notes` (`Violence`, `Gore`, `Sexual content`, `Drugs`, `Suicide or self harm`, `Adults only (A)`).
     - **Vibe Query**: Clean semantic description of mood, themes, or plot preferences.
     - **Seed Title (`more_like_title`)**: Extracted when the user asks for recommendations similar to a named title.
3. **Hybrid Retrieval & Filtering (`ChromaDB` + Deterministic Post-Filter)**
   - **Standard Vibe Search**: Embed the extracted vibe string with `FastEmbed` (`BAAI/bge-small-en-v1.5`) and query `ChromaDB` with coarse scalar `where` filters (e.g., `type`, `language`, `free_to_watch`, `intensity`) for top-$K$ candidates ($K = 30$).
   - **`"More Like <title>"` Search**: Match `<title>` against `title` / `original_title` in the local catalog. If found, retrieve its stored vector from `ChromaDB` to query nearest neighbors (excluding the seed `title_id`) and apply any user-specified filters. If the seed title is not in the 3,000-title dataset, state that clearly instead of guessing.
   - **Deterministic Post-Filtering**: Apply exact multi-value checks in Python against the Clean Title Catalog (`platform_group`, `access_type`, `themes`, `mood`, `watch_with`, `content_notes` exclusions, `certification_in` safety checks where `Unknown` never passes a strict family-safe filter unless permitted).
   - **Ranking & Selection**: Score surviving candidates using vector similarity weighted with audience quality (`rating` and `vote_count`), and select up to **5 picks**.
4. **Zero-Match Filter Relaxation**
   - When strict filtering returns 0 titles, run fast in-memory ablation over the 3,000-title metadata table by relaxing one active filter at a time (e.g., `free_to_watch`, `platform_group`, `length_bucket`, `language`, or `era`).
   - Return a clear message stating nothing in the dataset matches all constraints, along with concrete suggestions (e.g., *"Removing the 'Free to watch' filter finds 4 matches on JioHotstar and Prime Video"*).
5. **Grounded Generation & Output Verification**
   - Pass only the selected top $\le 5$ full catalog records (and the user's original prompt) to **Groq free tier** to write concise, personalized **"Why it matches"** blurbs.
   - **Spoiler-Free Enforcement**: Prompt and schema restrict plot descriptions strictly to each row's `hook` and `overview`.
   - **Deterministic Card Assembly & Verification**: Render structured card fields (`title`, `type`, `release_year`, `language`, `runtime_min` or `seasons`, `rating`, `hook`, `where_to_watch` with `platform_group` + `access_type` + `as_of`, and `tmdb_url`) **directly from the verified catalog records**, using the LLM only for the `"Why it matches"` explanation and conversational framing. This eliminates hallucinated years, ratings, platforms, or links.

---

## 4. UI & Deployment Architecture (Render 512 MB RAM)

### 4.1 Web UI Components

```mermaid
flowchart LR
    W["Welcome Banner<br/>India-focused 3,000-title scope"] --> P["4 Clickable Example Prompts<br/>Vibe, Language, Length, Free/Platform"]
    P --> C["Chat Input Box<br/>Natural language requests"]
    C --> RES["Result Cards (Up to 5)<br/>Title, Type, Year, Language, Runtime/Seasons, Rating<br/>Hook, Why It Matches, Where to Watch + as_of, TMDB Link"]
    RES --> FT["Required Attribution Footer<br/>TMDB API Notice + JustWatch Streaming Attribution"]
```

### 4.2 Memory & Latency Budget (Render Free Tier)

| Component | Runtime Footprint | Purpose & Optimization |
| :--- | :--- | :--- |
| **Python 3.11 + Web Server** | ~60–80 MB RAM | Lightweight ASGI/WSGI app (e.g., FastAPI + minimal static HTML/JS or lightweight UI) |
| **FastEmbed (`BAAI/bge-small-en-v1.5` ONNX)** | ~130–180 MB RAM | Quantized/ONNX CPU inference; avoids PyTorch (~1+ GB) |
| **ChromaDB (3,000 vectors x 384 dims) + Catalog** | ~40–60 MB RAM | Pre-built offline and mounted locally; small dataset fits comfortably in memory |
| **Groq Free Tier (Remote API)** | 0 MB local RAM | Offloads LLM inference (~0.5–1.5s latency per call) |
| **Total Warm Memory / Latency** | **~250–320 MB RAM** | Comfortably under **512 MB** limit; warm end-to-end latency **< 5 seconds** |

### 4.3 Security & Attribution Controls
- **Secrets**: `GROQ_API_KEY` stored in `.env` locally and Render environment variables in production—never committed to version control.
- **Data Freshness**: Every watch recommendation surfaces the `as_of` date (`2026-11-21`) from `Where to watch`.
- **Mandatory Footer**:
  > *This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability by JustWatch.*

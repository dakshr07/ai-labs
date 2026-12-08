"""Phase 2: 1:1 Entity-Based Enriched Chunking with slim scalar metadata."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.config import CATALOG_FILE, CHUNKS_FILE

MAX_CHUNK_WORDS = 350  # Comfortably fits BAAI/bge-small-en-v1.5's 512-token window


def build_enriched_document(record: dict[str, Any]) -> str:
    """Combine search_text with omitted semantic attributes for 1:1 title retrieval."""
    base_text = (record.get("search_text") or "").strip()
    if not base_text:
        raise ValueError(f"Missing search_text for title_id={record.get('title_id')}")

    enrichment_parts: list[str] = []

    title = (record.get("title") or "").strip()
    original_title = (record.get("original_title") or "").strip()
    if original_title and original_title.lower() != title.lower():
        enrichment_parts.append(f"Original title: {original_title}.")

    if record.get("industry"):
        enrichment_parts.append(f"Industry: {record['industry']}.")
    if record.get("mood"):
        enrichment_parts.append(f"Mood: {', '.join(record['mood'])}.")
    if record.get("themes"):
        enrichment_parts.append(f"Themes: {', '.join(record['themes'])}.")
    if record.get("intensity"):
        enrichment_parts.append(f"Intensity: {record['intensity']}.")
    if record.get("watch_with"):
        enrichment_parts.append(f"Watch with: {', '.join(record['watch_with'])}.")
    if record.get("director_or_creator"):
        label = "Creator" if record.get("type") == "Series" else "Director"
        enrichment_parts.append(
            f"{label}: {', '.join(record['director_or_creator'])}."
        )
    if record.get("top_cast"):
        enrichment_parts.append(f"Cast: {', '.join(record['top_cast'])}.")

    tail = " ".join(enrichment_parts).strip()
    combined = f"{base_text} {tail}".strip() if tail else base_text

    words = combined.split()
    if len(words) > MAX_CHUNK_WORDS:
        # Preserve semantic tail (vibe/cast/mood) and trim overflow from base_text if ever needed
        tail_words = tail.split()
        budget = max(50, MAX_CHUNK_WORDS - len(tail_words))
        trimmed_base = " ".join(base_text.split()[:budget]).rstrip(" ,.;:")
        combined = f"{trimmed_base}. {tail}".strip() if tail else trimmed_base

    return combined


def build_slim_metadata(record: dict[str, Any]) -> dict[str, str | int | float | bool]:
    """Extract ChromaDB-safe scalar filter fields (omits None and heavy nested arrays)."""
    candidate: dict[str, Any] = {
        "title_id": record.get("title_id"),
        "type": record.get("type"),
        "language": record.get("language"),
        "industry": record.get("industry"),
        "release_year": record.get("release_year"),
        "era": record.get("era"),
        "runtime_min": record.get("runtime_min"),
        "length_bucket": record.get("length_bucket"),
        "seasons": record.get("seasons"),
        "binge_hours": record.get("binge_hours"),
        "certification_in": record.get("certification_in") or "Unknown",
        "intensity": record.get("intensity"),
        "free_to_watch": bool(record.get("free_to_watch")),
        "rating": record.get("rating"),
        "vote_count": record.get("vote_count"),
        "popularity": record.get("popularity"),
    }
    return {k: v for k, v in candidate.items() if v is not None}


def build_chunks(catalog: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build 1:1 chunk records from cleaned catalog entries."""
    chunks: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for record in catalog:
        title_id = record["title_id"]
        if title_id in seen_ids:
            raise ValueError(f"Duplicate title_id in catalog: {title_id}")
        seen_ids.add(title_id)

        chunks.append(
            {
                "id": title_id,
                "document": build_enriched_document(record),
                "metadata": build_slim_metadata(record),
            }
        )

    return chunks


def run_phase2(
    catalog_path: Path = CATALOG_FILE, output_path: Path = CHUNKS_FILE
) -> dict[str, Any]:
    """Read cleaned catalog, build 3,000 enriched chunks, and save to data/processed/chunks.json."""
    if not catalog_path.is_file():
        raise FileNotFoundError(f"Catalog file not found: {catalog_path}")

    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    chunks = build_chunks(catalog)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(chunks, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    word_counts = [len(c["document"].split()) for c in chunks]
    char_counts = [len(c["document"]) for c in chunks]
    return {
        "chunk_count": len(chunks),
        "min_words": min(word_counts),
        "max_words": max(word_counts),
        "min_chars": min(char_counts),
        "max_chars": max(char_counts),
        "output_path": str(output_path),
    }


if __name__ == "__main__":
    summary = run_phase2()
    print("Phase 2 Summary:", json.dumps(summary, indent=2))

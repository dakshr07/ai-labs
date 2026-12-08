"""Phase 2 unit and integration tests for 1:1 enriched chunks."""

import json

from src.config import CATALOG_FILE, CHUNKS_FILE
from src.ingest.chunker import MAX_CHUNK_WORDS, build_enriched_document


def test_chunks_file_exists_and_aligns_with_catalog() -> None:
    assert CHUNKS_FILE.is_file(), f"Missing chunks file: {CHUNKS_FILE}"
    catalog = json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
    chunks = json.loads(CHUNKS_FILE.read_text(encoding="utf-8"))

    assert len(chunks) == 3000
    assert [c["id"] for c in chunks] == [r["title_id"] for r in catalog]


def test_chunk_documents_non_empty_and_within_token_budget() -> None:
    chunks = json.loads(CHUNKS_FILE.read_text(encoding="utf-8"))
    for chunk in chunks:
        doc = chunk["document"]
        assert isinstance(doc, str) and doc.strip()
        assert len(doc.split()) <= MAX_CHUNK_WORDS
        assert "Industry:" in doc

        meta = chunk["metadata"]
        assert meta["title_id"] == chunk["id"]
        assert meta["certification_in"] != ""
        for val in meta.values():
            assert val is not None
            assert isinstance(val, (str, int, float, bool))


def test_chunk_truncation_guard_preserves_tail() -> None:
    long_record = {
        "title_id": "m_test",
        "type": "Movie",
        "title": "Long Title",
        "original_title": "Long Title",
        "industry": "Bollywood",
        "mood": ["Feel good"],
        "themes": ["Friendship"],
        "intensity": "Light",
        "watch_with": ["Friends"],
        "director_or_creator": ["Test Director"],
        "top_cast": ["Actor A", "Actor B"],
        "search_text": " ".join(["word"] * 400),
    }
    doc = build_enriched_document(long_record)
    assert len(doc.split()) <= MAX_CHUNK_WORDS
    assert "Industry: Bollywood." in doc
    assert "Mood: Feel good." in doc

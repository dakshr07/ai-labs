"""Phase 3 tests for persistent ChromaDB vector store in data/chroma/."""

import json

import chromadb

from src.config import CHROMA_COLLECTION_NAME, CHROMA_DIR, CHUNKS_FILE


def test_chroma_persists_all_3000_chunks() -> None:
    assert CHROMA_DIR.is_dir(), f"Missing Chroma directory: {CHROMA_DIR}"
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    collection = client.get_collection(name=CHROMA_COLLECTION_NAME)
    assert collection.count() == 3000

    chunks = json.loads(CHUNKS_FILE.read_text(encoding="utf-8"))
    chunk_ids = {c["id"] for c in chunks}
    stored = collection.get(include=["metadatas"])
    assert set(stored["ids"]) == chunk_ids

    sample_chunk = chunks[0]
    fetched = collection.get(
        ids=[sample_chunk["id"]],
        include=["embeddings", "documents", "metadatas"],
    )
    assert len(fetched["embeddings"]) == 1
    assert len(fetched["embeddings"][0]) == 384
    assert fetched["documents"][0] == sample_chunk["document"]
    assert fetched["metadatas"][0] == sample_chunk["metadata"]


def test_chroma_filtered_vector_query_and_more_like_lookup() -> None:
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    collection = client.get_collection(name=CHROMA_COLLECTION_NAME)

    seed = collection.get(ids=["m_1726"], include=["embeddings"])
    seed_vec = seed["embeddings"][0].tolist()

    results = collection.query(
        query_embeddings=[seed_vec],
        where={"$and": [{"type": "Movie"}, {"language": "English"}]},
        n_results=5,
        include=["metadatas", "distances"],
    )
    assert len(results["ids"][0]) == 5
    assert results["ids"][0][0] == "m_1726"
    for meta in results["metadatas"][0]:
        assert meta["type"] == "Movie"
        assert meta["language"] == "English"

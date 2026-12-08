"""Phase 3: Embed enriched chunks with FastEmbed (ONNX) and persist in ChromaDB."""

from __future__ import annotations

import ctypes
import json
from pathlib import Path
import time
from typing import Any

import chromadb
from fastembed import TextEmbedding

from src.config import (
    CHROMA_COLLECTION_NAME,
    CHROMA_DIR,
    CHUNKS_FILE,
    EMBEDDING_MODEL,
)


def _get_process_rss_mb() -> float | None:
    """Return current process RSS memory in MB (Windows & Linux compatible)."""
    try:
        import os

        if os.name == "nt":
            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_ulong),
                    ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
            kernel32 = ctypes.windll.kernel32
            kernel32.GetCurrentProcess.restype = ctypes.c_void_p
            kernel32.K32GetProcessMemoryInfo.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
                ctypes.c_ulong,
            ]
            handle = kernel32.GetCurrentProcess()
            if kernel32.K32GetProcessMemoryInfo(
                handle, ctypes.byref(counters), counters.cb
            ):
                return round(counters.WorkingSetSize / (1024 * 1024), 1)
        else:
            status = Path("/proc/self/status").read_text(encoding="utf-8")
            for line in status.splitlines():
                if line.startswith("VmRSS:"):
                    kb = int(line.split()[1])
                    return round(kb / 1024, 1)
    except Exception:
        return None
    return None


def _dir_size_mb(path: Path) -> float:
    total = sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    return round(total / (1024 * 1024), 2)


def run_phase3(
    chunks_path: Path = CHUNKS_FILE,
    chroma_dir: Path = CHROMA_DIR,
    collection_name: str = CHROMA_COLLECTION_NAME,
    model_name: str = EMBEDDING_MODEL,
    embed_batch_size: int = 128,
    upsert_batch_size: int = 500,
    reset: bool = True,
) -> dict[str, Any]:
    """Embed all chunks using FastEmbed ONNX and store them in persistent ChromaDB."""
    if not chunks_path.is_file():
        raise FileNotFoundError(f"Chunks file not found: {chunks_path}")

    chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
    if not chunks:
        raise ValueError("Chunks file is empty.")

    ids = [c["id"] for c in chunks]
    documents = [c["document"] for c in chunks]
    metadatas = [c["metadata"] for c in chunks]

    t0 = time.perf_counter()
    print(f"Loading FastEmbed model '{model_name}' (ONNX CPU)...")
    embedder = TextEmbedding(model_name=model_name)

    embeddings: list[list[float]] = []
    total = len(documents)
    for start in range(0, total, embed_batch_size):
        batch_docs = documents[start : start + embed_batch_size]
        batch_vecs = [vec.tolist() for vec in embedder.passage_embed(batch_docs)]
        embeddings.extend(batch_vecs)
        done = min(start + embed_batch_size, total)
        print(f"  Embedded {done}/{total} chunks...")

    embed_sec = round(time.perf_counter() - t0, 2)
    embedding_dim = len(embeddings[0])

    chroma_dir.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(chroma_dir))

    if reset:
        existing_names = [col.name for col in client.list_collections()]
        if collection_name in existing_names:
            client.delete_collection(name=collection_name)

    collection = client.get_or_create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine"},
    )

    t1 = time.perf_counter()
    for start in range(0, total, upsert_batch_size):
        end = start + upsert_batch_size
        collection.upsert(
            ids=ids[start:end],
            embeddings=embeddings[start:end],
            documents=documents[start:end],
            metadatas=metadatas[start:end],
        )
    upsert_sec = round(time.perf_counter() - t1, 2)

    # Verify persistence via a fresh client handle and run sanity queries
    verify_client = chromadb.PersistentClient(path=str(chroma_dir))
    verify_col = verify_client.get_collection(name=collection_name)
    stored_count = verify_col.count()

    query_vec = next(embedder.query_embed("light friendship Kannada under 2 hours")).tolist()
    sanity = verify_col.query(
        query_embeddings=[query_vec],
        where={"$and": [{"language": "Kannada"}, {"intensity": "Light"}]},
        n_results=3,
        include=["metadatas", "distances"],
    )

    sanity_hits = [
        {
            "title_id": hit_id,
            "distance": round(float(dist), 4),
            "language": meta.get("language"),
            "intensity": meta.get("intensity"),
            "runtime_min": meta.get("runtime_min"),
        }
        for hit_id, dist, meta in zip(
            sanity["ids"][0], sanity["distances"][0], sanity["metadatas"][0]
        )
    ]

    return {
        "collection_name": collection_name,
        "stored_count": stored_count,
        "embedding_dim": embedding_dim,
        "embed_seconds": embed_sec,
        "upsert_seconds": upsert_sec,
        "chroma_dir": str(chroma_dir),
        "chroma_disk_mb": _dir_size_mb(chroma_dir),
        "process_rss_mb": _get_process_rss_mb(),
        "sanity_hits": sanity_hits,
    }


if __name__ == "__main__":
    summary = run_phase3()
    print("Phase 3 Summary:", json.dumps(summary, indent=2))

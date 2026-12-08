"""Phase 7: Lightweight FastAPI server for Movie Buddy (Render 512 MB RAM ready)."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from src.config import BASE_DIR, GROQ_MODEL
from src.pipeline import MovieBuddyPipeline

UI_INDEX_FILE = BASE_DIR / "ui" / "index.html"

app = FastAPI(
    title="Movie Buddy",
    description="Vibe-based movie and series finder for India",
    version="1.0.0",
)

_pipeline: MovieBuddyPipeline | None = None


def get_pipeline() -> MovieBuddyPipeline:
    """Return singleton MovieBuddyPipeline to keep RAM within Render's 512 MB limit."""
    global _pipeline
    if _pipeline is None:
        _pipeline = MovieBuddyPipeline()
    return _pipeline


class ChatRequest(BaseModel):
    query: str = Field(..., min_length=0, max_length=2000)
    history: list[dict[str, str]] | None = None


@app.get("/", include_in_schema=False)
def serve_index() -> FileResponse:
    return FileResponse(UI_INDEX_FILE, media_type="text/html")


@app.get("/health")
def health_check() -> dict[str, Any]:
    pipe = get_pipeline()
    return {
        "status": "ok",
        "titles": pipe.retriever.collection.count(),
        "model": GROQ_MODEL,
    }


@app.post("/api/chat")
def chat(req: ChatRequest) -> dict[str, Any]:
    pipe = get_pipeline()
    result = pipe.run(req.query, top_k=5, history=req.history)

    cards_payload: list[dict[str, Any]] = []
    for card in result.cards:
        item = asdict(card)
        raw_row = pipe.retriever.catalog_by_id.get(card.title_id, {})
        item["poster_url"] = raw_row.get("poster_url")
        cards_payload.append(item)

    return {
        "status": result.status,
        "summary": result.summary,
        "model": result.model,
        "used_fallback": result.used_fallback,
        "latency_seconds": result.latency_seconds,
        "cards": cards_payload,
        "relaxations": result.relaxations,
    }

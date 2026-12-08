"""Phase 5: Groq free-tier grounded generator with deterministic card assembly."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import time
from typing import Any

from groq import Groq

from src.config import (
    GROQ_API_KEY,
    GROQ_MAX_TOKENS,
    GROQ_MODEL,
    GROQ_REASONING_EFFORT,
    GROQ_TEMPERATURE,
    GROQ_TIMEOUT_SECONDS,
    SESSION_MAX_HISTORY,
)
from src.generation.prompts import SYSTEM_PROMPT, build_user_message
from src.retrieval.retriever import RetrievalPick, RetrievalResult


@dataclass
class RecommendationCard:
    """Deterministic factual card enriched with a grounded LLM explanation."""

    title_id: str
    title: str
    type: str
    release_year: int | None
    language: str | None
    runtime_display: str
    rating: float | None
    certification_in: str
    hook: str
    why_it_matches: str
    where_to_watch: list[dict[str, Any]]
    tmdb_url: str


@dataclass
class GenerationResult:
    """Full Phase 5 response payload."""

    status: str
    model: str
    used_fallback: bool
    latency_seconds: float
    summary: str
    cards: list[RecommendationCard] = field(default_factory=list)
    relaxations: list[dict[str, Any]] = field(default_factory=list)


def _format_runtime(pick: RetrievalPick) -> str:
    if pick.type == "Series":
        parts: list[str] = []
        if pick.seasons:
            unit = "season" if pick.seasons == 1 else "seasons"
            parts.append(f"{pick.seasons} {unit}")
        if pick.episodes:
            parts.append(f"{pick.episodes} eps")
        if pick.runtime_min:
            parts.append(f"~{pick.runtime_min}m/ep")
        return ", ".join(parts) if parts else "Series"
    if pick.runtime_min:
        return f"{pick.runtime_min} min"
    return "Unknown runtime"


def _deterministic_why(pick: RetrievalPick) -> str:
    traits: list[str] = []
    if pick.intensity:
        traits.append(f"{pick.intensity.lower()} intensity")
    if pick.mood:
        traits.append(", ".join(pick.mood[:2]).lower())
    if pick.themes:
        traits.append(", ".join(pick.themes[:2]).lower())
    elif pick.genres:
        traits.append(", ".join(pick.genres[:2]).lower())
    trait_str = "; ".join(traits) if traits else "your requested criteria"
    return f"Matches {trait_str} — {pick.hook}"


def _build_context_payload(result: RetrievalResult) -> dict[str, Any]:
    if result.status != "ok":
        payload: dict[str, Any] = {
            "status": result.status,
            "message": result.message,
            "picks": [],
            "relaxations": result.relaxations,
        }
        if result.seed_title:
            payload["seed_title"] = result.seed_title.get("title")
        return payload

    picks_ctx = []
    for p in result.picks:
        picks_ctx.append(
            {
                "title_id": p.title_id,
                "title": p.title,
                "type": p.type,
                "release_year": p.release_year,
                "language": p.language,
                "runtime_display": _format_runtime(p),
                "rating": p.rating,
                "certification_in": p.certification_in,
                "genres": p.genres,
                "mood": p.mood,
                "themes": p.themes,
                "intensity": p.intensity,
                "watch_with": p.watch_with,
                "hook": p.hook,
                "overview": p.overview[:350],
                "where_to_watch": p.where_to_watch[:4],
                "tmdb_url": p.tmdb_url,
            }
        )

    ctx: dict[str, Any] = {
        "status": "ok",
        "picks": picks_ctx,
    }
    if result.seed_title:
        ctx["more_like_seed"] = result.seed_title.get("title")
    return ctx


class MovieGenerator:
    """Grounded response generator using Groq free tier with deterministic fallback."""

    def __init__(
        self,
        api_key: str = GROQ_API_KEY,
        model: str = GROQ_MODEL,
        temperature: float = GROQ_TEMPERATURE,
        max_tokens: int = GROQ_MAX_TOKENS,
        reasoning_effort: str = GROQ_REASONING_EFFORT,
        timeout: float = GROQ_TIMEOUT_SECONDS,
        client: Groq | None = None,
    ) -> None:
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.reasoning_effort = reasoning_effort
        self.client = client or (
            Groq(api_key=api_key, timeout=timeout) if api_key else None
        )

    def _call_groq(
        self,
        user_query: str,
        context_payload: dict[str, Any],
        history: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        if self.client is None:
            raise RuntimeError("GROQ_API_KEY is not configured.")

        messages: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        if history:
            bounded_history = history[-SESSION_MAX_HISTORY:]
            for turn in bounded_history:
                role = turn.get("role", "")
                content = turn.get("content", "")
                if role in {"user", "assistant"} and content:
                    messages.append({"role": role, "content": content[:500]})

        messages.append(
            {"role": "user", "content": build_user_message(user_query, context_payload)}
        )

        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "response_format": {"type": "json_object"},
        }
        if "gpt-oss" in self.model:
            kwargs["reasoning_effort"] = self.reasoning_effort

        resp = self.client.chat.completions.create(**kwargs)
        raw_content = resp.choices[0].message.content or "{}"
        parsed = json.loads(raw_content)
        if not isinstance(parsed, dict):
            raise ValueError("LLM response JSON is not an object.")
        return parsed

    def generate(
        self,
        user_query: str,
        retrieval_result: RetrievalResult,
        history: list[dict[str, str]] | None = None,
    ) -> GenerationResult:
        """Generate grounded cards + summary strictly from RetrievalResult."""
        t0 = time.perf_counter()

        if retrieval_result.status == "empty_query":
            return GenerationResult(
                status="empty_query",
                model=self.model,
                used_fallback=False,
                latency_seconds=round(time.perf_counter() - t0, 3),
                summary=retrieval_result.message,
                cards=[],
            )

        context_payload = _build_context_payload(retrieval_result)
        used_fallback = False
        llm_data: dict[str, Any] = {}

        try:
            llm_data = self._call_groq(user_query, context_payload, history=history)
        except Exception:
            used_fallback = True

        if retrieval_result.status != "ok":
            summary = (
                str(llm_data.get("summary") or "").strip()
                if not used_fallback
                else ""
            ) or retrieval_result.message
            return GenerationResult(
                status=retrieval_result.status,
                model=self.model,
                used_fallback=used_fallback,
                latency_seconds=round(time.perf_counter() - t0, 3),
                summary=summary,
                cards=[],
                relaxations=retrieval_result.relaxations,
            )

        valid_ids = {p.title_id for p in retrieval_result.picks}
        raw_why = llm_data.get("why_matches") if isinstance(llm_data, dict) else {}
        verified_why: dict[str, str] = {}
        if isinstance(raw_why, dict):
            for tid, reason in raw_why.items():
                if tid in valid_ids and isinstance(reason, str) and reason.strip():
                    verified_why[tid] = reason.strip()

        cards: list[RecommendationCard] = []
        for pick in retrieval_result.picks:
            why_text = verified_why.get(pick.title_id) or _deterministic_why(pick)
            cards.append(
                RecommendationCard(
                    title_id=pick.title_id,
                    title=pick.title,
                    type=pick.type,
                    release_year=pick.release_year,
                    language=pick.language,
                    runtime_display=_format_runtime(pick),
                    rating=pick.rating,
                    certification_in=pick.certification_in,
                    hook=pick.hook,
                    why_it_matches=why_text,
                    where_to_watch=pick.where_to_watch,
                    tmdb_url=pick.tmdb_url,
                )
            )

        summary = str(llm_data.get("summary") or "").strip()
        if not summary:
            summary = f"Here are {len(cards)} grounded picks from the 3,000-title India catalog:"

        return GenerationResult(
            status="ok",
            model=self.model,
            used_fallback=used_fallback,
            latency_seconds=round(time.perf_counter() - t0, 3),
            summary=summary,
            cards=cards,
        )

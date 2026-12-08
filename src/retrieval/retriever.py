"""Phase 4: Pre-filtered ChromaDB hybrid retriever with quality re-ranking and relaxation."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import json
import math
from pathlib import Path
import re
from typing import Any

import chromadb
from fastembed import TextEmbedding

from src.config import (
    CATALOG_FILE,
    CHROMA_COLLECTION_NAME,
    CHROMA_DIR,
    EMBEDDING_MODEL,
)
from src.retrieval.filter_parser import ParsedQuery, parse_query

ACCESS_PRIORITY = {
    "Free": 0,
    "Free with ads": 1,
    "Subscription": 2,
    "Rent": 3,
    "Buy": 4,
}

RELAXATION_LABELS = {
    "free_only": "Allow subscription/paid options (drop 'free to watch')",
    "platform_groups": "Search across all Indian platforms",
    "runtime": "Relax runtime / episode length limit",
    "max_seasons": "Allow series with more seasons",
    "length_buckets": "Relax episode length bucket",
    "eras": "Expand across all release decades",
    "year_range": "Expand release year range",
    "languages": "Include other languages",
    "media_type": "Include both Movies and Series",
    "intensities": "Allow broader emotional intensity",
    "watch_with": "Broaden companion suitability",
    "genres": "Broaden genre constraints",
    "certifications": "Allow broader certification ratings",
}


@dataclass
class RetrievalPick:
    """Verified pick returned by Phase 4 retrieval."""

    title_id: str
    title: str
    type: str
    release_year: int | None
    language: str | None
    runtime_min: int | None
    seasons: int | None
    episodes: int | None
    rating: float | None
    vote_count: int | None
    certification_in: str
    intensity: str | None
    genres: list[str]
    mood: list[str]
    themes: list[str]
    watch_with: list[str]
    hook: str
    overview: str
    where_to_watch: list[dict[str, Any]]
    tmdb_url: str
    similarity: float
    rating_score: float
    vote_confidence: float
    final_score: float


@dataclass
class RetrievalResult:
    """Full output of a retrieval call, including relaxation diagnostics."""

    status: str  # "ok", "no_matches", "seed_not_found", "empty_query"
    parsed_query: ParsedQuery
    eligible_count: int
    picks: list[RetrievalPick] = field(default_factory=list)
    seed_title: dict[str, Any] | None = None
    relaxations: list[dict[str, Any]] = field(default_factory=list)
    message: str = ""


def _normalize_title_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def deduplicate_watch_options(options: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate (platform_group, access_type) while preserving access priority."""
    seen: set[tuple[str | None, str | None]] = set()
    cleaned: list[dict[str, Any]] = []
    ordered = sorted(
        options,
        key=lambda w: (
            ACCESS_PRIORITY.get(w.get("access_type") or "", 99),
            w.get("platform_group") or "",
        ),
    )
    for opt in ordered:
        key = (opt.get("platform_group"), opt.get("access_type"))
        if key not in seen:
            seen.add(key)
            cleaned.append(
                {
                    "platform_group": opt.get("platform_group"),
                    "access_type": opt.get("access_type"),
                    "as_of": opt.get("as_of"),
                }
            )
    return cleaned


def matches_filters(record: dict[str, Any], parsed: ParsedQuery) -> bool:
    """Evaluate all structured factual, free, and runtime filters on a catalog row."""
    if parsed.media_type and record.get("type") != parsed.media_type:
        return False

    if parsed.languages and record.get("language") not in parsed.languages:
        return False

    if parsed.eras and record.get("era") not in parsed.eras:
        return False

    year = record.get("release_year")
    if parsed.min_year is not None and (year is None or year < parsed.min_year):
        return False
    if parsed.max_year is not None and (year is None or year > parsed.max_year):
        return False

    rt = record.get("runtime_min")
    if parsed.min_runtime_min is not None and (rt is None or rt < parsed.min_runtime_min):
        return False
    if parsed.max_runtime_min is not None and (rt is None or rt > parsed.max_runtime_min):
        return False

    if parsed.max_seasons is not None:
        seasons = record.get("seasons")
        if seasons is None or seasons > parsed.max_seasons:
            return False

    if parsed.length_buckets and record.get("length_bucket") not in parsed.length_buckets:
        return False

    if parsed.platform_groups:
        row_platforms = set(record.get("platform_groups") or [])
        if not row_platforms.intersection(parsed.platform_groups):
            return False

    if parsed.free_only and not record.get("free_to_watch"):
        return False

    if parsed.certifications and record.get("certification_in") not in parsed.certifications:
        return False

    if parsed.intensities and record.get("intensity") not in parsed.intensities:
        return False

    if parsed.watch_with:
        row_ww = set(record.get("watch_with") or [])
        if "Anyone" not in row_ww and not row_ww.intersection(parsed.watch_with):
            return False

    if parsed.genres:
        row_genres = set(record.get("genres") or [])
        if not row_genres.intersection(parsed.genres):
            return False

    if parsed.exclude_content_notes:
        row_notes = set(record.get("content_notes") or [])
        if row_notes.intersection(parsed.exclude_content_notes):
            return False

    return True


def _clear_filter(parsed: ParsedQuery, filter_key: str) -> ParsedQuery:
    if filter_key == "media_type":
        return replace(parsed, media_type=None)
    if filter_key == "languages":
        return replace(parsed, languages=[])
    if filter_key == "eras":
        return replace(parsed, eras=[])
    if filter_key == "year_range":
        return replace(parsed, min_year=None, max_year=None)
    if filter_key == "runtime":
        return replace(parsed, min_runtime_min=None, max_runtime_min=None)
    if filter_key == "max_seasons":
        return replace(parsed, max_seasons=None)
    if filter_key == "length_buckets":
        return replace(parsed, length_buckets=[])
    if filter_key == "platform_groups":
        return replace(parsed, platform_groups=[])
    if filter_key == "free_only":
        return replace(parsed, free_only=False)
    if filter_key == "certifications":
        return replace(parsed, certifications=[])
    if filter_key == "intensities":
        return replace(parsed, intensities=[])
    if filter_key == "watch_with":
        return replace(parsed, watch_with=[])
    if filter_key == "genres":
        return replace(parsed, genres=[])
    if filter_key == "exclude_content_notes":
        return replace(parsed, exclude_content_notes=[])
    return parsed


class MovieRetriever:
    """Singleton-friendly hybrid pre-filtered retriever over ChromaDB + catalog.json."""

    def __init__(
        self,
        catalog_path: Path = CATALOG_FILE,
        chroma_dir: Path = CHROMA_DIR,
        collection_name: str = CHROMA_COLLECTION_NAME,
        model_name: str = EMBEDDING_MODEL,
    ) -> None:
        self.catalog_list: list[dict[str, Any]] = json.loads(
            catalog_path.read_text(encoding="utf-8")
        )
        self.catalog_by_id: dict[str, dict[str, Any]] = {
            row["title_id"]: row for row in self.catalog_list
        }
        self.client = chromadb.PersistentClient(path=str(chroma_dir))
        self.collection = self.client.get_collection(name=collection_name)

        try:
            self.embedder = TextEmbedding(model_name=model_name, local_files_only=True)
        except Exception:
            self.embedder = TextEmbedding(model_name=model_name)

    def resolve_seed_title(self, query_title: str) -> dict[str, Any] | None:
        """Find a title in the 3,000-title catalog by exact or normalized title match."""
        target = _normalize_title_key(query_title)
        if not target:
            return None

        exact_matches: list[dict[str, Any]] = []
        partial_matches: list[dict[str, Any]] = []

        for row in self.catalog_list:
            t_norm = _normalize_title_key(row.get("title") or "")
            o_norm = _normalize_title_key(row.get("original_title") or "")
            if target == t_norm or (o_norm and target == o_norm):
                exact_matches.append(row)
            elif target in t_norm or (len(target) >= 4 and t_norm.startswith(target)):
                partial_matches.append(row)

        candidates = exact_matches or partial_matches
        if not candidates:
            return None
        return max(candidates, key=lambda r: float(r.get("popularity") or 0.0))

    def analyze_relaxations(
        self, parsed: ParsedQuery, exclude_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Drop 1 constraint at a time, falling back to progressive relaxation if needed."""
        suggestions: list[dict[str, Any]] = []
        active = [k for k in parsed.active_filters() if k != "exclude_content_notes"]
        for key in active:
            relaxed = _clear_filter(parsed, key)
            count = sum(
                1
                for row in self.catalog_list
                if row["title_id"] != exclude_id and matches_filters(row, relaxed)
            )
            if count > 0:
                suggestions.append(
                    {
                        "filter": key,
                        "suggestion": RELAXATION_LABELS.get(key, f"Relax {key}"),
                        "matching_count": count,
                    }
                )
        suggestions.sort(key=lambda s: s["matching_count"], reverse=True)
        if suggestions:
            return suggestions

        # Multi-conflict fallback: progressively relax filters until matches appear
        relax_order = [
            "platform_groups",
            "free_only",
            "eras",
            "year_range",
            "runtime",
            "max_seasons",
            "length_buckets",
            "certifications",
            "intensities",
            "watch_with",
            "genres",
            "media_type",
            "languages",
        ]
        current = parsed
        dropped: list[str] = []
        for key in relax_order:
            if key not in active:
                continue
            current = _clear_filter(current, key)
            dropped.append(key)
            count = sum(
                1
                for row in self.catalog_list
                if row["title_id"] != exclude_id and matches_filters(row, current)
            )
            if count > 0:
                suggestions.append(
                    {
                        "filter": "+".join(dropped),
                        "suggestion": "Relax multiple filters: "
                        + ", ".join(RELAXATION_LABELS.get(k, k) for k in dropped),
                        "matching_count": count,
                    }
                )
                break
        return suggestions

    def retrieve(self, query: str, top_k: int = 5) -> RetrievalResult:
        """Execute deterministic filter parsing, pre-filtered ChromaDB search, and ranking."""
        top_k = min(max(top_k, 1), 5)
        if not query or not query.strip():
            empty_parsed = ParsedQuery(raw_query="", vibe_query="")
            return RetrievalResult(
                status="empty_query",
                parsed_query=empty_parsed,
                eligible_count=0,
                message="Tell me what vibe, mood, language, or platform you're looking for!",
            )

        bounded_query = query.strip()[:1500]
        parsed = parse_query(bounded_query)

        seed_row: dict[str, Any] | None = None
        if parsed.more_like_title:
            seed_row = self.resolve_seed_title(parsed.more_like_title)
            if seed_row is None:
                return RetrievalResult(
                    status="seed_not_found",
                    parsed_query=parsed,
                    eligible_count=0,
                    message=(
                        f"'{parsed.more_like_title}' is not in our 3,000-title dataset, "
                        "so I can't look up similar titles from it. Describe the vibe, genre, "
                        "or language you liked about it and I'll find matches from the catalog!"
                    ),
                )

        seed_id = seed_row["title_id"] if seed_row else None
        eligible_ids = [
            row["title_id"]
            for row in self.catalog_list
            if row["title_id"] != seed_id and matches_filters(row, parsed)
        ]

        if not eligible_ids:
            relaxations = self.analyze_relaxations(parsed, exclude_id=seed_id)
            if relaxations:
                hints = "; ".join(
                    f"{r['suggestion']} ({r['matching_count']} matches)"
                    for r in relaxations[:3]
                )
                msg = (
                    "Nothing in the 3,000-title dataset matches all of your filters. "
                    f"Try relaxing one constraint: {hints}."
                )
            else:
                msg = (
                    "Nothing in the 3,000-title dataset matches all of your filters together. "
                    "Try broadening your language, era, runtime, or platform requirements."
                )
            return RetrievalResult(
                status="no_matches",
                parsed_query=parsed,
                eligible_count=0,
                seed_title=seed_row,
                relaxations=relaxations,
                message=msg,
            )

        if seed_row is not None:
            seed_vec_data = self.collection.get(ids=[seed_id], include=["embeddings"])
            query_vec = seed_vec_data["embeddings"][0].tolist()
        else:
            query_vec = next(self.embedder.query_embed(parsed.vibe_query)).tolist()

        n_fetch = min(25, len(eligible_ids))
        if len(eligible_ids) >= len(self.catalog_list) - 1 and seed_id is None:
            raw_res = self.collection.query(
                query_embeddings=[query_vec],
                n_results=n_fetch,
                include=["distances"],
            )
        else:
            raw_res = self.collection.query(
                query_embeddings=[query_vec],
                where={"title_id": {"$in": eligible_ids}},
                n_results=n_fetch,
                include=["distances"],
            )

        scored_picks: list[RetrievalPick] = []
        for tid, dist in zip(raw_res["ids"][0], raw_res["distances"][0]):
            row = self.catalog_by_id[tid]
            similarity = max(0.0, min(1.0, 1.0 - float(dist)))
            rating_val = row.get("rating")
            rating_score = (float(rating_val) / 10.0) if rating_val is not None else 0.0
            votes = int(row.get("vote_count") or 0)
            vote_conf = min(1.0, math.log1p(votes) / math.log1p(10000))
            final_score = round(
                0.75 * similarity + 0.15 * rating_score + 0.10 * vote_conf, 4
            )

            scored_picks.append(
                RetrievalPick(
                    title_id=tid,
                    title=row["title"],
                    type=row["type"],
                    release_year=row.get("release_year"),
                    language=row.get("language"),
                    runtime_min=row.get("runtime_min"),
                    seasons=row.get("seasons"),
                    episodes=row.get("episodes"),
                    rating=rating_val,
                    vote_count=row.get("vote_count"),
                    certification_in=row["certification_in"],
                    intensity=row.get("intensity"),
                    genres=row.get("genres") or [],
                    mood=row.get("mood") or [],
                    themes=row.get("themes") or [],
                    watch_with=row.get("watch_with") or [],
                    hook=row["hook"],
                    overview=row["overview"],
                    where_to_watch=deduplicate_watch_options(
                        row.get("where_to_watch") or []
                    ),
                    tmdb_url=row["tmdb_url"],
                    similarity=round(similarity, 4),
                    rating_score=round(rating_score, 4),
                    vote_confidence=round(vote_conf, 4),
                    final_score=final_score,
                )
            )

        scored_picks.sort(key=lambda p: p.final_score, reverse=True)
        return RetrievalResult(
            status="ok",
            parsed_query=parsed,
            eligible_count=len(eligible_ids),
            picks=scored_picks[:top_k],
            seed_title=seed_row,
        )

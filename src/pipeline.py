"""End-to-end Movie Buddy pipeline: Pre-Guard -> Retrieval -> Groq Generation -> Post-Guard."""

from __future__ import annotations

import time
from typing import Any

from src.generation.generator import GenerationResult, MovieGenerator
from src.guardrails.guard import check_input, verify_output
from src.retrieval.retriever import MovieRetriever


class MovieBuddyPipeline:
    """Coordinates retrieval, Groq generation, and plain-Python guardrails."""

    def __init__(
        self,
        retriever: MovieRetriever | None = None,
        generator: MovieGenerator | None = None,
    ) -> None:
        self.retriever = retriever or MovieRetriever()
        self.generator = generator or MovieGenerator()
        self._catalog_titles = {
            (row.get("title") or "").strip().lower()
            for row in self.retriever.catalog_list
            if row.get("title")
        }

    def run(
        self,
        query: str,
        top_k: int = 5,
        history: list[dict[str, str]] | None = None,
    ) -> GenerationResult:
        t0 = time.perf_counter()
        guard_in = check_input(query, catalog_titles=self._catalog_titles)
        if not guard_in.allowed:
            return GenerationResult(
                status=guard_in.status,
                model=self.generator.model,
                used_fallback=False,
                latency_seconds=round(time.perf_counter() - t0, 3),
                summary=guard_in.message,
                cards=[],
            )

        retrieval_res = self.retriever.retrieve(guard_in.sanitized_query, top_k=top_k)
        gen_res = self.generator.generate(
            guard_in.sanitized_query, retrieval_res, history=history
        )
        verified = verify_output(
            gen_res,
            retrieval_res,
            self.retriever.catalog_by_id,
            spoiler_requested=guard_in.spoiler_requested,
        )
        verified.latency_seconds = round(time.perf_counter() - t0, 3)
        return verified

"""Phase 5 unit tests for grounded Groq generation and deterministic card assembly."""

import json
from types import SimpleNamespace

from src.config import GROQ_MAX_TOKENS, GROQ_MODEL, GROQ_TEMPERATURE
from src.generation.generator import MovieGenerator
from src.generation.prompts import SYSTEM_PROMPT
from src.retrieval.filter_parser import parse_query
from src.retrieval.retriever import RetrievalPick, RetrievalResult


def _sample_pick(title_id: str = "m_191714") -> RetrievalPick:
    return RetrievalPick(
        title_id=title_id,
        title="The Lunchbox",
        type="Movie",
        release_year=2013,
        language="Hindi",
        runtime_min=104,
        seasons=None,
        episodes=None,
        rating=7.4,
        vote_count=1500,
        certification_in="U",
        intensity="Light",
        genres=["Drama", "Romance"],
        mood=["Comforting", "Hopeful"],
        themes=["Friendship"],
        watch_with=["Family", "Alone"],
        hook="A mistaken delivery in Mumbai's famously efficient lunchbox service connects a lonely housewife and an older man.",
        overview="Ila, a lonely housewife, tries to win back her husband's affection through her cooking, but her lunchbox is mistakenly delivered to Saajan.",
        where_to_watch=[
            {
                "platform_group": "JioHotstar",
                "access_type": "Free with ads",
                "as_of": "2026-11-21",
            }
        ],
        tmdb_url="https://www.themoviedb.org/movie/191714",
        similarity=0.6011,
        rating_score=0.74,
        vote_confidence=0.7351,
        final_score=0.6353,
    )


class _FakeCompletions:
    def __init__(self, payload: dict | Exception) -> None:
        self.payload = payload

    def create(self, **kwargs):
        if isinstance(self.payload, Exception):
            raise self.payload
        msg = SimpleNamespace(content=json.dumps(self.payload))
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


class _FakeGroq:
    def __init__(self, payload: dict | Exception) -> None:
        self.chat = SimpleNamespace(completions=_FakeCompletions(payload))


def test_env_model_and_prompt_settings() -> None:
    assert GROQ_MODEL == "openai/gpt-oss-20b"
    assert GROQ_TEMPERATURE == 0.2
    assert GROQ_MAX_TOKENS == 500
    assert "openai/gpt-oss-20b" in SYSTEM_PROMPT
    assert "temperature 0.2" in SYSTEM_PROMPT
    assert "max_tokens 500" in SYSTEM_PROMPT


def test_generator_rejects_invented_ids_and_preserves_catalog_facts() -> None:
    pick = _sample_pick("m_191714")
    retrieval = RetrievalResult(
        status="ok",
        parsed_query=parse_query("light Hindi movie under 2 hours free"),
        eligible_count=1,
        picks=[pick],
    )
    fake_client = _FakeGroq(
        {
            "summary": "Here is a comforting Hindi pick from our catalog.",
            "why_matches": {
                "m_191714": "A gentle, uplifting Mumbai story about unexpected connection under two hours.",
                "m_fake_999": "Inception is also great!",
            },
        }
    )
    gen = MovieGenerator(api_key="dummy", client=fake_client)
    res = gen.generate("light Hindi movie under 2 hours free", retrieval)

    assert res.status == "ok"
    assert res.used_fallback is False
    assert len(res.cards) == 1
    card = res.cards[0]
    assert card.title_id == "m_191714"
    assert card.title == "The Lunchbox"
    assert card.runtime_display == "104 min"
    assert card.where_to_watch[0]["as_of"] == "2026-11-21"
    assert "unexpected connection" in card.why_it_matches


def test_generator_falls_back_cleanly_on_groq_error() -> None:
    pick = _sample_pick("m_191714")
    retrieval = RetrievalResult(
        status="ok",
        parsed_query=parse_query("light Hindi movie"),
        eligible_count=1,
        picks=[pick],
    )
    gen = MovieGenerator(api_key="dummy", client=_FakeGroq(RuntimeError("429 rate limit")))
    res = gen.generate("light Hindi movie", retrieval)

    assert res.status == "ok"
    assert res.used_fallback is True
    assert len(res.cards) == 1
    assert res.cards[0].title == "The Lunchbox"
    assert res.cards[0].why_it_matches


def test_generator_no_matches_returns_zero_cards() -> None:
    retrieval = RetrievalResult(
        status="no_matches",
        parsed_query=parse_query("free movie on Netflix"),
        eligible_count=0,
        picks=[],
        relaxations=[{"filter": "free_only", "suggestion": "Allow subscription/paid options", "matching_count": 50}],
        message="Nothing in the 3,000-title dataset matches all of your filters.",
    )
    fake_client = _FakeGroq(
        {
            "summary": "Nothing in the 3,000-title dataset matches. Try allowing subscription options on Netflix.",
            "why_matches": {},
        }
    )
    gen = MovieGenerator(api_key="dummy", client=fake_client)
    res = gen.generate("free movie on Netflix", retrieval)

    assert res.status == "no_matches"
    assert res.cards == []
    assert "Nothing in the 3,000-title dataset matches" in res.summary

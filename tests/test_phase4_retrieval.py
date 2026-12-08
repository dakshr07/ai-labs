"""Phase 4 tests for deterministic filter parsing and pre-filtered ChromaDB retrieval."""

import pytest

from src.retrieval.filter_parser import parse_query
from src.retrieval.retriever import MovieRetriever


@pytest.fixture(scope="module")
def retriever() -> MovieRetriever:
    return MovieRetriever()


def test_parse_compound_query() -> None:
    parsed = parse_query(
        "Something light about friendship, Kannada or Hindi, under 2 hours, free to watch"
    )
    assert set(parsed.languages) == {"Kannada", "Hindi"}
    assert parsed.max_runtime_min == 120
    assert parsed.free_only is True
    assert parsed.intensities == ["Light"]


def test_parse_industry_cert_and_exclusions() -> None:
    parsed = parse_query(
        "90s Sandalwood comedy for kids U rated, no violence, no gore"
    )
    assert parsed.languages == ["Kannada"]
    assert parsed.eras == ["1990s"]
    assert parsed.genres == ["Comedy"]
    assert parsed.certifications == ["U"]
    assert set(parsed.exclude_content_notes) == {"Violence", "Gore"}


def test_retrieval_compound_query_respects_all_filters(retriever: MovieRetriever) -> None:
    res = retriever.retrieve(
        "Something light about friendship, Kannada or Hindi, under 2 hours, free to watch"
    )
    assert res.status == "ok"
    assert 1 <= len(res.picks) <= 5
    for pick in res.picks:
        assert pick.language in {"Kannada", "Hindi"}
        assert pick.intensity == "Light"
        assert pick.runtime_min is not None and pick.runtime_min <= 120
        assert any(
            opt["access_type"] in {"Free", "Free with ads"}
            for opt in pick.where_to_watch
        )


def test_retrieval_strict_u_excludes_unknown_cert(retriever: MovieRetriever) -> None:
    res = retriever.retrieve("U rated Tamil comedy movie")
    assert res.status == "ok"
    assert 1 <= len(res.picks) <= 5
    for pick in res.picks:
        assert pick.certification_in == "U"
        assert pick.language == "Tamil"
        assert pick.type == "Movie"


def test_retrieval_more_like_in_and_out_of_dataset(retriever: MovieRetriever) -> None:
    hit = retriever.retrieve("More like Drishyam 2")
    assert hit.status == "ok"
    assert hit.seed_title is not None
    assert hit.seed_title["title_id"] == "m_1029827"
    assert 1 <= len(hit.picks) <= 5
    assert all(p.title_id != "m_1029827" for p in hit.picks)

    miss = retriever.retrieve("More like ZyxwvutNonExistentFilm1921")
    assert miss.status == "seed_not_found"
    assert miss.picks == []
    assert "not in our 3,000-title dataset" in miss.message


def test_retrieval_zero_match_reports_relaxations(retriever: MovieRetriever) -> None:
    res = retriever.retrieve(
        "Kannada sci-fi series from 1980s free to watch on Crunchyroll"
    )
    assert res.status == "no_matches"
    assert res.picks == []
    assert "Nothing in the 3,000-title dataset matches" in res.message
    assert len(res.relaxations) >= 1

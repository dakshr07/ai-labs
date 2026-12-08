"""Phase 1 unit and integration tests for cleaned datasets in data/processed/."""

import json

from src.config import PROCESSED_DIR
from src.ingest.load_clean import normalize_certification


def test_processed_files_exist_with_expected_counts() -> None:
    expected = {
        "titles_clean.json": 3000,
        "where_to_watch_clean.json": 8886,
        "data_dictionary.json": 46,
        "sources_and_credits.json": 5,
        "catalog.json": 3000,
    }
    for filename, count in expected.items():
        path = PROCESSED_DIR / filename
        assert path.is_file(), f"Missing {path}"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert len(data) == count, f"Expected {count} rows in {filename}, got {len(data)}"


def test_certification_cleaning_rules() -> None:
    assert normalize_certification(None) == "Unknown"
    assert normalize_certification("") == "Unknown"
    assert normalize_certification("   ") == "Unknown"
    assert normalize_certification("UA ") == "UA"
    assert normalize_certification("U/A") == "UA"
    assert normalize_certification("U/A 13+") == "U/A 13+"

    titles = json.loads((PROCESSED_DIR / "titles_clean.json").read_text(encoding="utf-8"))
    certs = {t["certification_in"] for t in titles}
    assert "" not in certs
    assert None not in certs
    assert "UA " not in certs
    assert "U/A" not in certs
    assert "Unknown" in certs


def test_catalog_join_and_free_flag_alignment() -> None:
    catalog = json.loads((PROCESSED_DIR / "catalog.json").read_text(encoding="utf-8"))
    movies = sum(1 for row in catalog if row["type"] == "Movie")
    series = sum(1 for row in catalog if row["type"] == "Series")
    assert movies == 2477
    assert series == 523

    for row in catalog:
        assert row["title_id"].startswith(("m_", "tv_"))
        assert row["tmdb_url"]
        assert row["search_text"]
        assert row["has_plot"] is True
        assert isinstance(row["where_to_watch"], list)
        assert len(row["where_to_watch"]) >= 1
        expected_free = any(
            opt["access_type"] in {"Free", "Free with ads"}
            for opt in row["where_to_watch"]
        )
        assert row["free_to_watch"] is expected_free
        for opt in row["where_to_watch"]:
            assert opt["region"] == "IN"
            assert opt["platform_group"]
            assert opt["as_of"] == "2026-11-21"

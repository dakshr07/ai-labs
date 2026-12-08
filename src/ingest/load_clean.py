"""Phase 1: Load and clean all sheets from movie_buddy_starter_3000.xlsx."""

from __future__ import annotations

from datetime import date, datetime
import json
from pathlib import Path
import re
from typing import Any

import openpyxl

from src.config import DATA_FILE, PROCESSED_DIR

REQUIRED_SHEETS = (
    "Titles",
    "Where to watch",
    "Data dictionary",
    "Sources and credits",
)

REQUIRED_TITLE_COLUMNS = {
    "title_id",
    "type",
    "title",
    "original_title",
    "language",
    "industry",
    "origin_country",
    "release_year",
    "era",
    "runtime_min",
    "length_bucket",
    "seasons",
    "episodes",
    "binge_hours",
    "status",
    "certification_in",
    "genres",
    "keywords",
    "mood",
    "themes",
    "intensity",
    "watch_with",
    "content_notes",
    "hook",
    "overview",
    "director_or_creator",
    "top_cast",
    "rating",
    "vote_count",
    "popularity",
    "streaming_in",
    "free_to_watch",
    "watch_page_url",
    "poster_url",
    "tmdb_url",
    "imdb_url",
    "has_plot",
    "search_text",
    "data_as_of",
}

REQUIRED_WTW_COLUMNS = {
    "title_id",
    "title",
    "platform",
    "platform_group",
    "access_type",
    "region",
    "as_of",
}

ACCESS_PRIORITY = {
    "Free": 0,
    "Free with ads": 1,
    "Subscription": 2,
    "Rent": 3,
    "Buy": 4,
}


def _clean_str(val: Any) -> str | None:
    if val is None:
        return None
    text = str(val).strip()
    return text if text != "" else None


def _clean_int(val: Any) -> int | None:
    if val is None or str(val).strip() == "":
        return None
    return int(round(float(val)))


def _clean_float(val: Any) -> float | None:
    if val is None or str(val).strip() == "":
        return None
    return round(float(val), 2)


def _clean_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if val is None:
        return False
    if isinstance(val, (int, float)):
        return bool(int(val))
    text = str(val).strip().lower()
    return text in {"1", "true", "yes", "y"}


def _clean_date(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, (datetime, date)):
        return val.strftime("%Y-%m-%d")
    text = str(val).strip()
    return text[:10] if text else None


def _split_csv(val: Any) -> list[str]:
    text = _clean_str(val)
    if not text:
        return []
    seen: set[str] = set()
    items: list[str] = []
    for part in text.split(","):
        cleaned = part.strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            items.append(cleaned)
    return items


def normalize_certification(val: Any) -> str:
    """Clean Indian certificate per Data dictionary; empty -> 'Unknown'."""
    text = _clean_str(val)
    if not text:
        return "Unknown"
    if text == "U/A":
        return "UA"
    return text


def _fallback_hook(hook: str | None, overview: str | None) -> str:
    if hook:
        return hook
    if not overview:
        return ""
    first_sentence = re.split(r"(?<=[.!?])\s+", overview.strip(), maxsplit=1)[0]
    return first_sentence.strip()


def _read_sheet_dicts(wb: openpyxl.Workbook, sheet_name: str) -> list[dict[str, Any]]:
    ws = wb[sheet_name]
    rows = [
        row
        for row in ws.iter_rows(values_only=True)
        if any(cell is not None and str(cell).strip() != "" for cell in row)
    ]
    if not rows:
        raise ValueError(f"Sheet '{sheet_name}' is empty.")
    headers = [str(col).strip() for col in rows[0]]
    records: list[dict[str, Any]] = []
    for row in rows[1:]:
        padded = list(row) + [None] * max(0, len(headers) - len(row))
        records.append(dict(zip(headers, padded[: len(headers)])))
    return records


def clean_titles(raw_titles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not raw_titles:
        raise ValueError("Titles sheet has no data rows.")
    missing_cols = REQUIRED_TITLE_COLUMNS - set(raw_titles[0].keys())
    if missing_cols:
        raise ValueError(f"Titles sheet missing columns: {sorted(missing_cols)}")

    cleaned: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for row in raw_titles:
        title_id = _clean_str(row["title_id"])
        if not title_id:
            raise ValueError("Encountered Title row without title_id.")
        if title_id in seen_ids:
            raise ValueError(f"Duplicate title_id found: {title_id}")
        seen_ids.add(title_id)

        overview = _clean_str(row["overview"])
        hook = _fallback_hook(_clean_str(row["hook"]), overview)
        search_text = _clean_str(row["search_text"])
        if not search_text:
            raise ValueError(f"Missing search_text for {title_id}")

        record: dict[str, Any] = {
            "title_id": title_id,
            "type": _clean_str(row["type"]),
            "title": _clean_str(row["title"]),
            "original_title": _clean_str(row["original_title"]),
            "language": _clean_str(row["language"]),
            "industry": _clean_str(row["industry"]),
            "origin_country": _split_csv(row["origin_country"]),
            "release_year": _clean_int(row["release_year"]),
            "era": _clean_str(row["era"]),
            "runtime_min": _clean_int(row["runtime_min"]),
            "length_bucket": _clean_str(row["length_bucket"]),
            "seasons": _clean_int(row["seasons"]),
            "episodes": _clean_int(row["episodes"]),
            "binge_hours": _clean_float(row["binge_hours"]),
            "status": _clean_str(row["status"]),
            "certification_in": normalize_certification(row["certification_in"]),
            "genres": _split_csv(row["genres"]),
            "keywords": _split_csv(row["keywords"]),
            "mood": _split_csv(row["mood"]),
            "themes": _split_csv(row["themes"]),
            "intensity": _clean_str(row["intensity"]),
            "watch_with": _split_csv(row["watch_with"]),
            "content_notes": _split_csv(row["content_notes"]),
            "hook": hook,
            "overview": overview or "",
            "director_or_creator": _split_csv(row["director_or_creator"]),
            "top_cast": _split_csv(row["top_cast"]),
            "rating": _clean_float(row["rating"]),
            "vote_count": _clean_int(row["vote_count"]),
            "popularity": _clean_float(row["popularity"]),
            "streaming_in": _split_csv(row["streaming_in"]),
            "free_to_watch": _clean_bool(row["free_to_watch"]),
            "watch_page_url": _clean_str(row["watch_page_url"]),
            "poster_url": _clean_str(row["poster_url"]),
            "tmdb_url": _clean_str(row["tmdb_url"]),
            "imdb_url": _clean_str(row["imdb_url"]),
            "has_plot": _clean_bool(row["has_plot"]),
            "search_text": search_text,
            "data_as_of": _clean_date(row["data_as_of"]),
        }
        cleaned.append(record)

    return cleaned


def clean_where_to_watch(
    raw_wtw: list[dict[str, Any]], valid_title_ids: set[str]
) -> list[dict[str, Any]]:
    if not raw_wtw:
        raise ValueError("Where to watch sheet has no data rows.")
    missing_cols = REQUIRED_WTW_COLUMNS - set(raw_wtw[0].keys())
    if missing_cols:
        raise ValueError(f"Where to watch sheet missing columns: {sorted(missing_cols)}")

    cleaned: list[dict[str, Any]] = []
    for row in raw_wtw:
        title_id = _clean_str(row["title_id"])
        if not title_id or title_id not in valid_title_ids:
            raise ValueError(f"Orphan or missing title_id in Where to watch: {title_id}")

        region = _clean_str(row["region"])
        if region != "IN":
            raise ValueError(f"Unexpected region '{region}' for {title_id}; expected 'IN'.")

        cleaned.append(
            {
                "title_id": title_id,
                "title": _clean_str(row["title"]),
                "platform": _clean_str(row["platform"]),
                "platform_group": _clean_str(row["platform_group"]),
                "access_type": _clean_str(row["access_type"]),
                "region": region,
                "as_of": _clean_date(row["as_of"]),
            }
        )
    return cleaned


def clean_data_dictionary(raw_dd: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "sheet": _clean_str(r.get("sheet")),
            "column": _clean_str(r.get("column")),
            "meaning": _clean_str(r.get("meaning")),
            "source": _clean_str(r.get("source")),
            "used_for": _clean_str(r.get("used_for")),
        }
        for r in raw_dd
        if _clean_str(r.get("column"))
    ]


def clean_sources_and_credits(raw_sc: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "item": _clean_str(r.get("item")),
            "credit": _clean_str(r.get("credit")),
        }
        for r in raw_sc
        if _clean_str(r.get("item"))
    ]


def build_joined_catalog(
    titles: list[dict[str, Any]], wtw: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Join Where to watch entries onto each title using platform_group & access priority."""
    watch_by_id: dict[str, list[dict[str, Any]]] = {}
    for entry in wtw:
        watch_by_id.setdefault(entry["title_id"], []).append(
            {
                "platform": entry["platform"],
                "platform_group": entry["platform_group"],
                "access_type": entry["access_type"],
                "region": entry["region"],
                "as_of": entry["as_of"],
            }
        )

    catalog: list[dict[str, Any]] = []
    for title in titles:
        options = sorted(
            watch_by_id.get(title["title_id"], []),
            key=lambda x: (
                ACCESS_PRIORITY.get(x["access_type"] or "", 99),
                x["platform_group"] or "",
            ),
        )
        platform_groups: list[str] = []
        seen_pg: set[str] = set()
        for opt in options:
            pg = opt["platform_group"]
            if pg and pg not in seen_pg:
                seen_pg.add(pg)
                platform_groups.append(pg)

        has_free_access = any(
            opt["access_type"] in {"Free", "Free with ads"} for opt in options
        )
        enriched = dict(title)
        enriched["free_to_watch"] = has_free_access
        enriched["platform_groups"] = platform_groups
        enriched["where_to_watch"] = options
        catalog.append(enriched)

    return catalog


def run_phase1(
    excel_path: Path = DATA_FILE, output_dir: Path = PROCESSED_DIR
) -> dict[str, Any]:
    """Load all sheets from Excel, clean per Data dictionary, and save JSON files."""
    if not excel_path.is_file():
        raise FileNotFoundError(f"Dataset file not found: {excel_path}")

    wb = openpyxl.load_workbook(excel_path, read_only=True, data_only=True)
    try:
        missing_sheets = [s for s in REQUIRED_SHEETS if s not in wb.sheetnames]
        if missing_sheets:
            raise ValueError(f"Workbook missing required sheets: {missing_sheets}")

        raw_titles = _read_sheet_dicts(wb, "Titles")
        raw_wtw = _read_sheet_dicts(wb, "Where to watch")
        raw_dd = _read_sheet_dicts(wb, "Data dictionary")
        raw_sc = _read_sheet_dicts(wb, "Sources and credits")
    finally:
        wb.close()

    titles = clean_titles(raw_titles)
    valid_ids = {t["title_id"] for t in titles}
    where_to_watch = clean_where_to_watch(raw_wtw, valid_ids)
    data_dictionary = clean_data_dictionary(raw_dd)
    sources_and_credits = clean_sources_and_credits(raw_sc)
    catalog = build_joined_catalog(titles, where_to_watch)

    output_dir.mkdir(parents=True, exist_ok=True)
    outputs = {
        "titles_clean.json": titles,
        "where_to_watch_clean.json": where_to_watch,
        "data_dictionary.json": data_dictionary,
        "sources_and_credits.json": sources_and_credits,
        "catalog.json": catalog,
    }
    for filename, payload in outputs.items():
        (output_dir / filename).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    return {
        "counts": {
            "titles": len(titles),
            "where_to_watch": len(where_to_watch),
            "data_dictionary": len(data_dictionary),
            "sources_and_credits": len(sources_and_credits),
            "catalog": len(catalog),
        },
        "output_dir": str(output_dir),
    }


if __name__ == "__main__":
    summary = run_phase1()
    print("Phase 1 Summary:", json.dumps(summary, indent=2))

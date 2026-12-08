"""Phase 1: Load all sheets from the starter workbook, clean per Data dictionary, and save to data/processed."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import openpyxl

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_WORKBOOK_PATH = ROOT_DIR / "Data" / "movie_buddy_starter_3000.xlsx"
DEFAULT_OUTPUT_DIR = ROOT_DIR / "Data" / "processed"

INT_COLUMNS = ("release_year", "runtime_min", "seasons", "episodes", "vote_count")
FLOAT_COLUMNS = ("binge_hours", "rating", "popularity")
BOOL_COLUMNS = ("free_to_watch", "has_plot")
TAG_LIST_COLUMNS = (
    "genres",
    "keywords",
    "mood",
    "themes",
    "watch_with",
    "content_notes",
    "streaming_in",
)


def _clean_str(value: Any) -> str | None:
    """Return a trimmed string or None when empty."""
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def _parse_int(value: Any) -> int | None:
    """Parse an integer value safely, returning None when blank."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return int(float(value))


def _parse_float(value: Any) -> float | None:
    """Parse a float value safely, returning None when blank."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return round(float(value), 4)


def _parse_bool(value: Any) -> bool:
    """Normalize spreadsheet boolean values."""
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().upper() == "TRUE"


def normalize_certificate(value: Any) -> str:
    """Normalize India certificate: empty -> 'Unknown', unify UA / U/A variants."""
    text = _clean_str(value)
    if text is None:
        return "Unknown"
    if text in {"UA", "U/A"}:
        return "UA"
    return text


def split_tags(value: Any) -> list[str]:
    """Split comma-separated metadata tags into deduplicated trimmed tokens."""
    text = _clean_str(value)
    if text is None:
        return []
    seen: set[str] = set()
    tokens: list[str] = []
    for raw in text.split(","):
        token = raw.strip()
        if token and token not in seen:
            seen.add(token)
            tokens.append(token)
    return tokens


def _load_non_empty_sheet_rows(workbook: openpyxl.Workbook, sheet_name: str) -> list[dict[str, Any]]:
    """Read a worksheet into a list of dicts, skipping trailing completely empty rows."""
    ws = workbook[sheet_name]
    rows_iter = ws.iter_rows(values_only=True)
    header_row = next(rows_iter)
    headers = [str(col).strip() for col in header_row]

    records: list[dict[str, Any]] = []
    for row in rows_iter:
        if not any(cell is not None and str(cell).strip() != "" for cell in row):
            continue
        record = {headers[idx]: row[idx] if idx < len(row) else None for idx in range(len(headers))}
        records.append(record)
    return records


def clean_title_row(raw: dict[str, Any]) -> dict[str, Any]:
    """Clean and normalize a single row from the Titles sheet."""
    cleaned: dict[str, Any] = {}
    for key, value in raw.items():
        if key in INT_COLUMNS:
            cleaned[key] = _parse_int(value)
        elif key in FLOAT_COLUMNS:
            cleaned[key] = _parse_float(value)
        elif key in BOOL_COLUMNS:
            cleaned[key] = _parse_bool(value)
        elif key == "certification_in":
            cleaned[key] = normalize_certificate(value)
        else:
            cleaned[key] = _clean_str(value)

    for tag_col in TAG_LIST_COLUMNS:
        tokens = split_tags(cleaned.get(tag_col))
        cleaned[f"{tag_col}_list"] = tokens
        cleaned[tag_col] = ", ".join(tokens) if tokens else None

    return cleaned


def clean_where_to_watch_row(raw: dict[str, Any]) -> dict[str, Any]:
    """Clean and normalize a single row from the Where to watch sheet."""
    return {
        "title_id": _clean_str(raw.get("title_id")),
        "title": _clean_str(raw.get("title")),
        "platform": _clean_str(raw.get("platform")),
        "platform_group": _clean_str(raw.get("platform_group")),
        "access_type": _clean_str(raw.get("access_type")),
        "region": _clean_str(raw.get("region")),
        "as_of": _clean_str(raw.get("as_of")),
    }


def clean_text_dict_row(raw: dict[str, Any]) -> dict[str, str | None]:
    """Trim whitespace across all values of a reference sheet row."""
    return {key: _clean_str(value) for key, value in raw.items()}


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def run_phase1_cleaning(
    workbook_path: Path = DEFAULT_WORKBOOK_PATH,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
) -> dict[str, Any]:
    """Load all 4 sheets from the starter workbook, clean them, and persist to data/processed."""
    output_dir.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.load_workbook(workbook_path, read_only=True, data_only=True)
    try:
        raw_titles = _load_non_empty_sheet_rows(wb, "Titles")
        raw_wtw = _load_non_empty_sheet_rows(wb, "Where to watch")
        raw_dd = _load_non_empty_sheet_rows(wb, "Data dictionary")
        raw_sc = _load_non_empty_sheet_rows(wb, "Sources and credits")
    finally:
        wb.close()

    titles = [clean_title_row(row) for row in raw_titles]
    where_to_watch = [clean_where_to_watch_row(row) for row in raw_wtw]
    data_dictionary = [clean_text_dict_row(row) for row in raw_dd]
    sources_and_credits = [clean_text_dict_row(row) for row in raw_sc]

    title_ids = {row["title_id"] for row in titles if row.get("title_id")}
    orphan_wtw = [row for row in where_to_watch if row.get("title_id") not in title_ids]
    if orphan_wtw:
        raise ValueError(f"Found {len(orphan_wtw)} Where to watch rows with unknown title_id")

    wtw_by_title: dict[str, list[dict[str, Any]]] = {tid: [] for tid in title_ids}
    for row in where_to_watch:
        tid = row["title_id"]
        wtw_by_title[tid].append(
            {
                "platform": row["platform"],
                "platform_group": row["platform_group"],
                "access_type": row["access_type"],
                "region": row["region"],
                "as_of": row["as_of"],
            }
        )

    # Enrich cleaned titles with canonical platform_groups and access_types from Where to watch
    for row in titles:
        options = wtw_by_title.get(row["title_id"], [])
        row["platform_groups"] = list(dict.fromkeys(opt["platform_group"] for opt in options if opt["platform_group"]))
        row["access_types"] = list(dict.fromkeys(opt["access_type"] for opt in options if opt["access_type"]))

    cert_counts = dict(Counter(row["certification_in"] for row in titles))
    summary = {
        "row_counts": {
            "Titles": len(titles),
            "Where to watch": len(where_to_watch),
            "Data dictionary": len(data_dictionary),
            "Sources and credits": len(sources_and_credits),
        },
        "unique_title_ids_in_titles": len(title_ids),
        "unique_title_ids_with_watch_options": sum(1 for opts in wtw_by_title.values() if opts),
        "certification_distribution": cert_counts,
        "output_files": [
            "titles_cleaned.json",
            "where_to_watch_cleaned.json",
            "where_to_watch_by_title.json",
            "data_dictionary.json",
            "sources_and_credits.json",
            "cleaning_summary.json",
        ],
    }

    _write_json(output_dir / "titles_cleaned.json", titles)
    _write_json(output_dir / "where_to_watch_cleaned.json", where_to_watch)
    _write_json(output_dir / "where_to_watch_by_title.json", wtw_by_title)
    _write_json(output_dir / "data_dictionary.json", data_dictionary)
    _write_json(output_dir / "sources_and_credits.json", sources_and_credits)
    _write_json(output_dir / "cleaning_summary.json", summary)

    return summary


if __name__ == "__main__":
    result = run_phase1_cleaning()
    print(json.dumps(result, indent=2, ensure_ascii=False))

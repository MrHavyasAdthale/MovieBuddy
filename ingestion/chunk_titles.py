"""Phase 2: Build 1-document-per-title chunks with ChromaDB-safe metadata and save to Data/processed."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_PROCESSED_DIR = ROOT_DIR / "Data" / "processed"

REQUIRED_STR_FIELDS = (
    "title_id",
    "title",
    "type",
    "language",
    "industry",
    "era",
    "certification_in",
    "intensity",
    "data_as_of",
)
OPTIONAL_STR_FIELDS = ("original_title", "origin_country", "length_bucket", "status")
OPTIONAL_INT_FIELDS = ("release_year", "runtime_min", "seasons", "episodes", "vote_count")
OPTIONAL_FLOAT_FIELDS = ("binge_hours", "rating", "popularity")
BOOL_FIELDS = ("free_to_watch", "has_plot")

TAG_LIST_TO_META_KEY = {
    "genres_list": "genres_tags",
    "mood_list": "mood_tags",
    "themes_list": "themes_tags",
    "watch_with_list": "watch_with_tags",
    "content_notes_list": "content_notes_tags",
    "platform_groups": "platform_groups_tags",
    "access_types": "access_types_tags",
}


def encode_tag_pipe(values: list[str] | None) -> str:
    """Encode a list of tags as a pipe-delimited string for ChromaDB primitive compliance."""
    if not values:
        return ""
    cleaned = [v.strip() for v in values if v and v.strip()]
    return f"|{'|'.join(cleaned)}|" if cleaned else ""


def build_chroma_metadata(title_row: dict[str, Any], wtw_options: list[dict[str, Any]]) -> dict[str, str | int | float | bool]:
    """Build a flat ChromaDB-compatible metadata dict (str/int/float/bool only, no None)."""
    meta: dict[str, str | int | float | bool] = {}

    for field in REQUIRED_STR_FIELDS:
        val = title_row.get(field)
        if not val or not isinstance(val, str):
            raise ValueError(f"Missing required string field '{field}' for {title_row.get('title_id')}")
        meta[field] = val

    for field in OPTIONAL_STR_FIELDS:
        val = title_row.get(field)
        if val is not None and str(val).strip():
            meta[field] = str(val).strip()

    for field in OPTIONAL_INT_FIELDS:
        val = title_row.get(field)
        if val is not None:
            meta[field] = int(val)

    for field in OPTIONAL_FLOAT_FIELDS:
        val = title_row.get(field)
        if val is not None:
            meta[field] = float(val)

    for field in BOOL_FIELDS:
        meta[field] = bool(title_row.get(field, False))

    for src_key, dst_key in TAG_LIST_TO_META_KEY.items():
        meta[dst_key] = encode_tag_pipe(title_row.get(src_key))

    # Store India availability freshness date from Where to watch rows
    as_of_dates = sorted({opt["as_of"] for opt in wtw_options if opt.get("as_of")})
    if as_of_dates:
        meta["watch_as_of"] = as_of_dates[-1]

    return meta


def build_chunk_record(title_row: dict[str, Any], wtw_options: list[dict[str, Any]]) -> dict[str, Any]:
    """Create a single entity-level chunk record for a title."""
    title_id = title_row.get("title_id")
    search_text = (title_row.get("search_text") or "").strip()
    if not title_id:
        raise ValueError("Title record missing title_id")
    if not search_text:
        raise ValueError(f"Title '{title_id}' has empty search_text")
    if not title_row.get("has_plot"):
        raise ValueError(f"Title '{title_id}' has has_plot=False")

    return {
        "id": title_id,
        "document": search_text,
        "metadata": build_chroma_metadata(title_row, wtw_options),
    }


def run_phase2_chunking(processed_dir: Path = DEFAULT_PROCESSED_DIR) -> dict[str, Any]:
    """Generate 1-document-per-title chunks from cleaned Phase 1 outputs and save to Data/processed."""
    titles = json.loads((processed_dir / "titles_cleaned.json").read_text(encoding="utf-8"))
    wtw_by_title = json.loads((processed_dir / "where_to_watch_by_title.json").read_text(encoding="utf-8"))

    chunks: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for row in titles:
        tid = row["title_id"]
        if tid in seen_ids:
            raise ValueError(f"Duplicate title_id encountered: {tid}")
        seen_ids.add(tid)
        chunks.append(build_chunk_record(row, wtw_by_title.get(tid, [])))

    char_lengths = [len(c["document"]) for c in chunks]
    word_lengths = [len(c["document"].split()) for c in chunks]
    sorted_chars = sorted(char_lengths)
    n = len(chunks)

    summary = {
        "strategy": "1-document-per-title (entity-level) using search_text + separated primitive metadata",
        "total_chunks": n,
        "unique_ids": len(seen_ids),
        "char_length_stats": {
            "min": min(char_lengths),
            "median": sorted_chars[n // 2],
            "p95": sorted_chars[int(n * 0.95)],
            "max": max(char_lengths),
            "avg": round(sum(char_lengths) / n, 1),
        },
        "word_length_stats": {
            "min": min(word_lengths),
            "max": max(word_lengths),
            "avg": round(sum(word_lengths) / n, 1),
        },
        "output_file": "chunks.json",
    }

    (processed_dir / "chunks.json").write_text(
        json.dumps(chunks, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (processed_dir / "chunks_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return summary


if __name__ == "__main__":
    result = run_phase2_chunking()
    print(json.dumps(result, indent=2, ensure_ascii=False))

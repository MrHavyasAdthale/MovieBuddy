"""Phase 1 tests: validate cleaned outputs in Data/processed per Data dictionary & EC-DATA rules."""

import json
from pathlib import Path

from ingestion.load_and_clean import normalize_certificate, split_tags

ROOT = Path(__file__).resolve().parent.parent
PROCESSED = ROOT / "Data" / "processed"


def test_processed_files_exist():
    expected = [
        "titles_cleaned.json",
        "where_to_watch_cleaned.json",
        "where_to_watch_by_title.json",
        "data_dictionary.json",
        "sources_and_credits.json",
        "cleaning_summary.json",
    ]
    for name in expected:
        assert (PROCESSED / name).is_file(), f"Missing processed output: {name}"


def test_exact_sheet_row_counts():
    titles = json.loads((PROCESSED / "titles_cleaned.json").read_text(encoding="utf-8"))
    wtw = json.loads((PROCESSED / "where_to_watch_cleaned.json").read_text(encoding="utf-8"))
    dd = json.loads((PROCESSED / "data_dictionary.json").read_text(encoding="utf-8"))
    sc = json.loads((PROCESSED / "sources_and_credits.json").read_text(encoding="utf-8"))

    assert len(titles) == 3000
    assert len(wtw) == 8886
    assert len(dd) == 46
    assert len(sc) == 5


def test_certificate_normalization_ec_data_01_02():
    assert normalize_certificate(None) == "Unknown"
    assert normalize_certificate("   ") == "Unknown"
    assert normalize_certificate("UA ") == "UA"
    assert normalize_certificate("U/A") == "UA"
    assert normalize_certificate("U/A 13+") == "U/A 13+"

    titles = json.loads((PROCESSED / "titles_cleaned.json").read_text(encoding="utf-8"))
    certs = [t["certification_in"] for t in titles]
    assert all(c is not None and c != "" and c == c.strip() for c in certs)
    assert "UA " not in certs
    assert "U/A" not in certs
    assert certs.count("Unknown") == 1226
    assert certs.count("UA") == 542


def test_title_id_join_integrity_and_platform_groups():
    titles = json.loads((PROCESSED / "titles_cleaned.json").read_text(encoding="utf-8"))
    wtw = json.loads((PROCESSED / "where_to_watch_cleaned.json").read_text(encoding="utf-8"))
    wtw_by_title = json.loads((PROCESSED / "where_to_watch_by_title.json").read_text(encoding="utf-8"))

    title_ids = {t["title_id"] for t in titles}
    assert len(title_ids) == 3000
    assert all(row["title_id"] in title_ids for row in wtw)
    assert len(wtw_by_title) == 3000
    assert all(len(opts) > 0 for opts in wtw_by_title.values())
    assert all(row["platform_group"] for row in wtw)
    assert all(row["region"] == "IN" for row in wtw)


def test_tag_splitting_helper():
    assert split_tags("Drama, Comedy, Drama") == ["Drama", "Comedy"]
    assert split_tags(None) == []

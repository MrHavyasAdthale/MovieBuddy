"""Phase 4 tests: deterministic hybrid retrieval, filters, 'more like', and zero-match relaxation."""

from app.retriever import FREE_ACCESS_TYPES, parse_query, retrieve_recommendations


def test_parse_query_extracts_facts_free_and_runtime():
    parsed = parse_query("Something light about friendship, Kannada or Hindi, under 2 hours, free to watch")
    assert parsed.languages == ["Kannada", "Hindi"]
    assert parsed.intensity == "Light"
    assert parsed.max_runtime_min == 120
    assert parsed.free_only is True
    assert parsed.era is None  # Never forced unless requested


def test_multi_constraint_retrieval_enforces_all_filters():
    res = retrieve_recommendations(
        "Something light about friendship, Kannada or Hindi, under 2 hours, free to watch"
    )
    assert res["status"] == "ok"
    assert 1 <= len(res["picks"]) <= 5
    for pick in res["picks"]:
        assert pick["language"] in {"Kannada", "Hindi"}
        assert pick["intensity"] == "Light"
        assert pick["runtime_min"] is not None and pick["runtime_min"] < 120
        assert pick["free_to_watch"] is True
        assert any(opt["access_type"] in FREE_ACCESS_TYPES for opt in pick["where_to_watch"])


def test_family_safe_excludes_unknown_and_a_certificates():
    res = retrieve_recommendations("Family safe thriller movie on JioHotstar")
    assert res["status"] == "ok"
    assert 1 <= len(res["picks"]) <= 5
    for pick in res["picks"]:
        assert pick["certification_in"] not in {"A", "Unknown"}
        assert "Thriller" in (pick["genres"] or "")
        assert any(opt["platform_group"] == "JioHotstar" for opt in pick["where_to_watch"])


def test_more_like_in_dataset_and_out_of_dataset():
    in_res = retrieve_recommendations("more like Drishyam 2")
    assert in_res["status"] == "ok"
    assert in_res["seed_title"] == "Drishyam 2"
    assert 1 <= len(in_res["picks"]) <= 5
    assert all(p["title"] != "Drishyam 2" for p in in_res["picks"])

    out_res = retrieve_recommendations("more like Some Nonexistent Imaginary Film 9999")
    assert out_res["status"] == "seed_not_found"
    assert out_res["picks"] == []


def test_zero_match_returns_explicit_no_match_and_relaxation():
    res = retrieve_recommendations("1930s Kannada series on Crunchyroll free to watch")
    assert res["status"] == "no_match"
    assert res["picks"] == []
    assert "Nothing in the 3,000-title dataset matches" in res["message"]
    assert len(res["relaxation_suggestions"]) >= 1


def test_unsupported_language_returns_no_match():
    res = retrieve_recommendations("Light Marathi comedy movie")
    assert res["status"] == "no_match"
    assert res["picks"] == []
    assert "Marathi" in res["message"]

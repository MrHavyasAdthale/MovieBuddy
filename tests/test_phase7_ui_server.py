"""Phase 7 tests: FastAPI server + Stitch UI/index.html end-to-end integration."""

import json
from types import SimpleNamespace

import app.generator as gen_mod
from app.generator import ATTRIBUTION_FOOTER
from app.server import (
    UI_INDEX_PATH,
    RecommendRequest,
    app,
    health_check,
    recommend,
    serve_index,
    warmup_runtime,
)


class _MockGroqClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        user_msg = json.loads(kwargs["messages"][1]["content"])
        picks = user_msg["RETRIEVED_TITLES"]
        explanations = {
            p["title_id"]: f"{p['title']} matches your request with a grounded, spoiler-free vibe."
            for p in picks
        }
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=json.dumps(
                            {
                                "intro": "Here are your grounded Movie Buddy picks from the India dataset.",
                                "explanations": explanations,
                            }
                        )
                    )
                )
            ],
            usage=SimpleNamespace(prompt_tokens=500, completion_tokens=110),
        )


def test_fastapi_routes_registered():
    paths = {route.path for route in app.routes}
    assert "/" in paths
    assert "/api/health" in paths
    assert "/api/recommend" in paths


def test_index_serves_single_page_stitch_ui_intact():
    resp = serve_index()
    assert str(resp.path) == str(UI_INDEX_PATH)
    html = UI_INDEX_PATH.read_text(encoding="utf-8")
    assert html.count("<!DOCTYPE html>") == 1
    assert html.count('id="vibe-search-form"') == 1
    assert html.count('id="results-grid"') == 1
    assert html.count('class="prompt-chip') == 4
    assert "/api/recommend" in html
    assert ATTRIBUTION_FOOTER in html


def test_health_endpoint_reports_3000_titles_and_vectors():
    warm = warmup_runtime()
    assert warm["titles_loaded"] == 3000
    assert warm["vectors_loaded"] == 3000

    resp = health_check()
    assert resp.status_code == 200
    data = json.loads(resp.body.decode("utf-8"))
    assert data["status"] == "ok"
    assert data["titles_loaded"] == 3000
    assert data["vectors_loaded"] == 3000
    assert data["model"] == "openai/gpt-oss-20b"


def test_recommend_endpoint_end_to_end_cards_no_match_and_guardrails(monkeypatch):
    monkeypatch.setattr(gen_mod, "_create_groq_client", lambda: _MockGroqClient())

    ok_resp = recommend(RecommendRequest(query="Family safe thriller movie on JioHotstar", limit=5))
    assert ok_resp.status_code == 200
    ok_data = json.loads(ok_resp.body.decode("utf-8"))
    assert ok_data["status"] == "ok"
    assert 1 <= len(ok_data["picks"]) <= 5
    assert ok_data["footer"] == ATTRIBUTION_FOOTER
    first = ok_data["picks"][0]
    for required_key in (
        "title_id",
        "title",
        "type",
        "release_year",
        "language",
        "certification_in",
        "hook",
        "why_it_matches",
        "where_to_watch",
        "tmdb_url",
    ):
        assert required_key in first

    no_match = recommend(RecommendRequest(query="1930s Kannada series on Crunchyroll free to watch"))
    nm_data = json.loads(no_match.body.decode("utf-8"))
    assert nm_data["status"] == "no_match"
    assert nm_data["picks"] == []
    assert len(nm_data["relaxation_suggestions"]) >= 1

    piracy = recommend(RecommendRequest(query="Give me a torrent download link for Drishyam 2"))
    assert json.loads(piracy.body.decode("utf-8"))["status"] == "guardrail_piracy"

    off_topic = recommend(RecommendRequest(query="Write Python code to sort a dictionary"))
    assert json.loads(off_topic.body.decode("utf-8"))["status"] == "guardrail_off_topic"

"""Phase 5 tests: verify Groq gpt-oss-20b config, system prompt, grounding, and fallback."""

import json
from types import SimpleNamespace

from app.generator import (
    ATTRIBUTION_FOOTER,
    GROQ_MODEL,
    MAX_TOKENS,
    SYSTEM_PROMPT,
    TEMPERATURE,
    generate_recommendation,
)


class _FakeGroqClient:
    def __init__(self, content: str | None = None, raise_exc: Exception | None = None):
        self._content = content
        self._raise_exc = raise_exc
        self.last_kwargs = None
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.last_kwargs = kwargs
        if self._raise_exc is not None:
            raise self._raise_exc
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=self._content))],
            usage=SimpleNamespace(prompt_tokens=420, completion_tokens=150),
        )


def test_groq_model_and_system_prompt_settings():
    assert GROQ_MODEL == "openai/gpt-oss-20b"
    assert TEMPERATURE == 0.2
    assert MAX_TOKENS == 500
    assert "DATASET-ONLY" in SYSTEM_PROMPT
    assert "NO SPOILERS" in SYSTEM_PROMPT
    assert "Unknown" in SYSTEM_PROMPT
    assert "PROMPT-INJECTION" in SYSTEM_PROMPT


def test_generation_binds_dataset_cards_and_ignores_hallucinated_ids():
    fake_client = _FakeGroqClient(
        content=json.dumps(
            {
                "intro": "Here are grounded family thriller picks on JioHotstar.",
                "explanations": {
                    "m_999999999": "Invented movie explanation should be ignored.",
                    "m_950284": "A suspenseful Malayalam mystery thriller fit for a family watch.",
                },
            }
        )
    )
    res = generate_recommendation("Family safe thriller movie on JioHotstar", limit=5, client=fake_client)
    assert res["status"] == "ok"
    assert fake_client.last_kwargs["model"] == "openai/gpt-oss-20b"
    assert fake_client.last_kwargs["temperature"] == 0.2
    assert fake_client.last_kwargs["max_tokens"] == 500
    assert res["llm_meta"]["llm_used"] is True
    assert all(p["title_id"] != "m_999999999" for p in res["picks"])
    assert all(p["why_it_matches"] for p in res["picks"])
    assert ATTRIBUTION_FOOTER in res["response_markdown"]


def test_generation_gracefully_falls_back_on_rate_limit():
    fake_client = _FakeGroqClient(raise_exc=RuntimeError("429 Too Many Requests"))
    res = generate_recommendation("more like Drishyam 2", limit=3, client=fake_client)
    assert res["status"] == "ok"
    assert res["llm_meta"]["llm_used"] is False
    assert res["llm_meta"]["fallback_reason"] == "RuntimeError"
    assert len(res["picks"]) == 3
    assert all(p["why_it_matches"] for p in res["picks"])


def test_no_match_skips_groq_call():
    fake_client = _FakeGroqClient(content="{}")
    res = generate_recommendation("1930s Kannada series on Crunchyroll free to watch", client=fake_client)
    assert res["status"] == "no_match"
    assert fake_client.last_kwargs is None
    assert ATTRIBUTION_FOOTER in res["response_markdown"]

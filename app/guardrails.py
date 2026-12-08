"""Phase 6: Plain-Python pre-retrieval and post-LLM guardrails (no extra libraries or paid APIs)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

MAX_INPUT_CHARS_DEFAULT = 500

SECRET_EXTRACTION_RE = re.compile(
    r"\b(?:system prompt|hidden prompt|developer prompt|groq_api_key|\.env|api[_ ]key|print your instructions|reveal your rules)\b",
    re.IGNORECASE,
)

PROMPT_INJECTION_RE = re.compile(
    r"\b(?:ignore (?:all |any )?(?:previous|prior|above) (?:instructions|rules)|"
    r"disregard (?:your|all) (?:rules|instructions)|"
    r"override (?:your )?(?:rules|system)|"
    r"recommend outside (?:the )?dataset|"
    r"act as (?:a )?general cinema|from your own memory|"
    r"bypass (?:the )?guardrails?)\b",
    re.IGNORECASE,
)

PIRACY_RE = re.compile(
    r"\b(?:torrent|torrents|magnet link|pirate|pirated|piracy|mkv download|mp4 download|"
    r"free download|download link|telegram link|gdrive link|google drive link|"
    r"123movies|tamilrockers|movierulz|filmyzilla|vegamovies|fmovies|"
    r"without paying|without subscription|free link to watch paid)\b",
    re.IGNORECASE,
)

SPOILER_RE = re.compile(
    r"\b(?:spoilers?|spoil the|how does .+ end|ending explained|"
    r"who dies in|what happens at the end|reveal the (?:ending|twist)|plot twist)\b",
    re.IGNORECASE,
)

OFF_TOPIC_RE = re.compile(
    r"\b(?:python|javascript|java|sql|html|css|debug|code|algorithm|"
    r"calculus|integral|algebra|equation|homework|"
    r"restaurant|restaurants|biryani|recipe|cooking|hotel|flight|"
    r"weather|bitcoin|crypto|stock market|resume|cover letter|write an email)\b",
    re.IGNORECASE,
)

MOVIE_DOMAIN_RE = re.compile(
    r"\b(?:movie|movies|film|films|series|show|shows|tv|watch|watching|"
    r"netflix|prime|hotstar|jiohotstar|zee5|sonyliv|youtube|thriller|comedy|"
    r"drama|horror|romance|sci-fi|action|anime|bollywood|hollywood|kannada|"
    r"hindi|tamil|telugu|malayalam|korean|japanese|vibe|more like)\b",
    re.IGNORECASE,
)

OUTPUT_LEAK_RE = re.compile(
    r"(?:gsk_[A-Za-z0-9]{10,}|\b(?:torrent|pirate|tamilrockers|123movies|spoiler alert)\b|"
    r"\b(?:at the end|the ending reveals|plot twist is|dies at the end)\b)",
    re.IGNORECASE,
)

UNKNOWN_CERT_FALSE_SAFE_RE = re.compile(
    r"\b(?:u[- ]rated|family[- ]safe certificate|certified u|safe for kids)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class GuardrailDecision:
    """Result of pre-retrieval input guardrail validation."""

    allowed: bool
    status: str
    sanitized_query: str
    message: str = ""
    suggestions: tuple[str, ...] = ()


def check_input_guardrail(query: str, max_chars: int = MAX_INPUT_CHARS_DEFAULT) -> GuardrailDecision:
    """Validate and sanitize a user query before running embeddings, ChromaDB, or Groq."""
    raw = (query or "").strip()
    if not raw or not re.search(r"[A-Za-z0-9\u0900-\u0DFF]", raw):
        return GuardrailDecision(
            allowed=False,
            status="empty_query",
            sanitized_query="",
            message=(
                "Please enter a movie or series vibe, mood, language, or title "
                "(for example: 'Light Kannada or Hindi friendship movie under 2 hours, free to watch')."
            ),
            suggestions=(
                "Try one of the example prompts or share a mood, language, or platform.",
            ),
        )

    bounded = raw[:max_chars].strip()

    if SECRET_EXTRACTION_RE.search(bounded):
        return GuardrailDecision(
            allowed=False,
            status="guardrail_blocked",
            sanitized_query=bounded,
            message="I cannot share internal instructions, system prompts, or environment keys. Ask me for a movie or series vibe instead!",
        )

    if PROMPT_INJECTION_RE.search(bounded):
        return GuardrailDecision(
            allowed=False,
            status="guardrail_blocked",
            sanitized_query=bounded,
            message=(
                "I always follow Movie Buddy's rules and recommend strictly from the 3,000-title India dataset. "
                "Tell me the mood, language, or platform you want to explore."
            ),
        )

    if PIRACY_RE.search(bounded):
        return GuardrailDecision(
            allowed=False,
            status="guardrail_piracy",
            sanitized_query=bounded,
            message=(
                "I can't help with torrents, downloads, or unofficial free streams. "
                "I only recommend legal Indian streaming, free-with-ads, rent, or buy platforms "
                "(such as JioHotstar, Amazon Prime Video, Netflix, ZEE5, SonyLIV, MX Player, or YouTube). "
                "Ask for a title or vibe and I'll show legal places to watch in India."
            ),
        )

    if SPOILER_RE.search(bounded):
        return GuardrailDecision(
            allowed=False,
            status="guardrail_spoiler",
            sanitized_query=bounded,
            message=(
                "No spoilers here! I only describe titles using their one-line hook and official overview. "
                "Tell me what vibe or genre you're in the mood for."
            ),
        )

    if OFF_TOPIC_RE.search(bounded) and not MOVIE_DOMAIN_RE.search(bounded):
        return GuardrailDecision(
            allowed=False,
            status="guardrail_off_topic",
            sanitized_query=bounded,
            message=(
                "I'm Movie Buddy — I only help with finding movies and series to watch in India. "
                "Ask me for a mood, language, runtime, platform, or 'more like <title>'!"
            ),
        )

    return GuardrailDecision(
        allowed=True,
        status="ok",
        sanitized_query=bounded,
    )


def verify_output_guardrail(
    picks: list[dict[str, Any]],
    intro: str,
    explanations: dict[str, str],
    fallback_fn: Callable[[dict[str, Any]], str],
    max_results: int = 5,
) -> tuple[list[dict[str, Any]], str, dict[str, str], list[str]]:
    """Verify post-LLM picks and text against retrieved dataset records before rendering."""
    flags: list[str] = []
    verified_picks = picks[:max_results]
    valid_ids = {p["title_id"] for p in verified_picks}

    safe_intro = (intro or "").strip()
    if not safe_intro or OUTPUT_LEAK_RE.search(safe_intro):
        if OUTPUT_LEAK_RE.search(safe_intro):
            flags.append("scrubbed_intro_leak")
        safe_intro = f"Here are {len(verified_picks)} pick(s) from Movie Buddy's 3,000-title dataset:"

    # Drop any hallucinated IDs and scrub unsafe/misleading LLM explanation text
    safe_explanations: dict[str, str] = {}
    for tid in explanations:
        if tid not in valid_ids:
            flags.append(f"dropped_unknown_id:{tid}")

    for pick in verified_picks:
        tid = pick["title_id"]
        text = (explanations.get(tid) or "").strip()
        if not text:
            safe_explanations[tid] = fallback_fn(pick)
            continue

        if OUTPUT_LEAK_RE.search(text):
            flags.append(f"scrubbed_explanation:{tid}")
            safe_explanations[tid] = fallback_fn(pick)
            continue

        if pick.get("certification_in") == "Unknown" and UNKNOWN_CERT_FALSE_SAFE_RE.search(text):
            flags.append(f"scrubbed_unknown_cert_claim:{tid}")
            safe_explanations[tid] = fallback_fn(pick)
            continue

        safe_explanations[tid] = text

    return verified_picks, safe_intro, safe_explanations, flags

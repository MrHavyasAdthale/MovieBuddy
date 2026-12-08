"""Phase 4: Deterministic 3-stage hybrid retrieval over Data/chroma and Data/processed (no LLM)."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import chromadb
from fastembed import TextEmbedding

from ingestion.embed_and_store import (
    COLLECTION_NAME,
    DEFAULT_CHROMA_DIR,
    EMBEDDING_MODEL_NAME,
    resolve_chroma_path,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_PROCESSED_DIR = ROOT_DIR / "Data" / "processed"

FREE_ACCESS_TYPES = {"Free", "Free with ads"}

LANGUAGE_ALIASES: dict[str, str] = {
    "english": "English",
    "hollywood": "English",
    "hindi": "Hindi",
    "bollywood": "Hindi",
    "tamil": "Tamil",
    "kollywood": "Tamil",
    "telugu": "Telugu",
    "tollywood": "Telugu",
    "malayalam": "Malayalam",
    "mollywood": "Malayalam",
    "kannada": "Kannada",
    "sandalwood": "Kannada",
    "korean": "Korean",
    "kdrama": "Korean",
    "k-drama": "Korean",
    "japanese": "Japanese",
    "anime": "Japanese",
    "spanish": "Spanish",
    "french": "French",
}

UNSUPPORTED_LANGUAGES: dict[str, str] = {
    "marathi": "Marathi",
    "bengali": "Bengali",
    "punjabi": "Punjabi",
    "gujarati": "Gujarati",
    "bhojpuri": "Bhojpuri",
    "odia": "Odia",
    "assamese": "Assamese",
    "german": "German",
    "italian": "Italian",
    "chinese": "Chinese",
    "mandarin": "Mandarin",
    "russian": "Russian",
    "portuguese": "Portuguese",
    "turkish": "Turkish",
    "arabic": "Arabic",
}

PLATFORM_ALIASES: list[tuple[str, str]] = [
    ("prime video add on", "Prime Video add on"),
    ("apple tv add on", "Apple TV add on"),
    ("amazon prime video", "Amazon Prime Video"),
    ("amazon prime", "Amazon Prime Video"),
    ("prime video", "Amazon Prime Video"),
    ("jiohotstar", "JioHotstar"),
    ("disney+ hotstar", "JioHotstar"),
    ("disney hotstar", "JioHotstar"),
    ("hotstar", "JioHotstar"),
    ("netflix", "Netflix"),
    ("sonyliv", "SonyLIV"),
    ("sony liv", "SonyLIV"),
    ("zee5", "ZEE5"),
    ("youtube", "YouTube"),
    ("mx player", "MX Player"),
    ("sun nxt", "Sun NXT"),
    ("vi movies", "Vi Movies and TV"),
    ("lionsgate", "Lionsgate Play"),
    ("manoramamax", "ManoramaMAX"),
    ("crunchyroll", "Crunchyroll"),
    ("apple tv", "Apple TV"),
    ("shemaroome", "ShemarooMe"),
    ("hungama", "Hungama Play"),
    ("google play", "Google Play Movies"),
    ("mubi", "MUBI"),
    ("aha", "aha"),
]

GENRE_KEYWORDS: list[tuple[str, str]] = [
    ("science fiction", "Science Fiction"),
    ("sci-fi", "Science Fiction"),
    ("sci fi", "Science Fiction"),
    ("comedy", "Comedy"),
    ("comedies", "Comedy"),
    ("thriller", "Thriller"),
    ("thrillers", "Thriller"),
    ("horror", "Horror"),
    ("animation", "Animation"),
    ("animated", "Animation"),
    ("documentary", "Documentary"),
    ("documentaries", "Documentary"),
    ("mystery", "Mystery"),
    ("crime", "Crime"),
    ("action", "Action"),
    ("drama", "Drama"),
    ("romance", "Romance"),
    ("fantasy", "Fantasy"),
    ("adventure", "Adventure"),
]

CONTENT_AVOID_KEYWORDS: list[tuple[str, str]] = [
    ("gore", "Gore"),
    ("violence", "Violence"),
    ("violent", "Violence"),
    ("sexual", "Sexual content"),
    ("nudity", "Sexual content"),
    ("drugs", "Drugs"),
    ("drug", "Drugs"),
    ("suicide", "Suicide or self harm"),
    ("self harm", "Suicide or self harm"),
    ("self-harm", "Suicide or self harm"),
    ("strong language", "Strong language"),
    ("profanity", "Strong language"),
    ("swearing", "Strong language"),
    ("adults only", "Adults only (A)"),
]


@dataclass
class ParsedQuery:
    """Structured representation of filters and vibe intent extracted from a user query."""

    raw_query: str
    vibe_text: str
    languages: list[str] = field(default_factory=list)
    unsupported_languages: list[str] = field(default_factory=list)
    media_type: str | None = None
    era: str | None = None
    min_year: int | None = None
    max_year: int | None = None
    exact_year: int | None = None
    max_runtime_min: int | None = None
    min_runtime_min: int | None = None
    max_seasons: int | None = None
    free_only: bool = False
    platform_groups: list[str] = field(default_factory=list)
    intensity: str | None = None
    watch_with: list[str] = field(default_factory=list)
    safe_cert_only: bool = False
    u_rated_only: bool = False
    required_genres: list[str] = field(default_factory=list)
    excluded_genres: list[str] = field(default_factory=list)
    avoid_content_notes: list[str] = field(default_factory=list)
    more_like_title: str | None = None

    def active_filter_labels(self) -> list[str]:
        """Return human-readable labels for active hard constraints."""
        labels: list[str] = []
        if self.languages:
            labels.append(f"language ({', '.join(self.languages)})")
        if self.media_type:
            labels.append(f"type ({self.media_type})")
        if self.era:
            labels.append(f"era ({self.era})")
        if self.exact_year:
            labels.append(f"year ({self.exact_year})")
        elif self.min_year or self.max_year:
            labels.append("release year range")
        if self.max_runtime_min:
            labels.append(f"runtime under {self.max_runtime_min} min")
        if self.min_runtime_min:
            labels.append(f"runtime over {self.min_runtime_min} min")
        if self.max_seasons:
            labels.append(f"seasons <= {self.max_seasons}")
        if self.free_only:
            labels.append("free to watch")
        if self.platform_groups:
            labels.append(f"platform ({', '.join(self.platform_groups)})")
        if self.intensity:
            labels.append(f"intensity ({self.intensity})")
        if self.watch_with:
            labels.append(f"watch with ({', '.join(self.watch_with)})")
        if self.u_rated_only:
            labels.append("U certificate")
        elif self.safe_cert_only:
            labels.append("family-safe certificate (excluding Unknown and A)")
        if self.required_genres:
            labels.append(f"genres ({', '.join(self.required_genres)})")
        if self.excluded_genres:
            labels.append(f"excluding genres ({', '.join(self.excluded_genres)})")
        if self.avoid_content_notes:
            labels.append(f"avoiding ({', '.join(self.avoid_content_notes)})")
        return labels


def _normalize_title_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _extract_more_like_title(query: str) -> str | None:
    pattern = (
        r"(?:more|movies|films|series|shows|titles|anything|something)?\s*"
        r"(?:like|similar to)\s+[\"']?([^\"'\n,?!]+?)[\"']?"
        r"(?:\s+(?:but|in|on|under|with|from|for|that|without|excluding)\b.*|$)"
    )
    match = re.search(pattern, query, flags=re.IGNORECASE)
    if not match:
        return None
    candidate = match.group(1).strip(" .:-")
    return candidate if candidate else None


def _parse_era_and_years(q_lower: str, parsed: ParsedQuery) -> None:
    era_match = re.search(r"\b(19\d0s|20\d0s)\b", q_lower)
    if era_match:
        parsed.era = era_match.group(1)
    else:
        short_era = re.search(r"\b([3-9]0s)\b", q_lower)
        if short_era:
            decade = int(short_era.group(1)[:2])
            parsed.era = f"19{decade}s"

    after_match = re.search(r"\b(?:after|since|from)\s+(19\d{2}|20\d{2})\b(?!s)", q_lower)
    before_match = re.search(r"\b(?:before|until|pre)\s+(19\d{2}|20\d{2})\b(?!s)", q_lower)
    in_year_match = re.search(r"\b(?:in|year)\s+(19\d{2}|20\d{2})\b(?!s)", q_lower)
    if after_match:
        parsed.min_year = int(after_match.group(1))
    if before_match:
        parsed.max_year = int(before_match.group(1))
    if in_year_match and not parsed.era:
        parsed.exact_year = int(in_year_match.group(1))


def _parse_runtime_and_seasons(q_lower: str, parsed: ParsedQuery) -> None:
    hr_under = re.search(r"\b(?:under|below|less than|within|max)\s+(\d+(?:\.\d+)?)\s*(?:hours?|hrs?)\b", q_lower)
    min_under = re.search(r"\b(?:under|below|less than|within|max)\s+(\d+)\s*(?:minutes?|mins?)\b", q_lower)
    hr_over = re.search(r"\b(?:over|above|more than|at least)\s+(\d+(?:\.\d+)?)\s*(?:hours?|hrs?)\b", q_lower)

    if hr_under:
        parsed.max_runtime_min = int(round(float(hr_under.group(1)) * 60))
    elif min_under:
        parsed.max_runtime_min = int(min_under.group(1))
    elif re.search(r"\bshort (?:movie|film|watch)\b", q_lower):
        parsed.max_runtime_min = 95

    if hr_over:
        parsed.min_runtime_min = int(round(float(hr_over.group(1)) * 60))

    seasons_match = re.search(r"\b(?:under|max|up to|only)?\s*(\d+)\s*seasons?\b", q_lower)
    if seasons_match:
        parsed.max_seasons = int(seasons_match.group(1))


def parse_query(query: str) -> ParsedQuery:
    """Extract structured constraints and semantic vibe text from a natural-language query."""
    cleaned = query.strip()
    q_lower = cleaned.lower()
    parsed = ParsedQuery(raw_query=cleaned, vibe_text=cleaned)

    parsed.more_like_title = _extract_more_like_title(cleaned)

    lang_matches: list[tuple[int, str]] = []
    for token, lang in LANGUAGE_ALIASES.items():
        m = re.search(rf"\b{re.escape(token)}\b", q_lower)
        if m:
            lang_matches.append((m.start(), lang))
    for _, lang in sorted(lang_matches, key=lambda x: x[0]):
        if lang not in parsed.languages:
            parsed.languages.append(lang)

    for token, lang in UNSUPPORTED_LANGUAGES.items():
        if re.search(rf"\b{re.escape(token)}\b", q_lower) and lang not in parsed.unsupported_languages:
            parsed.unsupported_languages.append(lang)

    if re.search(r"\b(?:movies?|films?)\b", q_lower) and not re.search(r"\b(?:series|shows?|tv)\b", q_lower):
        parsed.media_type = "Movie"
    elif re.search(r"\b(?:series|tv shows?|web series|shows?|mini-series|miniseries)\b", q_lower):
        parsed.media_type = "Series"

    _parse_era_and_years(q_lower, parsed)
    _parse_runtime_and_seasons(q_lower, parsed)

    if re.search(r"\b(?:free to watch|watch free|for free|free|without paying)\b", q_lower):
        parsed.free_only = True

    remaining_platform_text = q_lower
    for alias, group_name in PLATFORM_ALIASES:
        if re.search(rf"\b{re.escape(alias)}\b", remaining_platform_text):
            if group_name not in parsed.platform_groups:
                parsed.platform_groups.append(group_name)
            remaining_platform_text = re.sub(rf"\b{re.escape(alias)}\b", " ", remaining_platform_text)

    if re.search(r"\b(?:light|lighthearted|light-hearted|easy watch|breezy|feel-good|feel good)\b", q_lower):
        parsed.intensity = "Light"
    elif re.search(r"\b(?:heavy|intense|gritty|bleak)\b", q_lower):
        parsed.intensity = "Heavy"

    if re.search(r"\b(?:family|parents|kids|children)\b", q_lower):
        parsed.watch_with.append("Family")
        parsed.safe_cert_only = True
    if re.search(r"\b(?:u rated|u-rated|u certificate|kids|children|family-safe|family safe)\b", q_lower):
        parsed.safe_cert_only = True
    if re.search(r"\b(?:u rated|u-rated|u certificate)\b", q_lower):
        parsed.u_rated_only = True
    if re.search(r"\b(?:friends|buddies|roommates|gang)\b", q_lower):
        parsed.watch_with.append("Friends")
    if re.search(r"\b(?:date|couple|partner)\b", q_lower):
        parsed.watch_with.append("Date")
    if re.search(r"\b(?:alone|solo|by myself)\b", q_lower):
        parsed.watch_with.append("Alone")

    # Content exclusions ("no X", "avoid X", "without X")
    neg_clauses = re.findall(r"\b(?:no|avoid|without|not|excluding)\s+([a-z0-9 ,/-]+)", q_lower)
    neg_blob = " ".join(neg_clauses)
    for kw, note in CONTENT_AVOID_KEYWORDS:
        if re.search(rf"\b{re.escape(kw)}\b", neg_blob) and note not in parsed.avoid_content_notes:
            parsed.avoid_content_notes.append(note)

    for kw, genre in GENRE_KEYWORDS:
        if re.search(rf"\b{re.escape(kw)}\b", neg_blob):
            if genre not in parsed.excluded_genres:
                parsed.excluded_genres.append(genre)
        elif re.search(rf"\b{re.escape(kw)}\b", q_lower):
            if genre not in parsed.required_genres:
                parsed.required_genres.append(genre)

    if re.search(r"\b(?:no a-rated|no adults only|avoid a-rated)\b", q_lower):
        parsed.safe_cert_only = True

    return parsed


@lru_cache(maxsize=1)
def _load_embedder() -> TextEmbedding:
    return TextEmbedding(model_name=EMBEDDING_MODEL_NAME)


@lru_cache(maxsize=1)
def _load_catalog(processed_dir: str = str(DEFAULT_PROCESSED_DIR)) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]], dict[str, list[str]]]:
    p = Path(processed_dir)
    titles_list = json.loads((p / "titles_cleaned.json").read_text(encoding="utf-8"))
    wtw_by_title = json.loads((p / "where_to_watch_by_title.json").read_text(encoding="utf-8"))
    titles_by_id = {row["title_id"]: row for row in titles_list}

    title_name_index: dict[str, list[str]] = {}
    for row in titles_list:
        for field_name in ("title", "original_title"):
            val = row.get(field_name)
            if val:
                key = _normalize_title_key(val)
                if key:
                    title_name_index.setdefault(key, [])
                    if row["title_id"] not in title_name_index[key]:
                        title_name_index[key].append(row["title_id"])

    return titles_by_id, wtw_by_title, title_name_index


@lru_cache(maxsize=1)
def _load_collection(chroma_dir: str = str(DEFAULT_CHROMA_DIR), collection_name: str = COLLECTION_NAME):
    client = chromadb.PersistentClient(path=resolve_chroma_path(Path(chroma_dir)))
    return client.get_collection(collection_name)


def build_chroma_where(parsed: ParsedQuery) -> dict[str, Any] | None:
    """Build a ChromaDB scalar metadata `where` pre-filter from parsed constraints."""
    clauses: list[dict[str, Any]] = []

    if parsed.languages:
        if len(parsed.languages) == 1:
            clauses.append({"language": {"$eq": parsed.languages[0]}})
        else:
            clauses.append({"language": {"$in": parsed.languages}})

    if parsed.media_type:
        clauses.append({"type": {"$eq": parsed.media_type}})
    if parsed.era:
        clauses.append({"era": {"$eq": parsed.era}})
    if parsed.exact_year:
        clauses.append({"release_year": {"$eq": parsed.exact_year}})
    else:
        if parsed.min_year:
            clauses.append({"release_year": {"$gte": parsed.min_year}})
        if parsed.max_year:
            clauses.append({"release_year": {"$lte": parsed.max_year}})

    if parsed.max_runtime_min is not None:
        clauses.append({"runtime_min": {"$lt": parsed.max_runtime_min}})
    if parsed.min_runtime_min is not None:
        clauses.append({"runtime_min": {"$gt": parsed.min_runtime_min}})
    if parsed.max_seasons is not None:
        clauses.append({"seasons": {"$lte": parsed.max_seasons}})
    if parsed.free_only:
        clauses.append({"free_to_watch": {"$eq": True}})
    if parsed.intensity:
        clauses.append({"intensity": {"$eq": parsed.intensity}})

    if parsed.u_rated_only:
        clauses.append({"certification_in": {"$eq": "U"}})
    elif parsed.safe_cert_only:
        clauses.append({"certification_in": {"$nin": ["A", "Unknown"]}})

    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


def _passes_post_filters(
    title_row: dict[str, Any],
    wtw_options: list[dict[str, Any]],
    parsed: ParsedQuery,
) -> bool:
    """Enforce multi-value tag filters and cross-field Where-to-watch constraints."""
    genres = set(title_row.get("genres_list") or [])
    if parsed.required_genres and not any(g in genres for g in parsed.required_genres):
        return False
    if parsed.excluded_genres and any(g in genres for g in parsed.excluded_genres):
        return False

    watch_with = set(title_row.get("watch_with_list") or [])
    if parsed.watch_with and not any(w in watch_with or "Anyone" in watch_with for w in parsed.watch_with):
        return False

    content_notes = set(title_row.get("content_notes_list") or [])
    if parsed.avoid_content_notes and any(note in content_notes for note in parsed.avoid_content_notes):
        return False

    if parsed.platform_groups:
        target_platforms = set(parsed.platform_groups)
        if parsed.free_only:
            if not any(
                opt.get("platform_group") in target_platforms and opt.get("access_type") in FREE_ACCESS_TYPES
                for opt in wtw_options
            ):
                return False
        elif not any(opt.get("platform_group") in target_platforms for opt in wtw_options):
            return False

    return True


def _compute_hybrid_score(similarity: float, title_row: dict[str, Any]) -> float:
    """Blend semantic similarity (0.85) with audience rating/votes tie-breaker (0.15)."""
    rating = title_row.get("rating")
    votes = title_row.get("vote_count") or 0
    if rating is None:
        quality = 0.45
    else:
        vote_weight = min(1.0, math.log10(max(votes, 1) + 1) / 4.0)
        quality = (float(rating) / 10.0) * (0.7 + 0.3 * vote_weight)
    return round(0.85 * similarity + 0.15 * quality, 4)


def _format_pick(
    title_row: dict[str, Any],
    wtw_options: list[dict[str, Any]],
    similarity: float,
    hybrid_score: float,
) -> dict[str, Any]:
    return {
        "title_id": title_row["title_id"],
        "title": title_row["title"],
        "original_title": title_row.get("original_title"),
        "type": title_row["type"],
        "release_year": title_row.get("release_year"),
        "language": title_row["language"],
        "industry": title_row.get("industry"),
        "runtime_min": title_row.get("runtime_min"),
        "seasons": title_row.get("seasons"),
        "rating": title_row.get("rating"),
        "certification_in": title_row["certification_in"],
        "intensity": title_row["intensity"],
        "genres": title_row.get("genres"),
        "mood": title_row.get("mood"),
        "themes": title_row.get("themes"),
        "watch_with": title_row.get("watch_with"),
        "hook": title_row["hook"],
        "overview": title_row["overview"],
        "tmdb_url": title_row["tmdb_url"],
        "poster_url": title_row.get("poster_url"),
        "free_to_watch": title_row["free_to_watch"],
        "where_to_watch": wtw_options,
        "similarity": round(similarity, 4),
        "hybrid_score": hybrid_score,
    }


def _resolve_seed_title(
    seed_query: str,
    titles_by_id: dict[str, dict[str, Any]],
    title_name_index: dict[str, list[str]],
) -> dict[str, Any] | None:
    norm = _normalize_title_key(seed_query)
    if not norm:
        return None
    candidate_ids = title_name_index.get(norm)
    if candidate_ids:
        candidates = [titles_by_id[tid] for tid in candidate_ids]
        return max(candidates, key=lambda r: r.get("popularity") or 0.0)

    # Substring fallback when user adds/omits a subtitle
    partial = [
        row
        for key, tids in title_name_index.items()
        if norm in key
        for row in (titles_by_id[tid] for tid in tids)
    ]
    if partial:
        return max(partial, key=lambda r: r.get("popularity") or 0.0)
    return None


def _execute_vector_search(
    collection: Any,
    query_vec: list[float],
    parsed: ParsedQuery,
    titles_by_id: dict[str, dict[str, Any]],
    wtw_by_title: dict[str, list[dict[str, Any]]],
    exclude_title_id: str | None = None,
    exclude_title_norm: str | None = None,
) -> list[dict[str, Any]]:
    where = build_chroma_where(parsed)
    has_post_filters = bool(
        parsed.required_genres
        or parsed.excluded_genres
        or parsed.watch_with
        or parsed.avoid_content_notes
        or parsed.platform_groups
    )
    n_candidates = 3000 if has_post_filters else 50
    results = collection.query(
        query_embeddings=[query_vec],
        n_results=n_candidates,
        where=where,
        include=["distances"],
    )

    ids = results["ids"][0] if results["ids"] else []
    distances = results["distances"][0] if results["distances"] else []

    scored: list[dict[str, Any]] = []
    for tid, dist in zip(ids, distances):
        if exclude_title_id and tid == exclude_title_id:
            continue
        row = titles_by_id.get(tid)
        if not row:
            continue
        if exclude_title_norm and _normalize_title_key(row["title"]) == exclude_title_norm:
            continue
        wtw_opts = wtw_by_title.get(tid, [])
        if not _passes_post_filters(row, wtw_opts, parsed):
            continue
        similarity = max(0.0, 1.0 - float(dist))
        hybrid_score = _compute_hybrid_score(similarity, row)
        scored.append(_format_pick(row, wtw_opts, similarity, hybrid_score))

    scored.sort(key=lambda item: (item["hybrid_score"], item["similarity"]), reverse=True)
    return scored


def _suggest_relaxations(
    collection: Any,
    query_vec: list[float],
    parsed: ParsedQuery,
    titles_by_id: dict[str, dict[str, Any]],
    wtw_by_title: dict[str, list[dict[str, Any]]],
    exclude_title_id: str | None = None,
) -> list[str]:
    """Probe single-filter relaxations to advise the user which constraint to loosen."""
    probes: list[tuple[str, dict[str, Any]]] = []
    if parsed.free_only:
        probes.append(("Remove the 'free to watch' requirement", {"free_only": False}))
    if parsed.platform_groups:
        probes.append((f"Remove the platform filter ({', '.join(parsed.platform_groups)})", {"platform_groups": []}))
    if parsed.max_runtime_min is not None:
        probes.append((f"Allow runtimes longer than {parsed.max_runtime_min} min", {"max_runtime_min": None}))
    if parsed.era:
        probes.append((f"Search across all eras instead of only {parsed.era}", {"era": None}))
    if parsed.exact_year or parsed.min_year or parsed.max_year:
        probes.append(("Broaden the release year constraint", {"exact_year": None, "min_year": None, "max_year": None}))
    if parsed.languages:
        probes.append((f"Include other languages beyond {', '.join(parsed.languages)}", {"languages": []}))
    if parsed.media_type:
        probes.append((f"Include both Movies and Series instead of only {parsed.media_type}", {"media_type": None}))
    if parsed.intensity:
        probes.append((f"Allow any intensity instead of only {parsed.intensity}", {"intensity": None}))
    if parsed.required_genres:
        probes.append((f"Broaden genre beyond {', '.join(parsed.required_genres)}", {"required_genres": []}))
    if parsed.safe_cert_only and not parsed.u_rated_only:
        probes.append(("Allow titles with Unknown certificate (check rating manually)", {"safe_cert_only": False}))

    suggestions: list[str] = []
    for label, overrides in probes:
        relaxed = ParsedQuery(**{**parsed.__dict__, **overrides})
        hits = _execute_vector_search(
            collection,
            query_vec,
            relaxed,
            titles_by_id,
            wtw_by_title,
            exclude_title_id=exclude_title_id,
        )
        if hits:
            suggestions.append(f"{label} ({len(hits)} match{'es' if len(hits) != 1 else ''} found)")
        if len(suggestions) >= 3:
            break
    return suggestions


def retrieve_recommendations(
    query: str,
    limit: int = 5,
    processed_dir: Path = DEFAULT_PROCESSED_DIR,
    chroma_dir: Path = DEFAULT_CHROMA_DIR,
) -> dict[str, Any]:
    """Run Phase 4 deterministic hybrid retrieval and return structured results (no LLM)."""
    parsed = parse_query(query)
    if not parsed.raw_query:
        return {
            "status": "empty_query",
            "query": query,
            "picks": [],
            "message": "Please share a mood, vibe, language, or title you are looking for.",
            "relaxation_suggestions": [],
        }

    if parsed.unsupported_languages and not parsed.languages:
        langs = ", ".join(parsed.unsupported_languages)
        return {
            "status": "no_match",
            "query": query,
            "active_filters": parsed.active_filter_labels(),
            "picks": [],
            "message": (
                f"Nothing in the 3,000-title dataset matches {langs}. "
                "The dataset includes English, Hindi, Tamil, Telugu, Malayalam, Kannada, Korean, Japanese, Spanish, and French."
            ),
            "relaxation_suggestions": [
                "Try choosing one of the 10 supported languages (e.g., Hindi, Kannada, Tamil, Telugu, Malayalam, English)."
            ],
        }

    titles_by_id, wtw_by_title, title_name_index = _load_catalog(str(processed_dir))
    collection = _load_collection(str(chroma_dir), COLLECTION_NAME)
    embedder = _load_embedder()

    seed_row: dict[str, Any] | None = None
    exclude_id: str | None = None
    exclude_norm: str | None = None
    if parsed.more_like_title:
        seed_row = _resolve_seed_title(parsed.more_like_title, titles_by_id, title_name_index)
        if seed_row is None:
            return {
                "status": "seed_not_found",
                "query": query,
                "seed_title": parsed.more_like_title,
                "picks": [],
                "message": (
                    f"'{parsed.more_like_title}' is not in the 3,000-title Movie Buddy dataset. "
                    "Describe its vibe, genre, or themes and I can search the dataset for similar picks."
                ),
                "relaxation_suggestions": [
                    "Describe the mood, themes, or plot vibe instead of naming an unindexed title."
                ],
            }
        exclude_id = seed_row["title_id"]
        if not parsed.languages:
            exclude_norm = _normalize_title_key(seed_row["title"])
        seed_res = collection.get(ids=[exclude_id], include=["embeddings"])
        query_vec = [float(x) for x in seed_res["embeddings"][0]]
    else:
        query_vec = next(embedder.embed([parsed.vibe_text])).tolist()

    matches = _execute_vector_search(
        collection,
        query_vec,
        parsed,
        titles_by_id,
        wtw_by_title,
        exclude_title_id=exclude_id,
        exclude_title_norm=exclude_norm,
    )

    if not matches:
        suggestions = _suggest_relaxations(
            collection,
            query_vec,
            parsed,
            titles_by_id,
            wtw_by_title,
            exclude_title_id=exclude_id,
        )
        return {
            "status": "no_match",
            "query": query,
            "seed_title": seed_row["title"] if seed_row else None,
            "active_filters": parsed.active_filter_labels(),
            "picks": [],
            "message": "Nothing in the 3,000-title dataset matches all of those filters together.",
            "relaxation_suggestions": suggestions
            or ["Try broadening one or more filters (language, platform, runtime, or free-to-watch)."],
        }

    return {
        "status": "ok",
        "query": query,
        "seed_title": seed_row["title"] if seed_row else None,
        "active_filters": parsed.active_filter_labels(),
        "total_matching_candidates": len(matches),
        "picks": matches[:limit],
        "message": f"Found {len(matches[:limit])} dataset match(es).",
        "relaxation_suggestions": [],
    }

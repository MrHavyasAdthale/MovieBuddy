"""Phase 7: Lightweight FastAPI server connecting UI/index.html to Movie Buddy (Render 512 MB ready)."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from app.generator import ATTRIBUTION_FOOTER, DEFAULT_MAX_RESULTS, GROQ_MODEL, generate_recommendation
from app.retriever import (
    DEFAULT_CHROMA_DIR,
    DEFAULT_PROCESSED_DIR,
    _load_catalog,
    _load_collection,
    _load_embedder,
)
from ingestion.embed_and_store import COLLECTION_NAME

ROOT_DIR = Path(__file__).resolve().parent.parent
UI_INDEX_PATH = ROOT_DIR / "UI" / "index.html"


class RecommendRequest(BaseModel):
    """Request payload for /api/recommend."""

    query: str = Field(..., description="Natural-language movie or series request.")
    limit: int = Field(default=DEFAULT_MAX_RESULTS, ge=1, le=5)


def warmup_runtime() -> dict[str, Any]:
    """Preload catalog lookup, ChromaDB collection, and FastEmbed ONNX singleton once."""
    titles_by_id, _, _ = _load_catalog(str(DEFAULT_PROCESSED_DIR))
    collection = _load_collection(str(DEFAULT_CHROMA_DIR), COLLECTION_NAME)
    _load_embedder()
    return {
        "titles_loaded": len(titles_by_id),
        "vectors_loaded": collection.count(),
        "model": GROQ_MODEL,
    }


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Bind 0.0.0.0:$PORT immediately on Render; FastEmbed loads lazily on first request.
    yield


app = FastAPI(
    title="Movie Buddy",
    description="Vibe-based movie and series finder for India (3,000-title dataset).",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/", include_in_schema=False)
def serve_index() -> FileResponse:
    """Serve the single-page Google Stitch UI."""
    return FileResponse(UI_INDEX_PATH, media_type="text/html; charset=utf-8")


@app.get("/api/health")
def health_check() -> JSONResponse:
    """Health and readiness probe for Render and local diagnostics."""
    titles_by_id, _, _ = _load_catalog(str(DEFAULT_PROCESSED_DIR))
    collection = _load_collection(str(DEFAULT_CHROMA_DIR), COLLECTION_NAME)
    return JSONResponse(
        {
            "status": "ok",
            "titles_loaded": len(titles_by_id),
            "vectors_loaded": collection.count(),
            "model": GROQ_MODEL,
            "footer": ATTRIBUTION_FOOTER,
        }
    )


@app.post("/api/recommend")
def recommend(payload: RecommendRequest) -> JSONResponse:
    """Run Phase 6 pre-guardrail -> Phase 4 retrieval -> Phase 5 Groq -> Phase 6 post-guardrail."""
    result = generate_recommendation(query=payload.query, limit=payload.limit)
    return JSONResponse(
        {
            "status": result["status"],
            "query": result.get("query", payload.query),
            "seed_title": result.get("seed_title"),
            "active_filters": result.get("active_filters", []),
            "total_matching_candidates": result.get("total_matching_candidates", 0),
            "intro": result.get("intro", ""),
            "message": result.get("message", ""),
            "relaxation_suggestions": result.get("relaxation_suggestions", []),
            "picks": result.get("picks", []),
            "guardrail_flags": result.get("guardrail_flags", []),
            "llm_meta": result.get("llm_meta", {}),
            "elapsed_ms": result.get("elapsed_ms", 0.0),
            "footer": result.get("footer", ATTRIBUTION_FOOTER),
        }
    )


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("app.server:app", host="0.0.0.0", port=port, workers=1)

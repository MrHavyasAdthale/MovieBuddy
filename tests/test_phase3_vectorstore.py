"""Phase 3 tests: validate persistent ChromaDB store in Data/chroma and sample family thriller search."""

import json
from pathlib import Path

import chromadb

from ingestion.embed_and_store import (
    COLLECTION_NAME,
    DEFAULT_CHROMA_DIR,
    DEFAULT_SUMMARY_PATH,
    resolve_chroma_path,
    search_family_thriller,
)

ROOT = Path(__file__).resolve().parent.parent


def test_chroma_persisted_in_data_folder_with_3000_vectors():
    assert DEFAULT_CHROMA_DIR.is_dir()
    assert DEFAULT_SUMMARY_PATH.is_file()

    summary = json.loads(DEFAULT_SUMMARY_PATH.read_text(encoding="utf-8"))
    assert summary["total_vectors"] == 3000
    assert summary["embedding_dim"] == 384
    assert summary["chroma_dir"] == "Data/chroma"

    client = chromadb.PersistentClient(path=resolve_chroma_path(DEFAULT_CHROMA_DIR))
    col = client.get_collection(COLLECTION_NAME)
    assert col.count() == 3000


def test_direct_id_vector_lookup_for_more_like():
    client = chromadb.PersistentClient(path=resolve_chroma_path(DEFAULT_CHROMA_DIR))
    col = client.get_collection(COLLECTION_NAME)
    res = col.get(ids=["m_1029827"], include=["embeddings", "metadatas", "documents"])
    assert res["ids"] == ["m_1029827"]
    assert len(res["embeddings"][0]) == 384
    assert res["metadatas"][0]["title"] == "Drishyam 2"


def test_family_thriller_search_returns_safe_verified_picks():
    picks = search_family_thriller(limit=5)
    assert 1 <= len(picks) <= 5
    for pick in picks:
        assert "Thriller" in pick["genres"]
        assert "Family" in pick["watch_with"]
        assert pick["certification_in"] not in {"A", "Unknown"}
        assert len(pick["where_to_watch"]) > 0
        assert all(opt["as_of"] == "2026-11-21" for opt in pick["where_to_watch"])

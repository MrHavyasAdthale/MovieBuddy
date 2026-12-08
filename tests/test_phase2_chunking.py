"""Phase 2 tests: validate 1-document-per-title chunks and ChromaDB primitive metadata compliance."""

import json
from pathlib import Path

import chromadb

ROOT = Path(__file__).resolve().parent.parent
PROCESSED = ROOT / "Data" / "processed"


def test_chunks_file_exists_and_count():
    chunks_path = PROCESSED / "chunks.json"
    summary_path = PROCESSED / "chunks_summary.json"
    assert chunks_path.is_file()
    assert summary_path.is_file()

    chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
    assert len(chunks) == 3000
    ids = [c["id"] for c in chunks]
    assert len(set(ids)) == 3000


def test_chunks_non_empty_documents_and_primitive_metadata():
    chunks = json.loads((PROCESSED / "chunks.json").read_text(encoding="utf-8"))
    allowed_types = (str, int, float, bool)

    for chunk in chunks:
        assert isinstance(chunk["id"], str) and chunk["id"]
        assert isinstance(chunk["document"], str) and chunk["document"].strip()
        meta = chunk["metadata"]
        assert isinstance(meta, dict)
        assert meta["title_id"] == chunk["id"]
        for key, val in meta.items():
            assert val is not None, f"Metadata key '{key}' is None for {chunk['id']}"
            assert type(val) in allowed_types, f"Invalid metadata type {type(val)} for {key} in {chunk['id']}"


def test_sample_chunks_accepted_by_chromadb(tmp_path):
    chunks = json.loads((PROCESSED / "chunks.json").read_text(encoding="utf-8"))
    sample_movie = next(c for c in chunks if c["metadata"]["type"] == "Movie")
    sample_series = next(c for c in chunks if c["metadata"]["type"] == "Series")

    client = chromadb.PersistentClient(path=str(tmp_path / "chroma_p2"))
    col = client.get_or_create_collection("chunks_smoke")
    col.add(
        ids=[sample_movie["id"], sample_series["id"]],
        documents=[sample_movie["document"], sample_series["document"]],
        metadatas=[sample_movie["metadata"], sample_series["metadata"]],
        embeddings=[[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]],
    )
    assert col.count() == 2

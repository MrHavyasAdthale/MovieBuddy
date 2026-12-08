"""Phase 3: Embed chunks with FastEmbed (BAAI/bge-small-en-v1.5 ONNX) and persist in Data/chroma."""

from __future__ import annotations

import ctypes
import json
import os
import time
from pathlib import Path
from typing import Any

import chromadb
from fastembed import TextEmbedding

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CHUNKS_PATH = ROOT_DIR / "Data" / "processed" / "chunks.json"
DEFAULT_WTW_LOOKUP_PATH = ROOT_DIR / "Data" / "processed" / "where_to_watch_by_title.json"
DEFAULT_CHROMA_DIR = ROOT_DIR / "Data" / "chroma"
DEFAULT_SUMMARY_PATH = ROOT_DIR / "Data" / "processed" / "embedding_summary.json"

EMBEDDING_MODEL_NAME = "BAAI/bge-small-en-v1.5"
COLLECTION_NAME = "movie_buddy_titles"


def resolve_chroma_path(chroma_dir: Path) -> str:
    """Return an ASCII-safe persistent path for ChromaDB (handles Windows non-ASCII folders)."""
    chroma_dir.mkdir(parents=True, exist_ok=True)
    resolved = str(chroma_dir.resolve())
    if os.name == "nt":
        buf = ctypes.create_unicode_buffer(1024)
        length = ctypes.windll.kernel32.GetShortPathNameW(resolved, buf, 1024)
        if length:
            return buf.value
    return resolved


def get_embedding_model(model_name: str = EMBEDDING_MODEL_NAME) -> TextEmbedding:
    """Load the local CPU ONNX FastEmbed model (no PyTorch, no API key)."""
    return TextEmbedding(model_name=model_name)


def build_vector_store(
    chunks_path: Path = DEFAULT_CHUNKS_PATH,
    chroma_dir: Path = DEFAULT_CHROMA_DIR,
    collection_name: str = COLLECTION_NAME,
    model_name: str = EMBEDDING_MODEL_NAME,
    batch_size: int = 128,
) -> dict[str, Any]:
    """Embed all chunks and persist them with metadata into ChromaDB under Data/chroma."""
    chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
    if not chunks:
        raise ValueError("chunks.json is empty")

    embedder = get_embedding_model(model_name)
    client = chromadb.PersistentClient(path=resolve_chroma_path(chroma_dir))

    existing = [col.name for col in client.list_collections()]
    if collection_name in existing:
        client.delete_collection(collection_name)

    collection = client.create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine", "embedding_model": model_name},
    )

    t0 = time.perf_counter()
    embedding_dim = 0
    for start in range(0, len(chunks), batch_size):
        batch = chunks[start : start + batch_size]
        ids = [item["id"] for item in batch]
        documents = [item["document"] for item in batch]
        metadatas = [item["metadata"] for item in batch]
        vectors = [vec.tolist() for vec in embedder.embed(documents)]
        if vectors and embedding_dim == 0:
            embedding_dim = len(vectors[0])

        collection.add(
            ids=ids,
            documents=documents,
            metadatas=metadatas,
            embeddings=vectors,
        )

    elapsed_sec = round(time.perf_counter() - t0, 2)
    count = collection.count()
    if count != len(chunks):
        raise RuntimeError(f"Expected {len(chunks)} vectors in ChromaDB, found {count}")

    summary = {
        "embedding_model": model_name,
        "embedding_dim": embedding_dim,
        "vector_db": "ChromaDB (PersistentClient, cosine)",
        "chroma_dir": str(chroma_dir.relative_to(ROOT_DIR)).replace("\\", "/"),
        "collection_name": collection_name,
        "total_vectors": count,
        "elapsed_seconds": elapsed_sec,
    }
    DEFAULT_SUMMARY_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def search_family_thriller(
    query_text: str = "suspenseful family thriller mystery safe to watch with family",
    limit: int = 5,
    chroma_dir: Path = DEFAULT_CHROMA_DIR,
    wtw_lookup_path: Path = DEFAULT_WTW_LOOKUP_PATH,
) -> list[dict[str, Any]]:
    """Run a sample semantic + metadata search for family-friendly thrillers."""
    embedder = get_embedding_model()
    query_vec = next(embedder.embed([query_text])).tolist()

    client = chromadb.PersistentClient(path=resolve_chroma_path(chroma_dir))
    collection = client.get_collection(COLLECTION_NAME)
    wtw_by_title = json.loads(wtw_lookup_path.read_text(encoding="utf-8"))

    # Exclude Adults-only (A) and Unknown certificates when searching family-safe titles
    results = collection.query(
        query_embeddings=[query_vec],
        n_results=60,
        where={
            "certification_in": {"$nin": ["A", "Unknown"]},
        },
        include=["metadatas", "distances", "documents"],
    )

    picks: list[dict[str, Any]] = []
    for tid, meta, dist in zip(
        results["ids"][0],
        results["metadatas"][0],
        results["distances"][0],
    ):
        genres_tags = meta.get("genres_tags", "")
        watch_with_tags = meta.get("watch_with_tags", "")
        if "|Thriller|" in genres_tags and "|Family|" in watch_with_tags:
            picks.append(
                {
                    "title_id": tid,
                    "title": meta["title"],
                    "type": meta["type"],
                    "release_year": meta.get("release_year"),
                    "language": meta["language"],
                    "certification_in": meta["certification_in"],
                    "intensity": meta["intensity"],
                    "rating": meta.get("rating"),
                    "genres": genres_tags.strip("|").replace("|", ", "),
                    "watch_with": watch_with_tags.strip("|").replace("|", ", "),
                    "similarity": round(1.0 - float(dist), 4),
                    "where_to_watch": wtw_by_title.get(tid, []),
                }
            )
            if len(picks) >= limit:
                break
    return picks


if __name__ == "__main__":
    summary = build_vector_store()
    print("=== EMBED & STORE SUMMARY ===")
    print(json.dumps(summary, indent=2))
    print("\n=== SAMPLE FAMILY THRILLER SEARCH ===")
    sample_picks = search_family_thriller()
    print(json.dumps(sample_picks, indent=2, ensure_ascii=False))

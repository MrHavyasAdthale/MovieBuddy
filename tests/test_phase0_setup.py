"""Phase 0 setup verification tests for Movie Buddy."""

from pathlib import Path
import importlib
import sys

ROOT = Path(__file__).resolve().parent.parent


def test_python_version():
    assert sys.version_info[:2] == (3, 11), f"Expected Python 3.11, got {sys.version}"


def test_required_folders_exist():
    for folder in ["Data", "Docs", "ingestion", "app", "storage/chroma", "storage/processed", "tests"]:
        assert (ROOT / folder).is_dir(), f"Missing directory: {folder}"


def test_gitignore_hides_env():
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    lines = [line.strip() for line in gitignore.splitlines() if line.strip() and not line.strip().startswith("#")]
    assert ".env" in lines, ".gitignore must explicitly hide .env"
    assert ".venv/" in lines, ".gitignore must explicitly hide .venv/"


def test_no_heavy_ml_packages_installed():
    for forbidden in ("torch", "sentence_transformers"):
        assert importlib.util.find_spec(forbidden) is None, f"Forbidden heavy package installed: {forbidden}"


def test_core_free_tier_imports():
    for pkg in ("fastembed", "chromadb", "groq", "dotenv", "openpyxl", "fastapi", "uvicorn"):
        mod = importlib.import_module(pkg)
        assert mod is not None


def test_dotenv_loads_without_error():
    from dotenv import dotenv_values

    env_path = ROOT / ".env"
    assert env_path.is_file(), ".env file should exist locally"
    values = dotenv_values(env_path)
    assert "GROQ_API_KEY" in values


def test_chromadb_in_memory_or_ephemeral_smoke(tmp_path):
    import chromadb

    client = chromadb.PersistentClient(path=str(tmp_path / "chroma_smoke"))
    col = client.get_or_create_collection("smoke")
    col.add(ids=["m_1"], documents=["Light Kannada friendship college film"], embeddings=[[0.1, 0.2, 0.3]])
    assert col.count() == 1

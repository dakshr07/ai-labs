"""Phase 0 setup smoke tests for Movie Buddy."""

from importlib import import_module
from importlib.util import find_spec
from pathlib import Path

from src.config import BASE_DIR, DATA_FILE, EMBEDDING_MODEL


def test_directory_structure_exists() -> None:
    expected_dirs = [
        BASE_DIR / "data",
        BASE_DIR / "docs",
        BASE_DIR / "artifacts",
        BASE_DIR / "src" / "ingest",
        BASE_DIR / "src" / "retrieval",
        BASE_DIR / "src" / "generation",
        BASE_DIR / "src" / "guardrails",
        BASE_DIR / "src" / "app",
        BASE_DIR / "tests",
    ]
    for directory in expected_dirs:
        assert directory.is_dir(), f"Missing directory: {directory}"
    assert DATA_FILE.is_file(), f"Missing dataset file: {DATA_FILE}"


def test_gitignore_hides_env() -> None:
    gitignore = (BASE_DIR / ".gitignore").read_text(encoding="utf-8")
    lines = {line.strip() for line in gitignore.splitlines()}
    assert ".env" in lines
    assert ".venv/" in lines


def test_required_free_packages_importable() -> None:
    required_modules = [
        "openpyxl",
        "fastembed",
        "chromadb",
        "groq",
        "fastapi",
        "uvicorn",
        "dotenv",
        "pydantic",
        "pytest",
    ]
    for mod in required_modules:
        import_module(mod)


def test_heavy_ml_packages_not_installed() -> None:
    assert find_spec("torch") is None, "PyTorch must not be installed"
    assert find_spec("sentence_transformers") is None, "sentence-transformers must not be installed"


def test_config_defaults() -> None:
    assert EMBEDDING_MODEL == "BAAI/bge-small-en-v1.5"
    assert Path(DATA_FILE).name == "movie_buddy_starter_3000.xlsx"

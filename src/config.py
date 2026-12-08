"""Shared configuration and path definitions for Movie Buddy."""

from pathlib import Path
import os
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_FILE = BASE_DIR / "data" / "movie_buddy_starter_3000.xlsx"
PROCESSED_DIR = BASE_DIR / "data" / "processed"
ARTIFACTS_DIR = BASE_DIR / "artifacts"
CHROMA_DIR = BASE_DIR / "data" / "chroma"
CHROMA_COLLECTION_NAME = "movie_buddy_titles"
CATALOG_FILE = PROCESSED_DIR / "catalog.json"
CHUNKS_FILE = PROCESSED_DIR / "chunks.json"

EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b").strip()
GROQ_TEMPERATURE = float(os.getenv("GROQ_TEMPERATURE", "0.2"))
GROQ_MAX_TOKENS = int(os.getenv("GROQ_MAX_TOKENS", "500"))
GROQ_REASONING_EFFORT = os.getenv("GROQ_REASONING_EFFORT", "low").strip()
GROQ_TIMEOUT_SECONDS = float(os.getenv("GROQ_TIMEOUT_SECONDS", "15"))
SESSION_MAX_HISTORY = int(os.getenv("SESSION_MAX_HISTORY", "6"))
MAX_RESULTS = int(os.getenv("MAX_RESULTS", "5"))

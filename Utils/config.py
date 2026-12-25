"""Centralized configuration for VitalStride AI."""

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Load apikey.env first (preserving existing project convention), then .env if present
load_dotenv(dotenv_path=BASE_DIR / "apikey.env", override=False)
load_dotenv(dotenv_path=BASE_DIR / ".env", override=False)


def _get_bool(name: str, default: bool = False) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _get_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _get_csv(name: str, default: list[str]) -> list[str]:
    raw = os.getenv(name)
    if not raw:
        return default
    return [item.strip() for item in raw.split(",") if item.strip()]


class Settings:
    """Application settings resolved dynamically from environment variables."""

    APP_NAME = "VitalStride AI"
    APP_VERSION = "2.0.0"

    BASE_DIR = BASE_DIR
    USER_DATA_DIR = Path(os.getenv("USER_DATA_DIR", str(BASE_DIR / "UserData")))
    UPLOAD_DIR = USER_DATA_DIR / "uploads"
    LEGACY_PDF_DIR = USER_DATA_DIR / "PDFs"
    RESULTS_DIR = Path(os.getenv("RESULTS_DIR", str(BASE_DIR / "Results")))

    # Database
    @property
    def DB_PATH(self) -> str:
        return os.getenv("HEALTHAGENT_DB_PATH", str(BASE_DIR / "healthagent.db"))

    # LLM Provider (OpenRouter or any OpenAI-compatible API)
    @property
    def LLM_API_KEY(self) -> str:
        return (
            os.getenv("OPENROUTER_API_KEY")
            or os.getenv("OPENAI_API_KEY")
            or os.getenv("LLM_API_KEY")
            or ""
        ).strip()

    @property
    def LLM_BASE_URL(self) -> str:
        return os.getenv("LLM_BASE_URL", "https://openrouter.ai/api/v1").strip()

    @property
    def LLM_MODEL(self) -> str:
        return os.getenv("LLM_MODEL", "google/gemma-3-12b-it:free").strip()

    @property
    def VISION_LLM_MODEL(self) -> str:
        # Vision-capable OpenAI-compatible model (e.g., google/gemini-2.0-flash-001, openai/gpt-4o-mini)
        return os.getenv("VISION_LLM_MODEL", self.LLM_MODEL).strip()

    @property
    def SUMMARY_LLM_MODEL(self) -> str:
        return os.getenv("SUMMARY_LLM_MODEL", self.LLM_MODEL).strip()

    @property
    def LLM_TIMEOUT(self) -> int:
        return _get_int("LLM_TIMEOUT", 120)

    @property
    def LLM_MAX_RETRIES(self) -> int:
        return _get_int("LLM_MAX_RETRIES", 2)

    # Embedding / RAG Settings
    @property
    def EMBEDDING_PROVIDER(self) -> str:
        """One of: auto, openai, local, hash_tfidf."""
        return os.getenv("EMBEDDING_PROVIDER", "auto").strip().lower()

    @property
    def EMBEDDING_API_KEY(self) -> str:
        return (os.getenv("EMBEDDING_API_KEY") or self.LLM_API_KEY).strip()

    @property
    def EMBEDDING_BASE_URL(self) -> str:
        return os.getenv("EMBEDDING_BASE_URL", self.LLM_BASE_URL).strip()

    @property
    def EMBEDDING_MODEL(self) -> str:
        return os.getenv("EMBEDDING_MODEL", "openai/text-embedding-3-small").strip()

    @property
    def LOCAL_EMBEDDING_MODEL(self) -> str:
        return os.getenv(
            "LOCAL_EMBEDDING_MODEL",
            "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        ).strip()

    @property
    def RAG_TOP_K(self) -> int:
        return _get_int("RAG_TOP_K", 6)

    @property
    def RAG_CHUNK_SIZE(self) -> int:
        return _get_int("RAG_CHUNK_SIZE", 900)

    @property
    def RAG_CHUNK_OVERLAP(self) -> int:
        return _get_int("RAG_CHUNK_OVERLAP", 150)

    @property
    def RAG_MAX_CONTEXT_CHARS(self) -> int:
        return _get_int("RAG_MAX_CONTEXT_CHARS", 5500)

    # Upload limits
    @property
    def MAX_UPLOAD_MB(self) -> int:
        return _get_int("MAX_UPLOAD_MB", 15)

    @property
    def MAX_PDF_VISION_PAGES(self) -> int:
        return _get_int("MAX_PDF_VISION_PAGES", 4)

    # Memory Settings
    @property
    def MEMORY_WINDOW_TURNS(self) -> int:
        return _get_int("MEMORY_WINDOW_TURNS", 8)

    @property
    def MEMORY_SUMMARY_TRIGGER(self) -> int:
        return _get_int("MEMORY_SUMMARY_TRIGGER", 12)

    @property
    def ENABLE_LLM_MEMORY_EXTRACTION(self) -> bool:
        return _get_bool("ENABLE_LLM_MEMORY_EXTRACTION", False)

    # Security & Server
    @property
    def AUTH_REQUIRED(self) -> bool:
        return _get_bool("AUTH_REQUIRED", True)

    @property
    def AUTH_TOKEN_TTL_DAYS(self) -> int:
        return _get_int("AUTH_TOKEN_TTL_DAYS", 14)

    @property
    def CORS_ORIGINS(self) -> list[str]:
        return _get_csv(
            "CORS_ORIGINS",
            ["http://localhost:3000", "http://127.0.0.1:3000"],
        )

    @property
    def FLASK_DEBUG(self) -> bool:
        return _get_bool("FLASK_DEBUG", False)

    @property
    def PORT(self) -> int:
        return _get_int("PORT", 5000)

    @property
    def HOST(self) -> str:
        return os.getenv("HOST", "127.0.0.1").strip()

    @property
    def SECRET_KEY(self) -> str:
        env_key = os.getenv("SECRET_KEY", "").strip()
        if env_key:
            return env_key
        key_file = self.USER_DATA_DIR / ".secret_key"
        try:
            self.USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
            if key_file.exists():
                existing = key_file.read_text(encoding="utf-8").strip()
                if existing:
                    return existing
            import secrets
            generated = secrets.token_hex(32)
            key_file.write_text(generated, encoding="utf-8")
            return generated
        except OSError:
            import secrets
            return secrets.token_hex(32)

    def ensure_directories(self) -> None:
        self.USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        self.LEGACY_PDF_DIR.mkdir(parents=True, exist_ok=True)
        self.RESULTS_DIR.mkdir(parents=True, exist_ok=True)


settings = Settings()

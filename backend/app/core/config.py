"""
Application Configuration
"""
from datetime import timedelta
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    """Application settings."""

    # Allow extra fields from .env
    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    # Application
    ENVIRONMENT: Literal["development", "testing", "demo", "production"] = "development"
    APP_NAME: str = "InternalKnowledgeHub"
    DEBUG: bool = False
    SECRET_KEY: str = "your-super-secret-key-change-in-production"

    # Flask (optional, from .env)
    FLASK_APP: str | None = None
    FLASK_ENV: str | None = None

    # Database
    DATABASE_URL: str = "sqlite:///./data/app.db"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    ANSWER_CACHE_ENABLED: bool = False
    ANSWER_CACHE_TTL_SECONDS: int = Field(default=300, ge=1, le=3600)
    ANSWER_CACHE_MAX_BYTES: int = Field(default=65536, ge=1024, le=262144)
    CELERY_BROKER_URL: str = "redis://localhost:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/0"
    CELERY_BROKER_TIMEOUT: float = 3.0

    # Ollama - support both naming conventions
    OLLAMA_HOST: str = "http://localhost:11434"
    OLLAMA_BASE_URL: str | None = None  # Alternative name
    OLLAMA_MODEL: str = "qwen3:4b-instruct-2507-q4_K_M"
    LLM_MODEL: str | None = None  # Alternative name
    OLLAMA_EMBED_MODEL: str = "nomic-embed-text:v1.5"
    EMBEDDING_MODEL: str | None = None  # Alternative name
    OLLAMA_NUM_GPU: int = 99
    OLLAMA_KEEP_ALIVE: str = "5m"

    # ChromaDB
    CHROMA_HOST: str = "localhost"
    CHROMA_PORT: int = 8000
    CHROMA_PATH: str = "./data/chroma"

    # File Storage
    UPLOAD_PATH: str = "./uploads"
    UPLOAD_FOLDER: str | None = None  # Alternative name
    MAX_UPLOAD_SIZE: int = 52428800  # 50MB
    MAX_CONTENT_LENGTH: int | None = None  # Alternative name
    ALLOWED_EXTENSIONS: str = "pdf,docx,md,txt"

    # JWT
    JWT_SECRET_KEY: str = "your-jwt-secret-key-change-in-production"
    JWT_ACCESS_TOKEN_EXPIRES: int = 3600  # seconds
    JWT_REFRESH_TOKEN_EXPIRES: int = 604800  # 7 days in seconds

    # RAG Settings
    RAG_CHUNK_SIZE: int = 250
    RAG_CHUNK_OVERLAP: int = 48
    RAG_TOP_K: int = 5
    RAG_HYBRID_ALPHA: float = 0.7
    RAG_RERANKER_MODEL: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    RAG_RERANKER_REVISION: str = "c5ee24cb16019beea0893ab7796b1df96625c6b8"
    RAG_RERANKER_DEVICE: str | None = None
    RAG_RERANKER_MIN_LOGIT: float = Field(default=3.5, allow_inf_nan=False)

    # Optional metadata-only Langfuse export
    LANGFUSE_ENABLED: bool = False
    LANGFUSE_BASE_URL: str = "https://cloud.langfuse.com"
    LANGFUSE_PUBLIC_KEY: str = ""
    LANGFUSE_SECRET_KEY: SecretStr = SecretStr("")

    # CORS
    CORS_ORIGINS: str = "http://localhost:3000,http://localhost:5173,http://localhost:80,http://localhost"

    # Logging
    LOG_LEVEL: str = "INFO"

    @model_validator(mode="after")
    def validate_deployment(self) -> Self:
        if self.ENVIRONMENT in ("development", "testing"):
            return self

        secrets = (self.SECRET_KEY, self.JWT_SECRET_KEY)
        if (
            self.DEBUG
            or len(set(secrets)) != 2
            or self.SECRET_KEY == type(self).model_fields["SECRET_KEY"].default
            or self.JWT_SECRET_KEY == type(self).model_fields["JWT_SECRET_KEY"].default
            or any(len(key.strip()) < 32 for key in secrets)
        ):
            raise ValueError("Deployment requires debug off and two distinct non-default secrets of at least 32 characters")

        try:
            database = make_url(self.DATABASE_URL)
        except ArgumentError:
            raise ValueError("Deployment requires a valid PostgreSQL URL") from None
        if (
            database.get_backend_name() != "postgresql"
            or not database.host
            or not database.database
            or not database.username
            or len(database.password or "") < 24
        ):
            raise ValueError("Deployment requires PostgreSQL with a non-default password of at least 24 characters")

        for value in (self.REDIS_URL, self.CELERY_BROKER_URL, self.CELERY_RESULT_BACKEND):
            url = urlsplit(value)
            if url.scheme not in ("redis", "rediss") or url.hostname in (None, "localhost", "127.0.0.1", "::1"):
                raise ValueError("Deployment requires explicit Redis and Celery service URLs")
        if (
            urlsplit(self.OLLAMA_HOST).scheme not in ("http", "https")
            or urlsplit(self.OLLAMA_HOST).hostname in (None, "localhost", "127.0.0.1", "::1")
            or self.CHROMA_HOST in ("", "localhost", "127.0.0.1", "::1")
        ):
            raise ValueError("Deployment requires explicit Chroma and Ollama service addresses")
        if (
            self.CORS_ORIGINS == type(self).model_fields["CORS_ORIGINS"].default
            or any(
                urlsplit(origin).scheme not in ("http", "https")
                or not urlsplit(origin).hostname
                or "*" in origin
                for origin in self.cors_origins_list
            )
        ):
            raise ValueError("Deployment requires explicit browser origins")
        return self

    @property
    def ollama_url(self) -> str:
        """Get Ollama URL, preferring OLLAMA_BASE_URL if set."""
        return self.OLLAMA_BASE_URL or self.OLLAMA_HOST

    @property
    def llm_model_name(self) -> str:
        """Get LLM model name."""
        return self.LLM_MODEL or self.OLLAMA_MODEL

    @property
    def embed_model_name(self) -> str:
        """Get embedding model name."""
        return self.EMBEDDING_MODEL or self.OLLAMA_EMBED_MODEL

    @property
    def upload_directory(self) -> str:
        """Get upload directory path."""
        return self.UPLOAD_FOLDER or self.UPLOAD_PATH

    @property
    def jwt_access_expires(self) -> timedelta:
        """Get JWT access token expiration timedelta."""
        return timedelta(seconds=self.JWT_ACCESS_TOKEN_EXPIRES)

    @property
    def jwt_refresh_expires(self) -> timedelta:
        """Get JWT refresh token expiration timedelta."""
        return timedelta(seconds=self.JWT_REFRESH_TOKEN_EXPIRES)

    @property
    def cors_origins_list(self) -> list[str]:
        """Get CORS origins as list."""
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",")]

    @property
    def allowed_extensions_list(self) -> list[str]:
        """Get allowed extensions as list."""
        return [ext.strip().lower() for ext in self.ALLOWED_EXTENSIONS.split(",")]


settings = Settings()

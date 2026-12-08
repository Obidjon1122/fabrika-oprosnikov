"""Application settings, read from environment / .env (see .env.example)."""
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(ROOT_DIR / ".env"), str(BACKEND_DIR / ".env")),
        extra="ignore",
    )

    wiki_lang: str = "ru"
    trends_geo: str = "RU"
    # auto | live | offline
    data_mode: str = "auto"
    database_url: str = f"sqlite:///{BACKEND_DIR / 'data' / 'quiz.db'}"

    # auto | none | gemini | groq
    llm_provider: str = "auto"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-flash-lite-latest"
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    llm_timeout: float = 90.0

    http_timeout: float = 15.0
    http_retries: int = 2
    user_agent: str = Field(
        default="QuizFactoryPrototype/0.1 (educational prototype)",
        validation_alias="WIKIMEDIA_USER_AGENT",
    )

    topics_ttl_minutes: int = 180
    topics_limit: int = 24
    seed_demo: bool = True
    static_dir: str = str(ROOT_DIR / "frontend" / "dist")
    snapshot_path: str = str(BACKEND_DIR / "app" / "seed" / "snapshot.json")

    @property
    def resolved_llm_provider(self) -> str:
        """Which LLM provider is actually usable right now ('none' if no key)."""
        p = self.llm_provider.lower()
        if p == "gemini":
            return "gemini" if self.gemini_api_key else "none"
        if p == "groq":
            return "groq" if self.groq_api_key else "none"
        if p == "auto":
            if self.gemini_api_key:
                return "gemini"
            if self.groq_api_key:
                return "groq"
        return "none"


settings = Settings()

"""Application configuration from environment."""

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # Database
    db_name: str = "breakingbad"
    db_user: str = "heisenberg"
    db_password: str = "walterwhite"
    db_host: str = "localhost"
    db_port: str = "5432"

    # JWT
    jwt_secret_key: str = "your-secret-key-change-in-production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24  # 24 hours

    # Logging
    log_level: str = "DEBUG"
    log_file: str = ""

    # LLM / tools
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"
    weather_api_key: str = ""
    weather_api_base_url: str = "https://api.openweathermap.org/data/2.5"

    # NewsAPI (geopolitics / world affairs tool)
    news_api_key: str = ""
    news_api_base_url: str = "https://newsapi.org/v2"

    @field_validator("weather_api_key", mode="before")
    @classmethod
    def strip_weather_api_key(cls, v: str) -> str:
        if isinstance(v, str):
            return v.strip()
        return v or ""

    @field_validator("news_api_key", mode="before")
    @classmethod
    def strip_news_api_key(cls, v: str) -> str:
        if isinstance(v, str):
            return v.strip()
        return v or ""

    @property
    def database_url(self) -> str:
        return (
            f"postgresql://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )


settings = Settings()

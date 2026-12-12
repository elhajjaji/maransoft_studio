"""Configuration read from the environment (APP_ prefix) and the .env file."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="APP_", extra="ignore")

    app_name: str = "{{project_name}}"
    environment: str = "dev"
    log_level: str = "INFO"
    demo_data: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()

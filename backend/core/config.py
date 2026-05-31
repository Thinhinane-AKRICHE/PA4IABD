"""
Configuration centralisée de l'application
"""
from pydantic_settings import BaseSettings
from typing import List


class Settings(BaseSettings):
    # Database
    DATABASE_URL: str

    # OpenAI
    OPENAI_API_KEY: str
    OPENAI_MODEL: str = "gpt-4o-mini"

    # Mistral
    MISTRAL_API_KEY: str | None = None
    MISTRAL_MODEL: str = "mistral-small-latest"

    # HuggingFace
    HUGGINGFACEHUB_API_TOKEN: str | None = None
    HF_MODEL: str = "mistralai/Mistral-7B-Instruct-v0.2"

    # Geoapify
    GEOAPIFY_API_KEY: str | None = None

    # Default model
    DEFAULT_MODEL_PROVIDER: str = "openai"

    # API
    API_V1_PREFIX: str = "/api/v1"
    PROJECT_NAME: str = "TravelBuddy"

    # CORS
    CORS_ORIGINS: List[str] = ["http://localhost:3000", "http://localhost:5173"]

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"


settings = Settings()
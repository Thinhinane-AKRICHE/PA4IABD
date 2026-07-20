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
    OPENAI_MODEL: str = "gpt-4.1-nano"

    # Mistral (optionnel : laissé vide tant qu'on ne s'en sert pas)
    MISTRAL_API_KEY: str = ""
    MISTRAL_MODEL: str = "mistral-small-latest"

    # HuggingFace (optionnel : laissé vide tant qu'on ne s'en sert pas)
    HF_TOKEN: str = ""
    HF_MODEL: str = "meta-llama/Meta-Llama-3-8B-Instruct"

    # Fournisseur de modèle utilisé par défaut
    DEFAULT_LLM_PROVIDER: str = "openai"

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
from langchain_openai import ChatOpenAI
from langchain_mistralai import ChatMistralAI
from langchain_huggingface import ChatHuggingFace, HuggingFaceEndpoint

from core.config import settings


def get_llm(provider: str = "openai"):
    provider = provider.lower()

    if provider == "openai":
        return ChatOpenAI(
            model=settings.OPENAI_MODEL,
            temperature=0
        )

    if provider == "mistral":
        return ChatMistralAI(
            model=settings.MISTRAL_MODEL,
            temperature=0
        )

    if provider == "huggingface":
        endpoint = HuggingFaceEndpoint(
            repo_id=settings.HF_MODEL,
            temperature=0.2,
            max_new_tokens=1024
        )

        return ChatHuggingFace(llm=endpoint)

    raise ValueError(f"Provider LLM inconnu : {provider}")
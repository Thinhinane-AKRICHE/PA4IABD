"""
Usine à modèles (LLM factory)
-----------------------------
Choisit le fournisseur d'IA selon un nom : "openai", "mistral" ou "huggingface".
- Imports "paresseux" : Mistral et HuggingFace ne sont importés QUE dans leur cas
  → si ces paquets ne sont pas installés, le backend ne plante pas au démarrage.
- streaming=True : on garde l'effet "mot par mot" (au moins pour OpenAI).
"""
from core.config import settings
from langchain_openai import ChatOpenAI


def get_llm(provider: str = "", streaming: bool = True):
    # Si aucun fournisseur précisé, on prend celui par défaut (config)
    provider = (provider or settings.DEFAULT_LLM_PROVIDER).lower()

    if provider == "openai":
        return ChatOpenAI(
            model=settings.OPENAI_MODEL,
            temperature=0,
            streaming=streaming,
        )

    if provider == "mistral":
        from langchain_mistralai import ChatMistralAI
        return ChatMistralAI(
            model=settings.MISTRAL_MODEL,
            temperature=0,
            streaming=streaming,
        )

    if provider == "huggingface":
        from langchain_huggingface import ChatHuggingFace, HuggingFaceEndpoint
        endpoint = HuggingFaceEndpoint(
            repo_id=settings.HF_MODEL,
            temperature=0.2,
            max_new_tokens=1024,
        )
        return ChatHuggingFace(llm=endpoint)

    raise ValueError(f"Provider LLM inconnu : {provider}")
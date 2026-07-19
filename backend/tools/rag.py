"""
RAG Tool de Travel Buddy.

Tool principal: search_rag(destination, query)
→ Cherche dans Wikivoyage pour n'importe quelle ville.
→ Auto-ingère la ville si elle n'est pas déjà en base.
→ Repli automatique FR → EN si l'article français est trop pauvre.
→ Garde-fou anti-hallucination : refuse de renvoyer un contexte trop maigre.
"""

import os
import re
from pathlib import Path
from openai import OpenAI
from dotenv import load_dotenv
from utils.wikivoyage_loader import fetch_wikivoyage_with_fallback
import chromadb


# ============================================================
# SETUP (s'exécute à l'import du module)
# ============================================================
load_dotenv()

# Initialisation OpenAI
openai_client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

# Chemin ChromaDB (compatible Docker)
CHROMA_PATH = os.getenv("CHROMA_PERSIST_DIR", "/app/chroma_db")
Path(CHROMA_PATH).mkdir(parents=True, exist_ok=True)

# Garde-fou anti-hallucination : nombre minimal de caractères utiles que la
# recherche doit ramener pour être jugée fiable. En dessous, on préfère dire
# "je n'ai pas assez d'informations" plutôt que de laisser le modèle broder.
# Cohérent avec MIN_ARTICLE_CHARS du loader (mesure : Tombouctou FR = 983).
MIN_CONTEXT_CHARS = 400

# Cache négatif : destinations dont l'ingestion a déjà échoué dans ce process.
_FAILED_DESTINATIONS: set[str] = set()

# Initialisation ChromaDB avec gestion d'erreur
try:
    chroma_client = chromadb.PersistentClient(path=CHROMA_PATH)
    collection = chroma_client.get_or_create_collection(
        name="travel_chunks",
        metadata={"hnsw:space": "cosine"}
    )
    print(f"✓ ChromaDB initialisé : {collection.count()} chunks en base")
except Exception as e:
    print(f"⚠️  Erreur ChromaDB : {e}")
    chroma_client = chromadb.PersistentClient(path=CHROMA_PATH)
    collection = chroma_client.get_or_create_collection(
        name="travel_chunks",
        metadata={"hnsw:space": "cosine"}
    )


# ============================================================
# FONCTIONS UTILITAIRES
# ============================================================

def normalize_destination(destination: str) -> str:
    """
    Ramène un libellé libre vers un titre de ville exploitable par Wikivoyage.
    'Paris 12 Nation' → 'Paris' ; 'Paris, France' → 'Paris'.
    """
    if not destination:
        return destination

    d = destination.strip()

    m = re.match(r"^\s*([A-Za-zÀ-ÿ'’\-\s]+?)\s+\d{1,2}(\s|e|ème|er|$)", d)
    if m:
        return m.group(1).strip()

    if "," in d:
        return d.split(",")[0].strip()

    return d


def chunk_text(text: str, chunk_size: int = 500, overlap: int = 50) -> list:
    """Découpe un texte en chunks avec overlap pour préserver le contexte."""
    words = text.split()
    chunks = []
    current_chunk = []
    current_size = 0

    for word in words:
        if current_size + len(word) > chunk_size:
            chunks.append(" ".join(current_chunk))

            overlap_words = []
            overlap_size = 0
            for w in reversed(current_chunk):
                if overlap_size + len(w) > overlap:
                    break
                overlap_words.insert(0, w)
                overlap_size += len(w) + 1

            current_chunk = overlap_words + [word]
            current_size = overlap_size + len(word)
        else:
            current_chunk.append(word)
            current_size += len(word) + 1

    if current_chunk:
        chunks.append(" ".join(current_chunk))

    return chunks


def is_destination_indexed(destination: str) -> bool:
    """Vérifie si la destination existe déjà dans la base."""
    try:
        results = collection.get(where={"destination": destination}, limit=1)
        return len(results["ids"]) > 0
    except Exception as e:
        print(f"⚠️  Erreur vérification index : {e}")
        return False


def ingest_destination(destination: str) -> int:
    """Télécharge (FR, repli EN), chunke, embed et stocke. Retourne le nb de chunks."""
    print(f"\n🔄 Ingestion de {destination}...")

    try:
        # 1. Télécharger depuis Wikivoyage AVEC repli anglais si le FR est pauvre
        text, source_lang = fetch_wikivoyage_with_fallback(destination)

        # 2. Chunker
        chunks = chunk_text(text, chunk_size=500)
        print(f"   ✂️  {len(chunks)} chunks créés (source {source_lang})")

        # 3. Embedder TOUS les chunks en UN SEUL appel
        print(f"   🔢 Création des embeddings...")
        response = openai_client.embeddings.create(
            model="text-embedding-3-small",
            input=chunks
        )
        embeddings = [item.embedding for item in response.data]

        # 4. Supprimer les anciens chunks de cette destination (re-ingestion)
        existing = collection.get(where={"destination": destination})
        if existing["ids"]:
            collection.delete(ids=existing["ids"])

        # 5. Stocker dans ChromaDB (on garde la langue de la source en métadonnée)
        collection.add(
            ids=[f"{destination}_{i}" for i in range(len(chunks))],
            documents=chunks,
            embeddings=embeddings,
            metadatas=[{"destination": destination, "lang": source_lang} for _ in chunks]
        )

        print(f"   ✅ {len(chunks)} chunks stockés pour {destination}")
        return len(chunks)

    except Exception as e:
        # Cas normal et attendu : ni FR ni EN n'ont d'article exploitable.
        _FAILED_DESTINATIONS.add(destination)
        print(f"   ℹ️  Pas d'article Wikivoyage pour '{destination}' — enrichissement ignoré.")
        return 0


# ============================================================
# LE TOOL — search_rag
# ============================================================

# Message renvoyé à l'agent quand la base ne contient pas assez de matière.
# Formulé pour que le modèle NE PUISSE PAS broder autour : il n'y a aucun fait
# à compléter, seulement une consigne d'honnêteté.
_INSUFFICIENT = (
    "DONNÉES INSUFFISANTES : la base ne contient pas assez d'informations "
    "fiables sur cette destination. Ne fournis AUCUN détail de mémoire "
    "(monuments, prix, adresses). Indique honnêtement à l'utilisateur que tu "
    "n'as pas assez d'informations vérifiées sur ce lieu et propose-lui de "
    "poser une question sur une destination plus documentée."
)


def _total_chars(documents) -> int:
    """Somme des longueurs des chunks renvoyés par ChromaDB."""
    if not documents or not documents[0]:
        return 0
    return sum(len(d) for d in documents[0] if d)


def search_rag(destination: str, query: str, n_results: int = 3) -> dict:
    """
    LE TOOL principal de Travel Buddy.
    Cherche les chunks Wikivoyage les plus pertinents pour une question.
    Auto-ingère la destination (avec repli EN) si absente de la base.
    Applique un garde-fou : refuse de renvoyer un contexte trop maigre.
    """
    try:
        destination = normalize_destination(destination)

        # Ingestion déjà tentée et échouée → dégradation gracieuse
        if destination in _FAILED_DESTINATIONS:
            return {"documents": [[_INSUFFICIENT]], "error": "no_article"}

        # AUTO-INGESTION si nouvelle destination
        if not is_destination_indexed(destination):
            print(f"⚠️  {destination} n'est pas en base. Ingestion automatique...")
            if ingest_destination(destination) == 0:
                return {"documents": [[_INSUFFICIENT]], "error": "no_article"}

        # Embedder la query
        response = openai_client.embeddings.create(
            model="text-embedding-3-small",
            input=query
        )
        query_embedding = response.data[0].embedding

        # Chercher dans ChromaDB
        results = collection.query(
            query_embeddings=[query_embedding],
            n_results=n_results,
            where={"destination": destination}
        )

        docs = results.get("documents") if results else None

        # GARDE-FOU : si le contexte récupéré est trop maigre, on refuse de le
        # transmettre. Le modèle recevra la consigne d'honnêteté, pas des miettes.
        if not docs or _total_chars(docs) < MIN_CONTEXT_CHARS:
            print(f"   🛡️  Contexte insuffisant pour {destination} "
                  f"({_total_chars(docs)} car.) — garde-fou activé.")
            return {"documents": [[_INSUFFICIENT]], "error": "insufficient_context"}

        return {"documents": docs, "error": None}

    except Exception as e:
        print(f"❌ Erreur search_rag : {e}")
        return {"documents": [[f"Erreur lors de la recherche : {str(e)}"]], "error": str(e)}


# ============================================================
# TEST (s'exécute si on lance ce fichier)
# ============================================================
if __name__ == "__main__":
    print("=" * 60)
    print("🚀 TEST RAG COMPLET — fallback + garde-fou")
    print("=" * 60)

    tests = [
        ("Paris", "Quels musées historiques visiter ?"),      # riche FR
        ("Tombouctou", "Que visiter ?"),                      # pauvre FR → repli EN
    ]

    for ville, query in tests:
        print(f"\n❓ [{ville}] {query}")
        result = search_rag(ville, query, n_results=3)
        chunks = result.get("documents", [[]])[0]
        print(f"   error = {result.get('error')}")
        for i, chunk in enumerate(chunks, 1):
            apercu = chunk.replace("\n", " ")[:130]
            print(f"   {i}. {apercu}...")

    print(f"\nTotal dans la collection : {collection.count()} chunks")
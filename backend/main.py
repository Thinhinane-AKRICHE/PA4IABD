# ⚠️ CE PATCH DOIT ÊTRE LA TOUTE PREMIÈRE CHOSE DU FICHIER,
# avant même les imports FastAPI. Neon (base Postgres) retourne des adresses
# IPv6 en plus d'IPv4 ; le réseau ECS/Fargate n'a pas de route IPv6 sortante,
# ce qui provoque un "Network is unreachable" et bloque toutes les connexions DB.
# On force ici la résolution DNS à ne renvoyer que des adresses IPv4, pour tout
# le process (donc pour le pool d'auth ET pour le pool de l'agent LangGraph).
import socket

_original_getaddrinfo = socket.getaddrinfo

def _getaddrinfo_ipv4_only(host, port, family=0, type=0, proto=0, flags=0):
    return _original_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)

socket.getaddrinfo = _getaddrinfo_ipv4_only


from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from contextlib import asynccontextmanager
import logging
import os

from api.routes import chat, auth, profile, voyages
from api.dependencies import init_db_pool, close_db_pool, get_db_connection, get_pool_stats

# ... reste du fichier inchangé


# Configuration du logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s'
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Gère le cycle de vie de l'application"""
    # ========== STARTUP ==========
    logger.info("=" * 60)
    logger.info("Démarrage de l'application TravelBuddy")
    logger.info("=" * 60)

    try:
        init_db_pool()
        logger.info("Application prête")
    except Exception as e:
        logger.error(f"Erreur lors de l'initialisation du pool: {e}")
        raise

    yield

    # ========== SHUTDOWN ==========
    logger.info("=" * 60)
    logger.info("Arrêt de l'application TravelBuddy")
    logger.info("=" * 60)
    close_db_pool()
    logger.info("Application arrêtée proprement")


# Création de l'app avec lifespan
app = FastAPI(
    title="TravelBuddy API",
    version="1.0.0",
    lifespan=lifespan
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
    "http://localhost:3000",
    "https://main.d1xr1dvfb1wwik.amplifyapp.com",
],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Routes AVEC le préfixe /api
app.include_router(auth.router, prefix="/api")
app.include_router(chat.router, prefix="/api")
app.include_router(profile.router, prefix="/api")
app.include_router(voyages.router, prefix="/api")   # ← AJOUT : branche les routes voyages

# ── Fichiers générés (PDFs) ──────────────────────────────────────────────
# Sert le dossier "generated_files" à l'URL "/generated_files", pour que les
# PDFs produits par tools/pdf_generator.py (ex: generated_files/pdfs/xxx.pdf)
# soient téléchargeables via http://<host>:8000/generated_files/pdfs/xxx.pdf.
os.makedirs("generated_files/pdfs", exist_ok=True)
app.mount("/generated_files", StaticFiles(directory="generated_files"), name="generated_files")


@app.get("/")
def read_root():
    return {"message": "TravelBuddy API - Votre compagnon de voyage intelligent"}


@app.get("/api/health")
def health_check():
    """Vérifie la santé de l'API et de la base de données"""
    try:
        # Test de connexion à la DB
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")

        # Récupère les stats du pool
        pool_stats = get_pool_stats()

        return {
            "status": "healthy",
            "message": "API opérationnelle",
            "database": "connected",
            "pool": pool_stats
        }
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        return {
            "status": "unhealthy",
            "message": "Problème détecté",
            "database": "disconnected",
            "error": str(e)
        }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        log_level="info"
    )
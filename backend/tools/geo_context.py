"""
tools/geo_context.py — Position GPS réelle de l'utilisateur, transmise hors LLM.

Même logique que le contextvar utilisé pour l'identité utilisateur : la position
GPS partagée par le navigateur est une donnée fiable et précise (contrairement à
un lieu reformulé en texte puis interprété par le LLM). On la rend disponible aux
tools de recherche (restaurants, hôtels...) via un ContextVar, sans jamais la
faire transiter par un message réécrit ou un paramètre de tool arbitraire.

Portée : un ContextVar est isolé par tâche asyncio. Chaque requête FastAPI
(coroutine) a donc sa propre valeur, sans risque de fuite entre utilisateurs
concurrents — à condition de bien le définir depuis le même contexte d'exécution
que celui qui traite la requête (voir routes/chat.py : pour le streaming, la
valeur est fixée à l'intérieur du thread producteur lui-même, pas dans la
coroutine appelante, car un thread Python classique ne copie pas le contexte
asyncio parent).
"""

from contextvars import ContextVar
from typing import Optional, Tuple

_current_user_location: ContextVar[Optional[Tuple[float, float]]] = ContextVar(
    "_current_user_location", default=None
)


def set_user_location(lat: Optional[float], lon: Optional[float]) -> None:
    """Enregistre la position GPS réelle de l'utilisateur pour cette requête."""
    if lat is not None and lon is not None:
        _current_user_location.set((lat, lon))
    else:
        _current_user_location.set(None)


def get_user_location() -> Optional[Tuple[float, float]]:
    """Renvoie (lat, lon) si une position GPS a été partagée pour cette requête, sinon None."""
    return _current_user_location.get()
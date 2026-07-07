import os
import requests
from dotenv import load_dotenv

load_dotenv()

GOOGLE_PLACES_API_KEY = os.environ.get("GOOGLE_PLACES_API_KEY")

# Marqueur qui sépare le texte "à lire/résumer" du bloc photos "à afficher tel quel".
# Le LLM est instruit (system prompt) à ne jamais recopier ce qui suit ce marqueur :
# le bloc est ajouté automatiquement par le backend après la réponse du LLM.
PHOTO_MARKER = "\n\n---PHOTOS (affichées automatiquement après la réponse, ne pas recopier)---\n"


def _get_photo_url(photo_name: str, max_width: int = 800, timeout: float = 10.0) -> str | None:
    """Résout le nom interne d'une photo Google Places en URL exploitable, sans exposer la clé API."""
    if not photo_name or not GOOGLE_PLACES_API_KEY:
        return None

    url = f"https://places.googleapis.com/v1/{photo_name}/media"
    params = {
        "key": GOOGLE_PLACES_API_KEY,
        "maxWidthPx": max_width,
        "skipHttpRedirect": "true",
    }
    try:
        response = requests.get(url, params=params, timeout=timeout)
        response.raise_for_status()
        return response.json().get("photoUri")
    except Exception as e:
        print(f"Photo Google indisponible : {type(e).__name__}: {e}")
        return None


def get_place_photos(query: str, max_photos: int = 4, max_width: int = 800, timeout: float = 10.0) -> list[str]:
    """
    Récupère des photos RÉELLES (Google Places) pour un lieu en texte libre
    (ville, hôtel, monument, capitale d'un pays...).
    Ne renvoie JAMAIS de photos inventées : liste vide si pas de clé API ou pas de résultat.
    """
    if not GOOGLE_PLACES_API_KEY or not query:
        return []

    url = "https://places.googleapis.com/v1/places:searchText"
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": GOOGLE_PLACES_API_KEY,
        "X-Goog-FieldMask": "places.photos",
    }
    body = {
        "textQuery": query,
        "maxResultCount": 1,
        "languageCode": "fr",
    }

    try:
        response = requests.post(url, headers=headers, json=body, timeout=timeout)
        response.raise_for_status()
        places = response.json().get("places", [])
    except Exception as e:
        print(f"Recherche photo indisponible pour '{query}' : {type(e).__name__}: {e}")
        return []

    if not places:
        return []

    photos_meta = places[0].get("photos", [])
    urls = []
    for photo in photos_meta[:max_photos]:
        photo_name = photo.get("name")
        if not photo_name:
            continue
        url_photo = _get_photo_url(photo_name, max_width=max_width, timeout=timeout)
        if url_photo:
            urls.append(url_photo)
    return urls


def format_photos_markdown(label: str, photo_urls: list[str]) -> str:
    """Formate une liste d'URLs de photos en images markdown, prêtes à être injectées telles quelles."""
    if not photo_urls:
        return ""
    return " ".join(f"![{label}]({url})" for url in photo_urls)


def append_photos_block(text: str, photos_markdown: str) -> str:
    """
    Ajoute un bloc photos délimité par PHOTO_MARKER à la fin d'un texte de tool.
    Le marqueur permet à l'agent de séparer le texte (à résumer) des photos
    (à afficher telles quelles, jamais reformulées par le LLM).
    Si aucune photo, renvoie le texte inchangé (pas de marqueur ajouté).
    """
    if not photos_markdown:
        return text
    return f"{text}{PHOTO_MARKER}{photos_markdown}"
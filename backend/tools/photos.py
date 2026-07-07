import os
import requests
from dotenv import load_dotenv

load_dotenv()

GOOGLE_PLACES_API_KEY = os.environ.get("GOOGLE_PLACES_API_KEY")

PHOTO_MARKER = "\n\n---PHOTOS (affichées automatiquement après la réponse, ne pas recopier)---\n"


def is_image_reachable(url: str, timeout: float = 3.5) -> bool:
    """Vérifie qu'une URL d'image répond bien (évite les vignettes cassées)."""
    if not url:
        return False
    try:
        resp = requests.head(url, timeout=timeout, allow_redirects=True)
        ctype = resp.headers.get("Content-Type", "")
        if resp.status_code == 200 and (ctype.startswith("image/") or ctype == ""):
            return True
        if resp.status_code in (403, 405, 400):
            with requests.get(url, timeout=timeout, stream=True) as resp2:
                ok = resp2.status_code == 200
            return ok
        return False
    except Exception:
        return False


def filter_reachable_photos(urls: list[str], max_photos: int | None = None) -> list[str]:
    """Filtre une liste d'URLs pour ne garder que celles réellement accessibles."""
    valid = [u for u in urls if is_image_reachable(u)]
    if max_photos is not None:
        return valid[:max_photos]
    return valid


def _get_photo_url(photo_name: str, max_width: int = 1200, timeout: float = 10.0) -> str | None:
    """Résout le nom interne d'une photo Google Places en URL exploitable."""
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


def get_place_photos(query: str, max_photos: int = 4, max_width: int = 1200, timeout: float = 10.0) -> list[str]:
    """
    Récupère des photos RÉELLES (Google Places) pour un lieu en texte libre
    (ville, hôtel, monument, capitale d'un pays...). Résolution augmentée
    (1200px) pour un affichage plus net en grand format.
    Ne renvoie que des URLs vérifiées accessibles.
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
    candidate_urls = []
    for photo in photos_meta[: max_photos + 3]:
        photo_name = photo.get("name")
        if not photo_name:
            continue
        url_photo = _get_photo_url(photo_name, max_width=max_width, timeout=timeout)
        if url_photo:
            candidate_urls.append(url_photo)

    return filter_reachable_photos(candidate_urls, max_photos=max_photos)


def format_photos_markdown(label: str, photo_urls: list[str]) -> str:
    """
    Formate une liste d'URLs de photos en images markdown, précédées d'une
    légende en gras pour bien séparer visuellement le bloc photos du texte.
    """
    if not photo_urls:
        return ""
    heading = f"**📸 Photos — {label}**\n\n"
    return heading + " ".join(f"![{label}]({url})" for url in photo_urls)


def append_photos_block(text: str, photos_markdown: str) -> str:
    """Ajoute un bloc photos délimité par PHOTO_MARKER à la fin d'un texte de tool."""
    if not photos_markdown:
        return text
    return f"{text}{PHOTO_MARKER}{photos_markdown}"
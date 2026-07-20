"""
trends.py — Tendances par ville / pays pour TravelBuddy.

Deux sources combinees :
- Ticketmaster Discovery API : evenements tendance (concerts, sport, spectacles).
  URLs monetisables si inscrit au programme d'affiliation Ticketmaster.
- SerpApi Google Trends : requetes associees qui montent pour une destination.

Cles attendues dans backend/.env :
- TICKETMASTER_API_KEY (gratuite : developer.ticketmaster.com)
- SERPAPI_API_KEY (deja utilisee par flights.py / budget.py)
"""

import os
import requests
from dotenv import load_dotenv

load_dotenv()

SERPAPI_API_KEY = os.environ.get("SERPAPI_API_KEY", "")
TICKETMASTER_API_KEY = os.environ.get("TICKETMASTER_API_KEY", "")

SERPAPI_URL = "https://serpapi.com/search"
TICKETMASTER_URL = "https://app.ticketmaster.com/discovery/v2/events.json"


def _ville(location):
    return (location or "").split(",")[0].strip()


def _prix_evenement(event):
    plages = event.get("priceRanges") or []
    if not plages:
        return ""
    p = plages[0]
    mini, maxi = p.get("min"), p.get("max")
    devise = p.get("currency", "")
    if mini is None and maxi is None:
        return ""
    if maxi is None or mini == maxi:
        return f"{round(mini)} {devise}".strip()
    return f"{round(mini)}-{round(maxi)} {devise}".strip()


def _image_evenement(event):
    for img in event.get("images") or []:
        if img.get("url"):
            return img["url"]
    return ""


def _evenements_ticketmaster(location, country_code, category, n):
    if not TICKETMASTER_API_KEY:
        return []
    params = {
        "apikey": TICKETMASTER_API_KEY,
        "city": _ville(location),
        "size": n,
        "sort": "relevance,desc",
        "locale": "*",
    }
    if country_code:
        params["countryCode"] = country_code
    if category:
        params["classificationName"] = category
    try:
        data = requests.get(TICKETMASTER_URL, params=params, timeout=15).json()
    except Exception:
        return []

    events = (data.get("_embedded") or {}).get("events") or []
    resultats = []
    for ev in events:
        debut = (ev.get("dates") or {}).get("start") or {}
        venues = (ev.get("_embedded") or {}).get("venues") or []
        lieu = venues[0].get("name", "") if venues else ""
        classifs = ev.get("classifications") or []
        categorie = (classifs[0].get("segment") or {}).get("name", "") if classifs else ""
        resultats.append({
            "titre": ev.get("name", ""),
            "date": debut.get("localDate", ""),
            "heure": debut.get("localTime", ""),
            "lieu": lieu,
            "categorie": categorie,
            "prix": _prix_evenement(ev),
            "image": _image_evenement(ev),
            "lien": ev.get("url", ""),
            "source": "Ticketmaster",
        })
    return resultats


def _tendances_serpapi(location, n):
    if not SERPAPI_API_KEY:
        return []
    params = {
        "engine": "google_trends",
        "q": _ville(location),
        "data_type": "RELATED_QUERIES",
        "hl": "fr",
        "api_key": SERPAPI_API_KEY,
    }
    try:
        data = requests.get(SERPAPI_URL, params=params, timeout=20).json()
    except Exception:
        return []
    if not isinstance(data, dict) or data.get("error"):
        return []

    related = data.get("related_queries") or {}
    montantes = related.get("rising") or related.get("top") or []
    resultats = []
    for item in montantes[:n]:
        terme = item.get("query")
        if not terme:
            continue
        resultats.append({
            "terme": terme,
            "evolution": item.get("value", ""),
            "source": "Google Trends",
        })
    return resultats


def get_trends(location, country_code="", category="", n=5):
    """
    location     : ville (ou "Ville, Pays"), ex "Paris" ou "Lisbonne, Portugal".
    country_code : code ISO alpha-2 (ex "FR", "PT"). Optionnel mais recommande.
    category     : filtre Ticketmaster ("music", "sports", "arts & theatre"). Optionnel.
    n            : nombre max d'elements par source.
    """
    return {
        "location": location,
        "evenements": _evenements_ticketmaster(location, country_code, category, n),
        "tendances_recherche": _tendances_serpapi(location, n),
    }
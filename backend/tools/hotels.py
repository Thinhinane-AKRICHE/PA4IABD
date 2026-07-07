import os
import requests
from datetime import date, timedelta
from dotenv import load_dotenv
from tools.rag import search_rag
from tools.photos import get_place_photos, filter_reachable_photos

load_dotenv()

GEOAPIFY_API_KEY = os.environ["GEOAPIFY_API_KEY"]
GOOGLE_PLACES_API_KEY = os.environ.get("GOOGLE_PLACES_API_KEY")
SERPAPI_API_KEY = os.environ.get("SERPAPI_API_KEY", "")
SERPAPI_URL = "https://serpapi.com/search"


def geocode_city(city: str):
    """Géolocalise un lieu via Geoapify (ville, arrondissement, quartier, adresse)."""
    url = "https://api.geoapify.com/v1/geocode/search"
    params = {
        "text": city,
        "limit": 1,
        "lang": "fr",
        "apiKey": GEOAPIFY_API_KEY,
    }

    try:
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()

        features = data.get("features", [])
        if not features:
            print(f"Lieu '{city}' introuvable (geocoding)")
            return None

        props = features[0]["properties"]
        lat = props["lat"]
        lon = props["lon"]
        print(f"{city} → lat={lat}, lon={lon} ({props.get('formatted', '')})")
        return (lat, lon)

    except Exception as e:
        print(f"Erreur geocoding : {type(e).__name__}: {e}")
        return None


def geocode_google(query: str, timeout: float = 10.0):
    """
    Géocodage via Google Places Text Search : accepte tel quel n'importe quel
    libellé (ville, rue, adresse, arrondissement « Paris 12 », hôtel, point
    d'intérêt, formulation conversationnelle « près de la gare de Lyon »…).
    """
    if not GOOGLE_PLACES_API_KEY or not query:
        return None

    url = "https://places.googleapis.com/v1/places:searchText"
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": GOOGLE_PLACES_API_KEY,
        "X-Goog-FieldMask": "places.location",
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
        if not places:
            return None
        loc = places[0].get("location", {})
        lat, lon = loc.get("latitude"), loc.get("longitude")
        if lat is None or lon is None:
            return None
        return (lat, lon)
    except Exception as e:
        print(f"Géocodage Google indisponible pour '{query}' : {type(e).__name__}: {e}")
        return None


def geocode_location(query: str):
    """
    Géocode n'importe quel lieu (source unique partagée entre les outils).
    La requête est passée brute : Google Places Text Search interprète lui-même
    le libellé. Geoapify en secours.
    """
    q = (query or "").strip()
    if not q:
        return None

    coords = geocode_google(q)
    if coords is not None:
        return coords

    return geocode_city(q)


def search_hotels(lat: float, lon: float, limit: int = 10, radius: int = 15000):
    """Recherche des hôtels autour d'une position."""
    url = "https://api.geoapify.com/v2/places"
    params = {
        "categories": "accommodation.hotel",
        "filter": f"circle:{lon},{lat},{radius}",
        "limit": limit,
        "apiKey": GEOAPIFY_API_KEY,
    }

    try:
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()

        hotels = []
        for feature in data.get("features", []):
            props = feature["properties"]
            nom = props.get("name", "Hôtel sans nom")
            adresse = props.get("formatted", "Adresse non disponible")

            if nom == "Hôtel sans nom":
                continue

            hotels.append({
                "nom": nom,
                "adresse": adresse,
                "lat": props.get("lat"),
                "lon": props.get("lon")
            })

        print(f"Trouvé {len(hotels)} hôtels dans un rayon de {radius}m")
        return hotels

    except Exception as e:
        print(f"Erreur recherche hôtels : {type(e).__name__}: {e}")
        return []


def _build_hotel_card(nom: str, infos_line: str, subtitle: str, photos: list[str]) -> str:
    """
    Construit une carte Markdown pour UN hôtel : nom en titre, infos (prix/note/
    adresse) juste en dessous, puis SES photos juste après. Chaque hôtel est
    ainsi visuellement séparé et ses photos ne sont jamais mélangées avec
    celles d'un autre hôtel.
    """
    card = f"### {nom}\n"
    if subtitle:
        card += f"{subtitle}\n"
    if infos_line:
        card += f"{infos_line}\n"
    if photos:
        card += "\n" + " ".join(f"![{nom}]({url})" for url in photos) + "\n"
    return card


def get_hotels_geoapify(city: str) -> str:
    """
    Récupère les hôtels via Geoapify avec fallback progressif, sous forme de
    cartes Markdown (une par hôtel, photos incluses juste en dessous).
    """
    coords = geocode_location(city)
    if coords is None:
        return f"Impossible de localiser '{city}'."

    lat, lon = coords

    hotels = []
    for radius in [5000, 10000, 20000]:
        hotels = search_hotels(lat, lon, radius=radius)
        if hotels:
            break

    if not hotels:
        return f"Aucun hôtel trouvé pour '{city}' via Geoapify."

    cards = [f"Hôtels à {city} (via Geoapify) :\n"]
    for idx, h in enumerate(hotels[:10]):
        photos = []
        if idx < 5:
            try:
                raw_photos = get_place_photos(f"{h['nom']} {city}", max_photos=2)
                photos = filter_reachable_photos(raw_photos, max_photos=2)
            except Exception as e:
                print(f"Photos hôtel indisponibles pour '{h['nom']}' : {e}")
                photos = []

        cards.append(_build_hotel_card(h["nom"], infos_line="", subtitle=h["adresse"], photos=photos))

    return "\n".join(cards)


def get_hotels_serpapi(city: str, check_in: str = "", check_out: str = "", limit: int = 6):
    """
    Récupère de VRAIS hôtels avec PRIX ET PHOTOS via SerpApi Google Hotels,
    sous forme de cartes Markdown (une par hôtel). Renvoie None si indisponible.
    """
    if not SERPAPI_API_KEY:
        return None

    if not check_in:
        check_in = (date.today() + timedelta(days=30)).isoformat()
    if not check_out:
        check_out = (date.fromisoformat(check_in) + timedelta(days=1)).isoformat()

    params = {
        "engine": "google_hotels",
        "q": city,
        "check_in_date": check_in,
        "check_out_date": check_out,
        "adults": "2",
        "currency": "EUR",
        "hl": "fr",
        "gl": "fr",
        "api_key": SERPAPI_API_KEY,
    }

    try:
        response = requests.get(SERPAPI_URL, params=params, timeout=25)
        data = response.json()
    except Exception as e:
        print(f"SerpApi Hotels indisponible : {type(e).__name__}: {e}")
        return None

    if not isinstance(data, dict) or data.get("error"):
        return None

    props = data.get("properties") or []
    hotels = []
    for p in props:
        nom = p.get("name")
        if not nom:
            continue
        prix = (p.get("rate_per_night") or {}).get("extracted_lowest")
        note = p.get("overall_rating")
        classe = p.get("hotel_class")
        if not classe and p.get("extracted_hotel_class"):
            classe = f"{p.get('extracted_hotel_class')} étoiles"

        # Photos déjà fournies par SerpApi : on prend quelques candidates de plus
        # que nécessaire pour compenser celles qui seront filtrées comme cassées.
        images = p.get("images") or []
        candidate_photos = [img.get("thumbnail") for img in images[:5] if img.get("thumbnail")]
        photos = filter_reachable_photos(candidate_photos, max_photos=2)

        hotels.append({
            "nom": nom, "prix": prix, "note": note, "classe": classe, "photos": photos,
        })

    if not hotels:
        return None

    hotels.sort(key=lambda h: (h["prix"] is None, h["prix"] or 0))
    hotels = hotels[:limit]

    cards = [
        f"Hôtels à {city} — vrais prix Google Hotels "
        f"(~prix/nuit pour 2 adultes, nuitée indicative du {check_in}) :\n"
    ]
    for h in hotels:
        infos = []
        if h["prix"]:
            infos.append(f"~{h['prix']} €/nuit")
        if h["note"]:
            infos.append(f"⭐ {h['note']}/5")
        infos_line = " · ".join(infos)

        cards.append(_build_hotel_card(h["nom"], infos_line=infos_line, subtitle=h["classe"] or "", photos=h["photos"]))

    return "\n".join(cards)


def get_hotels(city: str) -> str:
    """
    Récupère des informations sur les hôtels d'une ville, une carte par hôtel
    avec ses propres photos juste en dessous (jamais un tas de photos en vrac
    à la fin).
    Stratégie : SerpApi Google Hotels (vrais prix + photos) → Geoapify (noms + photos Google) →
    Wikivoyage (RAG) → générique.
    """
    serp_text = None
    try:
        serp_text = get_hotels_serpapi(city)
    except Exception as e:
        print(f"SerpApi Hotels erreur : {e}")
        serp_text = None

    geoapify_text = ""
    geoapify_ok = False
    if not serp_text:
        try:
            geoapify_text = get_hotels_geoapify(city)
        except Exception as e:
            print(f"Geoapify indisponible : {e}")
            geoapify_text = ""
        geoapify_ok = (
            geoapify_text
            and "Aucun hôtel" not in geoapify_text
            and "Impossible" not in geoapify_text
        )

    rag_advice = ""
    try:
        rag_result = search_rag(city, "hôtels se loger hébergement budget quartiers")

        if isinstance(rag_result, dict) and "documents" in rag_result:
            docs = rag_result["documents"][0][:3]
            rag_advice = "\n\n".join(docs)[:1000]
        elif isinstance(rag_result, list):
            rag_advice = "\n\n".join(rag_result[:3])[:1000]
        else:
            rag_advice = str(rag_result)[:1000]

    except Exception as e:
        print(f"RAG indisponible : {e}")
        rag_advice = ""

    if serp_text:
        response = serp_text
        if rag_advice:
            response += f"\n\n**Conseils quartiers (Wikivoyage) :**\n{rag_advice}"
        response += (
            "\n\nLes prix varient selon les dates et la disponibilité. "
            "Pour réserver, consultez Booking.com ou Google Hotels."
        )
        return response

    elif geoapify_ok:
        response = geoapify_text
        if rag_advice:
            response += f"\n\n**Conseils d'hébergement (Wikivoyage) :**\n{rag_advice}"
        response += (
            "\n\nIMPORTANT : Les prix ne sont pas disponibles via cette source. "
            "Pour voir les tarifs exacts et réserver, consultez Booking.com ou Expedia."
        )
        return response

    elif rag_advice:
        return (
            f"Conseils d'hébergement pour {city} (Wikivoyage) :\n\n"
            f"{rag_advice}\n\n"
            "Pour des hôtels précis avec prix et réservation, consultez Booking.com ou Expedia."
        )

    else:
        return (
            f"Désolé, je n'ai pas pu récupérer d'informations d'hébergement pour {city} actuellement. "
            "Je te conseille de consulter Booking.com, Expedia ou l'office de tourisme local."
        )


def reverse_geocode_label(lat: float, lon: float, timeout: float = 8.0) -> str | None:
    """
    Convertit des coordonnées GPS en libellé exploitable par les tools
    ('quartier, ville' si possible, sinon 'ville'). Renvoie None si échec.
    Utilise Geoapify /v1/geocode/reverse.
    """
    url = "https://api.geoapify.com/v1/geocode/reverse"
    params = {
        "lat": lat,
        "lon": lon,
        "type": "city",
        "lang": "fr",
        "apiKey": GEOAPIFY_API_KEY,
    }
    try:
        r = requests.get(url, params=params, timeout=timeout)
        r.raise_for_status()
        feats = r.json().get("features", [])
        if not feats:
            return None
        p = feats[0]["properties"]
        district = p.get("district") or p.get("suburb") or p.get("neighbourhood")
        city = p.get("city") or p.get("town") or p.get("county")
        if district and city:
            return f"{district}, {city}"
        return district or city or p.get("formatted")
    except Exception as e:
        print(f"Reverse géocodage indisponible : {type(e).__name__}: {e}")
        return None
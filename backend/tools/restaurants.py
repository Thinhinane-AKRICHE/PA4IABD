import os
import json
import requests
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
from dotenv import load_dotenv

from tools.rag import search_rag
from tools.hotels import geocode_location  # géocodeur souple partagé (Google Places + Geoapify)
from tools.geo_context import get_user_location  # position GPS réelle (contextvar, hors LLM)

load_dotenv()

GEOAPIFY_API_KEY = os.environ["GEOAPIFY_API_KEY"]
GOOGLE_PLACES_API_KEY = os.environ.get("GOOGLE_PLACES_API_KEY")

PRICE_LEVEL_LABELS = {
    "PRICE_LEVEL_INEXPENSIVE": "€",
    "PRICE_LEVEL_MODERATE": "€€",
    "PRICE_LEVEL_EXPENSIVE": "€€€",
    "PRICE_LEVEL_VERY_EXPENSIVE": "€€€€",
}

MENU_KEYWORDS = ("menu", "carte", "nos-plats", "la-carte", "notre-carte", "the-menu")

HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; TravelBuddy/1.0)",
    "Accept": "text/html,application/xhtml+xml",
}

# Rayon (m) utilisé pour biaiser la recherche textuelle Google Places
# sur les coordonnées réelles de l'utilisateur (GPS ou lieu géocodé).
TEXT_SEARCH_BIAS_RADIUS = 3000.0


def _resolve_coords(query: str) -> tuple[float, float] | None:
    """
    Détermine les coordonnées à utiliser pour centrer la recherche.

    Priorité au GPS réel de l'utilisateur (contextvar, fixé par la route /chat
    à partir de request.location) plutôt qu'au géocodage du texte `query`.

    Pourquoi : `query` vient d'un paramètre de tool rempli par le LLM à partir du
    message. Quand le message contient plusieurs mentions de lieu (ex: un lieu
    précis tapé par l'utilisateur + une formulation "à proximité" reverse-géocodée
    séparément), le LLM peut recopier la mention la moins précise. Le GPS réel,
    lui, ne transite jamais par le LLM et reste fiable quelle que soit la string
    que le LLM a choisie.

    Si aucune position GPS n'est disponible pour cette requête (pas de partage
    navigateur), on retombe sur le géocodage classique du texte `query`.
    """
    gps = get_user_location()
    if gps:
        return gps
    return geocode_location(query)


def search_restaurants(lat: float, lon: float, limit: int = 10, radius: int = 15000):
    """Recherche des restaurants et cafés autour d'une position (catégories Geoapify)."""
    url = "https://api.geoapify.com/v2/places"
    params = {
        "categories": "catering.restaurant,catering.cafe",
        "filter": f"circle:{lon},{lat},{radius}",
        "bias": f"proximity:{lon},{lat}",
        "limit": limit,
        "apiKey": GEOAPIFY_API_KEY,
    }

    try:
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()

        restos = []
        for feature in data.get("features", []):
            props = feature["properties"]
            nom = props.get("name")

            if not nom:
                continue

            adresse = props.get("formatted", "Adresse non disponible")

            categories = props.get("categories", [])
            est_cafe = any("cafe" in c for c in categories)
            type_lieu = "Café" if est_cafe else "Restaurant"

            restos.append({
                "nom": nom,
                "adresse": adresse,
                "type": type_lieu,
                "lat": props.get("lat"),
                "lon": props.get("lon"),
            })

        print(f"Trouvé {len(restos)} restaurants/cafés dans un rayon de {radius}m")
        return restos

    except Exception as e:
        print(f"Erreur recherche restaurants : {type(e).__name__}: {e}")
        return []


def _format_price_range(price_range: dict) -> str | None:
    """Met en forme la fourchette de prix chiffrée renvoyée par Google."""
    if not price_range:
        return None
    start = price_range.get("startPrice", {})
    end = price_range.get("endPrice", {})
    currency = start.get("currencyCode") or end.get("currencyCode") or ""
    symbole = {"EUR": "€", "USD": "$", "GBP": "£"}.get(currency, currency)
    debut, fin = start.get("units"), end.get("units")
    if debut and fin:
        return f"{debut}–{fin} {symbole}".strip()
    if debut:
        return f"plus de {debut} {symbole}".strip()
    if fin:
        return f"jusqu'à {fin} {symbole}".strip()
    return None


def _get_photo_url(photo_name: str, max_width: int = 800, timeout: float = 10.0) -> str | None:
    """Récupère une URL d'image hébergée par Google sans exposer la clé API."""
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


def _get_photos_urls(photos: list, max_photos: int = 4, max_width: int = 800) -> list[str]:
    """
    Récupère plusieurs URLs d'images pour une fiche.

    L'API ne catégorise pas les photos (pas d'onglet « Menu » exposé) :
    on renvoie donc une galerie brute des premières photos disponibles.
    Chaque photo nécessite un appel HTTP, d'où la limite max_photos.
    """
    urls = []
    for photo in photos[:max_photos]:
        photo_name = photo.get("name")
        if not photo_name:
            continue
        url = _get_photo_url(photo_name, max_width=max_width)
        if url:
            urls.append(url)
    return urls


def _menu_from_jsonld(soup, base_url: str) -> dict | None:
    """Cherche un menu dans les données structurées schema.org (hasMenu / menu)."""
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        candidats = data if isinstance(data, list) else [data]
        if isinstance(data, dict) and "@graph" in data:
            candidats = data["@graph"]
        for item in candidats:
            if not isinstance(item, dict):
                continue
            has_menu = item.get("hasMenu") or item.get("menu")
            if isinstance(has_menu, str):
                return {"menu_url": urljoin(base_url, has_menu), "source": "json-ld"}
            if isinstance(has_menu, dict):
                url = has_menu.get("url") or has_menu.get("@id")
                if url:
                    return {"menu_url": urljoin(base_url, url), "source": "json-ld"}
    return None


def _menu_from_links(soup, base_url: str) -> dict | None:
    """Repère un lien ou un PDF 'menu' / 'carte' sur la page."""
    pdfs, pages = [], []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        texte = (a.get_text() or "").strip().lower()
        cible = (href + " " + texte).lower()
        if any(k in cible for k in MENU_KEYWORDS):
            url = urljoin(base_url, href)
            if href.lower().endswith(".pdf"):
                pdfs.append(url)
            else:
                pages.append(url)
    if pdfs:
        return {"menu_url": pdfs[0], "source": "pdf"}
    if pages:
        return {"menu_url": pages[0], "source": "lien"}
    return None


def _meme_domaine(site_url: str, menu_url: str) -> bool:
    """
    Le menu doit appartenir au même domaine que le site du resto.
    Garde-fou anti faux positif : empêche d'attribuer à un resto le menu d'un autre.
    """
    if not menu_url:
        return False
    d_site = urlparse(site_url).netloc.replace("www.", "").lower()
    d_menu = urlparse(menu_url).netloc.replace("www.", "").lower()
    return d_menu == "" or d_menu == d_site  # "" = lien relatif → même site


def get_menu_from_website(site_url: str, timeout: float = 10.0) -> dict:
    """
    Récupère automatiquement le menu depuis le site du restaurant.

    Flux entièrement automatique (aucune action manuelle) :
    1. charge le site,
    2. cherche un menu structuré JSON-LD (schema.org hasMenu),
    3. sinon repère un lien ou un PDF 'menu' / 'carte',
    4. sinon renvoie introuvable.

    Garde-fou : le menu trouvé DOIT être sur le même domaine que le site.
    Sinon on renvoie introuvable (jamais le menu d'un autre restaurant).
    """
    if not site_url:
        return {"menu_url": None, "source": "pas de site"}

    try:
        response = requests.get(site_url, headers=HTTP_HEADERS, timeout=timeout)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        resultat = (
            _menu_from_jsonld(soup, site_url)
            or _menu_from_links(soup, site_url)
            or {"menu_url": None, "source": "introuvable"}
        )
        if not _meme_domaine(site_url, resultat.get("menu_url")):
            return {"menu_url": None, "source": "introuvable"}
        return resultat
    except Exception as e:
        print(f"Menu indisponible pour '{site_url}' : {type(e).__name__}: {e}")
        return {"menu_url": None, "source": "erreur"}


def enrich_google_places(
    nom: str,
    lat: float,
    lon: float,
    timeout: float = 10.0,
    max_photos: int = 4,
    fetch_menu: bool = True,
) -> dict:
    """
    Récupère prix, note, contact, site, liens Maps, photos et menu via Google Places.

    Le menu est récupéré automatiquement depuis le site du restaurant (websiteUri),
    car l'API Places n'expose ni le contenu ni le lien de l'onglet « Menu » de Maps.
    """
    if not GOOGLE_PLACES_API_KEY:
        return {}

    url = "https://places.googleapis.com/v1/places:searchText"
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": GOOGLE_PLACES_API_KEY,
        "X-Goog-FieldMask": (
            "places.priceLevel,places.priceRange,places.rating,places.userRatingCount,"
            "places.websiteUri,places.nationalPhoneNumber,places.googleMapsLinks,places.photos"
        ),
    }
    body = {
        "textQuery": nom,
        "locationBias": {
            "circle": {"center": {"latitude": lat, "longitude": lon}, "radius": 500.0}
        },
        "maxResultCount": 1,
        "languageCode": "fr",
    }

    try:
        response = requests.post(url, headers=headers, json=body, timeout=timeout)
        response.raise_for_status()
        places = response.json().get("places", [])
        if not places:
            return {}
        place = places[0]
        prix = _format_price_range(place.get("priceRange")) or PRICE_LEVEL_LABELS.get(place.get("priceLevel"))

        photos = _get_photos_urls(place.get("photos", []), max_photos=max_photos)
        liens_maps = place.get("googleMapsLinks", {})
        site = place.get("websiteUri")

        menu_url = None
        if fetch_menu and site:
            menu_url = get_menu_from_website(site).get("menu_url")

        return {
            "prix": prix,
            "note": place.get("rating"),
            "nb_avis": place.get("userRatingCount"),
            "site": site,
            "menu": menu_url,
            "telephone": place.get("nationalPhoneNumber"),
            "google_maps": liens_maps.get("placeUri"),
            "google_maps_avis": liens_maps.get("reviewsUri"),
            "google_maps_photos": liens_maps.get("photosUri"),
            "photos": photos,
        }
    except Exception as e:
        print(f"Google Places indisponible pour '{nom}' : {type(e).__name__}: {e}")
        return {}


def get_restaurants_data(query: str, limit: int = 10) -> list[dict]:
    """
    Recherche GÉNÉRALE (sans type) : Geoapify autour du lieu + enrichissement Google.
    Renvoie une liste STRUCTURÉE (un dict par adresse), rendue ensuite de façon déterministe.

    Le centre de recherche privilégie le GPS réel de l'utilisateur (voir _resolve_coords) ;
    le géocodage du texte `query` n'est utilisé qu'en secours si aucune position GPS
    n'a été partagée pour cette requête.
    """
    coords = _resolve_coords(query)
    if coords is None:
        return []

    lat, lon = coords

    restos = []
    for radius in [1000, 2000, 5000]:
        restos = search_restaurants(lat, lon, radius=radius)
        if restos:
            break

    resultats = []
    for r in restos[:limit]:
        infos = enrich_google_places(r["nom"], r["lat"], r["lon"])
        resultats.append({
            "nom": r["nom"],
            "type": r["type"],
            "adresse": r["adresse"],
            "prix": infos.get("prix"),
            "note": infos.get("note"),
            "nb_avis": infos.get("nb_avis"),
            "telephone": infos.get("telephone"),
            "site": infos.get("site"),
            "menu": infos.get("menu"),
            "google_maps": infos.get("google_maps"),
            "photos": infos.get("photos", []),
        })
    return resultats


def get_restaurants_data_text(
    text_query: str,
    limit: int = 10,
    lat: float | None = None,
    lon: float | None = None,
    bias_radius: float = TEXT_SEARCH_BIAS_RADIUS,
) -> list[dict]:
    """
    Recherche par TEXTE LIBRE via Google Places Text Search.
    Gère le type / la cuisine : 'café japonais', 'coffee shop', 'restaurant italien',
    'brunch', 'pizzeria', 'salon de thé', 'asiatique', etc.

    Si lat/lon sont fournis (position réelle de l'utilisateur, GPS ou lieu géocodé),
    on ajoute un locationBias : le texte seul (« asiatique Paris ») peut sinon renvoyer
    des résultats dispersés dans toute la ville plutôt qu'à proximité effective.

    Une seule requête renvoie déjà prix, note, site, photos. Renvoie la même
    structure que get_restaurants_data.
    """
    if not GOOGLE_PLACES_API_KEY or not text_query:
        return []

    url = "https://places.googleapis.com/v1/places:searchText"
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": GOOGLE_PLACES_API_KEY,
        "X-Goog-FieldMask": (
            "places.displayName,places.formattedAddress,places.primaryType,"
            "places.priceLevel,places.priceRange,places.rating,places.userRatingCount,"
            "places.websiteUri,places.nationalPhoneNumber,places.googleMapsLinks,places.photos"
        ),
    }
    body = {
        "textQuery": text_query,
        "maxResultCount": max(1, min(limit, 20)),
        "languageCode": "fr",
    }
    if lat is not None and lon is not None:
        body["locationBias"] = {
            "circle": {"center": {"latitude": lat, "longitude": lon}, "radius": bias_radius}
        }

    try:
        response = requests.post(url, headers=headers, json=body, timeout=10)
        response.raise_for_status()
        places = response.json().get("places", [])
    except Exception as e:
        print(f"Google Text Search indisponible pour '{text_query}' : {type(e).__name__}: {e}")
        return []

    resultats = []
    for place in places[:limit]:
        nom = (place.get("displayName") or {}).get("text")
        if not nom:
            continue

        primary = (place.get("primaryType") or "").lower()
        type_lieu = "Café" if ("cafe" in primary or "coffee" in primary) else "Restaurant"

        prix = _format_price_range(place.get("priceRange")) or PRICE_LEVEL_LABELS.get(place.get("priceLevel"))
        photos = _get_photos_urls(place.get("photos", []))
        liens_maps = place.get("googleMapsLinks", {})
        site = place.get("websiteUri")
        menu_url = get_menu_from_website(site).get("menu_url") if site else None

        resultats.append({
            "nom": nom,
            "type": type_lieu,
            "adresse": place.get("formattedAddress", "Adresse non disponible"),
            "prix": prix,
            "note": place.get("rating"),
            "nb_avis": place.get("userRatingCount"),
            "telephone": place.get("nationalPhoneNumber"),
            "site": site,
            "menu": menu_url,
            "google_maps": liens_maps.get("placeUri"),
            "photos": photos,
        })
    return resultats


def format_restaurants_markdown(query: str, data: list[dict]) -> str:
    """
    Met en forme la liste structurée en cartes markdown : photos en images,
    menu et site en liens. Rendu déterministe (jamais abrégé par le LLM).
    """
    if not data:
        return ""

    lignes = [f"### Restaurants & cafés près de {query}", ""]
    for idx, r in enumerate(data, start=1):
        meta = [r["type"]]
        if r.get("prix"):
            meta.append(r["prix"])
        if r.get("note"):
            meta.append(f"{r['note']}/5 ({r.get('nb_avis', 0)} avis)")
        lignes.append(f"**{idx}. {r['nom']}** — {' · '.join(meta)}")
        lignes.append(f"{r['adresse']}")

        if r.get("telephone"):
            lignes.append(f"Tél : {r['telephone']}")

        liens = []
        if r.get("site"):
            liens.append(f"[Site]({r['site']})")
        if r.get("menu"):
            liens.append(f"[Menu]({r['menu']})")
        else:
            liens.append("Menu : voir le site")
        if r.get("google_maps"):
            liens.append(f"[Google Maps]({r['google_maps']})")
        if liens:
            lignes.append(" · ".join(liens))

        photos = r.get("photos", [])
        if photos:
            lignes.append(" ".join(f"![{r['nom']}]({p})" for p in photos))

        lignes.append("")

    return "\n".join(lignes).strip()


def get_restaurants_geoapify(query: str, count: int = 10) -> str:
    """Version markdown directe pour la recherche générale (Geoapify)."""
    data = get_restaurants_data(query, limit=count)
    if not data:
        return f"Aucun restaurant trouvé près de '{query}' via Geoapify."
    return format_restaurants_markdown(query, data)


def _search_by_keyword(query: str, keyword: str, count: int, coords: tuple[float, float] | None) -> list[dict]:
    """
    Essaie plusieurs formulations de la requête textuelle pour maximiser les chances
    de trouver le type/la cuisine demandé, en biaisant sur la position réelle si connue.
    """
    lat, lon = coords if coords else (None, None)
    candidats = [
        f"restaurant {keyword} {query}".strip(),
        f"{keyword} {query}".strip(),
        f"{keyword} près de {query}".strip(),
    ]
    seen = set()
    for candidate in candidats:
        if candidate in seen:
            continue
        seen.add(candidate)
        data = get_restaurants_data_text(candidate, limit=count, lat=lat, lon=lon)
        if data:
            return data
    return []


def get_restaurants(query: str, count: int = 10, keyword: str = "") -> str:
    """
    Recherche des restaurants, cafés, coffee shops et salons de thé près d'un lieu.
    À utiliser pour TOUTE demande de lieu où manger ou boire : restaurant, café,
    café shop / coffee shop, salon de thé, brunch, bar, ainsi que les cuisines
    (japonais, italien, libanais, asiatique, végétarien...).

    'query'   = lieu : ville, quartier, arrondissement (« Paris 12 »), adresse, rue,
                monument / POI (« Opéra Paris »), nom d'hôtel ou texte libre.
    'count'   = nombre de résultats voulu (borné entre 1 et 10).
    'keyword' = type ou cuisine recherché quand l'utilisateur le précise
                (ex : 'café japonais', 'coffee shop', 'restaurant italien', 'asiatique',
                'brunch', 'pizzeria', 'salon de thé'). Laisser vide pour une recherche générale.

    Stratégie : si 'keyword' est fourni → Google Places Text Search biaisé sur la
    position réelle du lieu ; sinon → Geoapify autour du lieu.

    Le centrage géographique privilégie systématiquement le GPS réel de l'utilisateur
    (contextvar, fixé par la route /chat depuis request.location) plutôt que le
    géocodage du texte `query` : celui-ci peut être imprécis si le LLM a recopié une
    mention de lieu moins précise que celle tapée par l'utilisateur (voir _resolve_coords).

    IMPORTANT : si une cuisine/type précis est demandé et qu'aucun résultat ne
    correspond, on ne bascule JAMAIS vers une liste générique non filtrée (ça
    induirait l'utilisateur en erreur en lui montrant des lieux hors sujet, comme
    un café ou une pizzeria affichés en réponse à une demande "asiatique").
    """
    count = max(1, min(count, 10))  # borne de sécurité

    primary_result = ""
    keyword_no_match = False

    try:
        if keyword:
            coords = _resolve_coords(query)
            data = _search_by_keyword(query, keyword, count, coords)
            primary_result = format_restaurants_markdown(query, data) if data else ""
            keyword_no_match = not data
        else:
            primary_result = get_restaurants_geoapify(query, count)
    except Exception as e:
        print(f"Recherche restaurants indisponible : {e}")
        primary_result = ""

    primary_ok = (
        primary_result
        and "Aucun restaurant" not in primary_result
        and "Impossible" not in primary_result
    )

    rag_advice = ""
    try:
        rag_result = search_rag(query, "restaurants gastronomie cuisine où manger spécialités locales")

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

    if primary_ok:
        response = primary_result
        if rag_advice:
            response += f"\n\n**Conseils gastronomie (Wikivoyage) :**\n{rag_advice}"
        return response

    elif keyword_no_match:
        # Un type/cuisine précis a été demandé et rien ne correspond : on le dit
        # honnêtement plutôt que d'afficher des résultats génériques hors sujet.
        message = f"Désolé, je n'ai trouvé aucun restaurant « {keyword} » près de {query} pour le moment."
        if rag_advice:
            message += f"\n\n**Conseils gastronomie (Wikivoyage) :**\n{rag_advice}"
        else:
            message += " Je te conseille de consulter TheFork, Google Maps ou TripAdvisor."
        return message

    elif rag_advice:
        return (
            f"Conseils gastronomie pour {query} (Wikivoyage) :\n\n"
            f"{rag_advice}\n\n"
            "Pour des restaurants précis avec avis et réservation, consultez TheFork, Google Maps ou TripAdvisor."
        )

    else:
        return (
            f"Désolé, je n'ai pas pu récupérer d'informations sur les restaurants près de {query} actuellement. "
            "Je te conseille de consulter TheFork, Google Maps ou TripAdvisor."
        )
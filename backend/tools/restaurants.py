import os
import requests
from dotenv import load_dotenv

from tools.rag import search_rag
from tools.hotels import geocode_city  # on réutilise le géocodage Geoapify (pas de duplication)

load_dotenv()

GEOAPIFY_API_KEY = os.environ["GEOAPIFY_API_KEY"]


def search_restaurants(lat: float, lon: float, limit: int = 10, radius: int = 15000):
    """Recherche des restaurants et cafés autour d'une position."""
    url = "https://api.geoapify.com/v2/places"
    params = {
        "categories": "catering.restaurant,catering.cafe",
        "filter": f"circle:{lon},{lat},{radius}",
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

            # Ignorer les résultats sans nom
            if not nom:
                continue

            adresse = props.get("formatted", "Adresse non disponible")

            # Café ou restaurant ?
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


def get_restaurants_geoapify(city: str) -> str:
    """Récupère les restaurants via Geoapify avec fallback progressif."""
    coords = geocode_city(city)
    if coords is None:
        return f"Impossible de localiser '{city}'."

    lat, lon = coords

    # Essayer avec un rayon croissant
    for radius in [5000, 10000, 20000]:
        restos = search_restaurants(lat, lon, radius=radius)
        if restos:
            break

    if not restos:
        return f"Aucun restaurant trouvé pour '{city}' via Geoapify."

    lignes = [f"Restaurants & cafés à {city} (via Geoapify) :"]
    for r in restos[:10]:
        lignes.append(f"  • {r['nom']} ({r['type']})")
        lignes.append(f"    {r['adresse']}")

    return "\n".join(lignes)


def get_restaurants(city: str) -> str:
    """
    Récupère des informations sur les restaurants et cafés d'une ville.
    Stratégie : Geoapify (API) → Wikivoyage (RAG) → Message générique
    """
    geoapify_result = ""
    try:
        geoapify_result = get_restaurants_geoapify(city)
    except Exception as e:
        print(f"Geoapify indisponible : {e}")
        geoapify_result = ""

    geoapify_ok = (
        geoapify_result
        and "Aucun restaurant" not in geoapify_result
        and "Impossible" not in geoapify_result
    )

    rag_advice = ""
    try:
        rag_result = search_rag(city, "restaurants gastronomie cuisine où manger spécialités locales")

        if isinstance(rag_result, dict) and "documents" in rag_result:
            docs = rag_result["documents"][0][:3]  # Top 3 chunks
            rag_advice = "\n\n".join(docs)[:1000]
        elif isinstance(rag_result, list):
            rag_advice = "\n\n".join(rag_result[:3])[:1000]
        else:
            rag_advice = str(rag_result)[:1000]

    except Exception as e:
        print(f"RAG indisponible : {e}")
        rag_advice = ""

    if geoapify_ok:
        response = geoapify_result
        if rag_advice:
            response += f"\n\nConseils gastronomie (Wikivoyage) :\n{rag_advice}"
        response += (
            "\n\nIMPORTANT : Les prix et menus ne sont pas disponibles via cette API. "
            "Pour les avis, horaires et réservations, consultez TheFork, Google Maps ou TripAdvisor."
        )
        return response

    elif rag_advice:
        return (
            f"Conseils gastronomie pour {city} (Wikivoyage) :\n\n"
            f"{rag_advice}\n\n"
            "Pour des restaurants précis avec avis et réservation, consultez TheFork, Google Maps ou TripAdvisor."
        )

    else:
        return (
            f"Désolé, je n'ai pas pu récupérer d'informations sur les restaurants de {city} actuellement. "
            "Je te conseille de consulter TheFork, Google Maps ou TripAdvisor."
        )
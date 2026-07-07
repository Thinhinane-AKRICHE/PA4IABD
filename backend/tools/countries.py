import requests
from typing import Dict, Any, List, Optional

from tools.photos import get_place_photos

_COUNTRIES_CACHE: Dict[str, Dict[str, Any]] = {}

ARTICLES = ["l'", "l’", "le ", "la ", "les ", "the "]


def _clean_country_name(name: str) -> str:
    """Enlève les articles en tête : "l'Italie" -> "Italie", "le Japon" -> "Japon"."""
    n = (name or "").strip()
    low = n.lower()
    for art in ARTICLES:
        if low.startswith(art):
            return n[len(art):].strip()
    return n


def _fetch_country(country_name: str) -> Optional[list]:
    """
    Cherche un pays via RestCountries :
    1) /name        → noms anglais ou natifs (ex: "Brazil", "Japan")
    2) /translation → noms traduits, dont le FRANÇAIS (ex: "Brésil", "Japon", "Égypte")
    Retourne la liste JSON des résultats, ou None si rien trouvé.
    """
    try:
        r = requests.get(
            f"https://restcountries.com/v3.1/name/{country_name}",
            params={"fullText": "false"},
            timeout=8,
        )
        if r.status_code == 200 and r.json():
            return r.json()
    except requests.RequestException:
        pass

    try:
        r2 = requests.get(
            f"https://restcountries.com/v3.1/translation/{country_name}",
            timeout=8,
        )
        if r2.status_code == 200 and r2.json():
            return r2.json()
    except requests.RequestException:
        pass

    return None


def get_country_info(country_name: str) -> Dict[str, Any]:
    clean_name = _clean_country_name(country_name)
    cache_key = clean_name.lower().strip()
    if cache_key in _COUNTRIES_CACHE:
        return _COUNTRIES_CACHE[cache_key]

    try:
        data = _fetch_country(clean_name)

        if not data:
            return {"error": f"Pays '{country_name}' non trouvé."}

        country = data[0]

        name_fr = country.get("translations", {}).get("fra", {}).get("common", "")
        if not name_fr:
            name_fr = country.get("name", {}).get("common", clean_name)
        name_en = country.get("name", {}).get("common", "")

        capital_list = country.get("capital", [])
        capital = capital_list[0] if capital_list else "Non renseignée"

        continents = country.get("continents", [])
        continent = continents[0] if continents else "Non renseigné"

        languages_dict = country.get("languages", {})
        languages = list(languages_dict.values()) or ["Non renseignée"]

        currencies_dict = country.get("currencies", {})
        currencies = []
        for code, info in currencies_dict.items():
            name = info.get("name", code)
            symbol = info.get("symbol", "")
            currencies.append(f"{name} ({code}){' ' + symbol if symbol else ''}")
        currency = currencies[0] if currencies else "Non renseignée"

        timezones = country.get("timezones", [])
        timezone = ", ".join(timezones[:3]) if timezones else "Non renseigné"

        # Drapeau officiel (donnée réelle RestCountries, aucun appel supplémentaire)
        flags = country.get("flags", {})
        flag_photo = flags.get("png") or flags.get("svg") or ""

        # Photos réelles de la capitale via Google Places (best-effort, jamais bloquant)
        capital_photos: List[str] = []
        if capital and capital != "Non renseignée":
            try:
                capital_photos = get_place_photos(f"{capital} {name_en}", max_photos=3)
            except Exception as e:
                print(f"Photos capitale indisponibles pour '{capital}' : {e}")
                capital_photos = []

        result = {
            "name_fr": name_fr,
            "name_en": name_en,
            "capital": capital,
            "continent": continent,
            "region": country.get("region", ""),
            "subregion": country.get("subregion", ""),
            "languages": languages,
            "currency": currency,
            "timezone": timezone,
            "population": country.get("population", 0),
            "flag": country.get("flag", ""),
            "flag_photo": flag_photo,
            "capital_photos": capital_photos,
            "country_code": country.get("cca3", ""),
            "area_km2": country.get("area", 0),
            "borders": country.get("borders", []),
            "maps_google": country.get("maps", {}).get("googleMaps", ""),
        }

        _COUNTRIES_CACHE[cache_key] = result
        return result

    except requests.Timeout:
        return {"error": "L'API RestCountries met trop de temps à répondre."}
    except requests.ConnectionError:
        return {"error": "Impossible de joindre l'API RestCountries."}
    except Exception as e:
        return {"error": f"Erreur inattendue : {str(e)}"}


def search_country_by_city(city: str) -> Optional[str]:
    """(Non utilisée par l'agent.) Stub sûr, conservé pour compatibilité d'import."""
    return None


def get_all_countries() -> List[Dict[str, str]]:
    try:
        response = requests.get(
            "https://restcountries.com/v3.1/all",
            params={"fields": "name,translations,flag,cca3"},
            timeout=10,
        )
        response.raise_for_status()
        data = response.json()

        countries = []
        for country in data:
            name_fr = country.get("translations", {}).get("fra", {}).get("common", "")
            if not name_fr:
                name_fr = country.get("name", {}).get("common", "")

            countries.append({
                "name_fr": name_fr,
                "name_en": country.get("name", {}).get("common", ""),
                "flag": country.get("flag", ""),
                "code": country.get("cca3", ""),
            })

        countries.sort(key=lambda x: x["name_fr"])
        return countries
    except Exception as e:
        return [{"error": f"Impossible de récupérer la liste des pays : {str(e)}"}]
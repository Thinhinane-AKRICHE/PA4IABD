import os
import requests
from typing import Dict, Any, List, Optional

from tools.photos import get_place_photos

_COUNTRIES_CACHE: Dict[str, Dict[str, Any]] = {}

ARTICLES = ["l'", "l’", "le ", "la ", "les ", "the "]

# ---------------------------------------------------------------------------
# MIGRATION RestCountries v3.1 -> v5 (juillet 2026)
#
# Pourquoi : la v3.1 a ete depreciee. Elle repond encore HTTP 200, mais le
# corps de la reponse est un message d'erreur ({"success": false, ...}) au lieu
# des donnees. L'ancien code testait uniquement le code HTTP, il se faisait
# donc piéger. Leçon : un 200 OK ne garantit pas que la requete a reussi.
#
# Ce qui change en v5 :
#   - hote           : api.restcountries.com (et non plus restcountries.com)
#   - authentication : cle API obligatoire (header Authorization: Bearer ...)
#   - quota          : 500 requetes / mois sur le plan gratuit -> le cache en
#                      memoire ci-dessous devient essentiel
#   - reponse        : {"data": {"objects": [ {...} ], "meta": {...}}}
#                      au lieu d'une simple liste [ {...} ]
#   - recherche      : ?q=<nom> comprend le francais ("Japon" -> Japan), ce qui
#                      remplace l'ancien double appel /name puis /translation
#   - champs         : name->names, capital->capitals, flag->objet,
#                      area->objet, maps->links, languages/currencies->listes
#
# L'INTERFACE PUBLIQUE EST INCHANGEE : get_country_info() retourne exactement
# les memes cles qu'avant, donc agent.py n'a pas besoin d'etre modifie.
# (Principe d'encapsulation : on change le moteur, pas le tableau de bord.)
# ---------------------------------------------------------------------------

_API_BASE = "https://api.restcountries.com/countries/v5"


def _api_key() -> Optional[str]:
    """Lit la cle depuis l'environnement (.env). Jamais en dur dans le code."""
    return os.environ.get("RESTCOUNTRIES_API_KEY")


def _clean_country_name(name: str) -> str:
    """Enleve les articles en tete : "l'Italie" -> "Italie", "le Japon" -> "Japon"."""
    n = (name or "").strip()
    low = n.lower()
    for art in ARTICLES:
        if low.startswith(art):
            return n[len(art):].strip()
    return n


def _fetch_country(country_name: str) -> Optional[dict]:
    """
    Cherche un pays via RestCountries v5, recherche libre (?q=).
    Le parametre q accepte le francais, l'anglais et les noms natifs.

    Retourne le premier objet pays trouve, ou None.
    """
    key = _api_key()
    if not key:
        return None

    try:
        r = requests.get(
            _API_BASE,
            headers={"Authorization": f"Bearer {key}"},
            params={"q": country_name},
            timeout=8,
        )
        if r.status_code != 200:
            return None

        payload = r.json()

        # Validation du CONTENU, pas seulement du code HTTP.
        # C'est precisement ce qui manquait dans la version v3.1.
        if "errors" in payload:
            return None

        objects = payload.get("data", {}).get("objects", [])
        if not objects:
            return None

        return objects[0]

    except (requests.RequestException, ValueError):
        return None


def _extract_borders(raw: Any) -> List[str]:
    """
    borders est vide pour les iles (ex: Japon), sa forme exacte n'a pas pu etre
    observee. On accepte donc les deux formes plausibles : liste de codes
    ("FRA") ou liste d'objets ({"alpha_3": "FRA"}).
    """
    if not isinstance(raw, list):
        return []
    out: List[str] = []
    for b in raw:
        if isinstance(b, str):
            out.append(b)
        elif isinstance(b, dict):
            code = b.get("alpha_3") or b.get("code") or b.get("name")
            if code:
                out.append(str(code))
    return out


def get_country_info(country_name: str) -> Dict[str, Any]:
    clean_name = _clean_country_name(country_name)
    cache_key = clean_name.lower().strip()
    if cache_key in _COUNTRIES_CACHE:
        return _COUNTRIES_CACHE[cache_key]

    if not _api_key():
        return {"error": "Cle RESTCOUNTRIES_API_KEY absente du .env."}

    try:
        country = _fetch_country(clean_name)

        if not country:
            return {"error": f"Pays '{country_name}' non trouve."}

        # --- Noms : names.common / names.translations.fra.common -------------
        names = country.get("names", {})
        name_en = names.get("common", "")
        name_fr = (
            names.get("translations", {})
            .get("fra", {})
            .get("common", "")
        ) or name_en or clean_name

        # --- Capitale : capitals est une liste d'objets {name, coordinates} --
        capitals = country.get("capitals", [])
        capital = "Non renseignee"
        if capitals and isinstance(capitals[0], dict):
            capital = capitals[0].get("name", "Non renseignee")

        # --- Continent -------------------------------------------------------
        continents = country.get("continents", [])
        continent = continents[0] if continents else "Non renseigne"

        # --- Langues : liste d'objets [{name, iso639_1, ...}] ----------------
        languages = [
            lang.get("name", "")
            for lang in country.get("languages", [])
            if isinstance(lang, dict) and lang.get("name")
        ] or ["Non renseignee"]

        # --- Monnaies : liste d'objets [{code, name, symbol}] ----------------
        currencies: List[str] = []
        for cur in country.get("currencies", []):
            if not isinstance(cur, dict):
                continue
            code = cur.get("code", "")
            name = cur.get("name", code)
            symbol = cur.get("symbol", "")
            currencies.append(f"{name} ({code}){' ' + symbol if symbol else ''}")
        currency = currencies[0] if currencies else "Non renseignee"

        # --- Fuseaux horaires : inchange (liste de chaines) ------------------
        timezones = country.get("timezones", [])
        timezone = ", ".join(timezones[:3]) if timezones else "Non renseigne"

        # --- Drapeau : desormais un OBJET, plus une simple chaine ------------
        flag_obj = country.get("flag", {})
        flag_emoji = flag_obj.get("emoji", "") if isinstance(flag_obj, dict) else ""
        flag_photo = ""
        if isinstance(flag_obj, dict):
            flag_photo = flag_obj.get("url_png") or flag_obj.get("url_svg") or ""

        # --- Superficie : desormais un OBJET {kilometers, miles} -------------
        # agent.py fait un formatage numerique (:,) -> on renvoie bien un nombre.
        area_obj = country.get("area", {})
        if isinstance(area_obj, dict):
            area_km2 = area_obj.get("kilometers", 0) or 0
        else:
            area_km2 = area_obj or 0

        # --- Code ISO : codes.alpha_3 (ex-cca3) ------------------------------
        country_code = country.get("codes", {}).get("alpha_3", "")

        # --- Google Maps : links.google_maps (ex-maps.googleMaps) ------------
        maps_google = country.get("links", {}).get("google_maps", "")

        # --- Photos reelles de la capitale (best-effort, jamais bloquant) ----
        capital_photos: List[str] = []
        if capital and capital != "Non renseignee":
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
            "population": country.get("population", 0) or 0,
            "flag": flag_emoji,
            "flag_photo": flag_photo,
            "capital_photos": capital_photos,
            "country_code": country_code,
            "area_km2": area_km2,
            "borders": _extract_borders(country.get("borders")),
            "maps_google": maps_google,
        }

        _COUNTRIES_CACHE[cache_key] = result
        return result

    except requests.Timeout:
        return {"error": "L'API RestCountries met trop de temps a repondre."}
    except requests.ConnectionError:
        return {"error": "Impossible de joindre l'API RestCountries."}
    except Exception as e:
        return {"error": f"Erreur inattendue : {str(e)}"}


def search_country_by_city(city: str) -> Optional[str]:
    """(Non utilisee par l'agent.) Stub sur, conserve pour compatibilite d'import."""
    return None


def get_all_countries() -> List[Dict[str, str]]:
    """
    Liste de tous les pays.

    ATTENTION QUOTA : le plan gratuit v5 limite a 100 resultats par requete et
    500 requetes par mois. Recuperer ~250 pays coute donc 3 appels. A n'utiliser
    que si necessaire (cette fonction n'est pas appelee par l'agent).
    """
    key = _api_key()
    if not key:
        return [{"error": "Cle RESTCOUNTRIES_API_KEY absente du .env."}]

    countries: List[Dict[str, str]] = []
    offset = 0
    limit = 100

    try:
        while True:
            response = requests.get(
                _API_BASE,
                headers={"Authorization": f"Bearer {key}"},
                params={
                    "response_fields": "names,flag,codes",
                    "limit": limit,
                    "offset": offset,
                },
                timeout=10,
            )
            response.raise_for_status()
            payload = response.json()

            if "errors" in payload:
                return [{"error": "Reponse d'erreur de l'API RestCountries."}]

            data = payload.get("data", {})
            objects = data.get("objects", [])
            if not objects:
                break

            for country in objects:
                names = country.get("names", {})
                name_en = names.get("common", "")
                name_fr = (
                    names.get("translations", {}).get("fra", {}).get("common", "")
                ) or name_en

                flag_obj = country.get("flag", {})
                emoji = flag_obj.get("emoji", "") if isinstance(flag_obj, dict) else ""

                countries.append({
                    "name_fr": name_fr,
                    "name_en": name_en,
                    "flag": emoji,
                    "code": country.get("codes", {}).get("alpha_3", ""),
                })

            total = data.get("meta", {}).get("total", 0)
            offset += limit
            if offset >= total:
                break

        countries.sort(key=lambda x: x["name_fr"])
        return countries

    except Exception as e:
        return [{"error": f"Impossible de recuperer la liste des pays : {str(e)}"}]
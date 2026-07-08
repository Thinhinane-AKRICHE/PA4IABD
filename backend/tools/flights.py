"""
flights.py — Prix de vols RÉELS via SerpApi (moteur Google Flights).

- Vrais tarifs Google Flights (price, compagnie, escales, durée).
- Conversion ville → code IATA (table des grandes villes + repli autocomplete).
- Gestion du MOIS / de la période / de la date exacte demandée
  (ex: "septembre", "juillet 2026", "12 juillet 2026").
- Prend en compte une VRAIE date de retour donnée par l'utilisateur (return_month),
  ou un ALLER SIMPLE explicite (one_way=True) — plus de +7 jours codé en dur.
- Dates par défaut si non précisées (départ +30 j, retour +7 j après le départ).
- Résultat formaté en TABLEAU MARKDOWN (jusqu'à 5 options), lisible dans le chat.
- Si aucun vol trouvé / quota épuisé / erreur → message honnête (PAS d'estimation).

Pré-requis : variable d'environnement SERPAPI_API_KEY dans backend/.env
"""

import os
import re
import requests
from datetime import date, timedelta
from dotenv import load_dotenv

load_dotenv()

SERPAPI_API_KEY = os.environ.get("SERPAPI_API_KEY", "")

SERPAPI_URL = "https://serpapi.com/search"

# Nombre d'options affichées dans le tableau (les moins chères en premier)
MAX_RESULTS = 5


# Table des grandes villes → code IATA (aéroport principal)
CITY_IATA = {
    "paris": "CDG", "londres": "LHR", "london": "LHR", "new york": "JFK",
    "tokyo": "HND", "madrid": "MAD", "barcelone": "BCN", "barcelona": "BCN",
    "rome": "FCO", "milan": "MXP", "venise": "VCE", "venice": "VCE",
    "berlin": "BER", "amsterdam": "AMS", "lisbonne": "LIS", "lisbon": "LIS",
    "porto": "OPO", "bruxelles": "BRU", "brussels": "BRU", "genève": "GVA",
    "geneve": "GVA", "zurich": "ZRH", "vienne": "VIE", "vienna": "VIE",
    "prague": "PRG", "athènes": "ATH", "athenes": "ATH", "istanbul": "IST",
    "dubaï": "DXB", "dubai": "DXB", "le caire": "CAI", "caire": "CAI",
    "cairo": "CAI", "casablanca": "CMN", "marrakech": "RAK", "tunis": "TUN",
    "alger": "ALG", "algiers": "ALG", "oran": "ORN", "constantine": "CZL",
    "annaba": "AAE", "montréal": "YUL", "montreal": "YUL", "toronto": "YYZ",
    "los angeles": "LAX", "san francisco": "SFO", "miami": "MIA",
    "chicago": "ORD", "bangkok": "BKK", "singapour": "SIN", "singapore": "SIN",
    "bali": "DPS", "denpasar": "DPS", "sydney": "SYD", "dakar": "DSS",
    "abidjan": "ABJ", "beyrouth": "BEY", "beirut": "BEY", "doha": "DOH",
    "moscou": "SVO", "moscow": "SVO", "pékin": "PEK", "pekin": "PEK",
    "beijing": "PEK", "shanghai": "PVG", "hong kong": "HKG", "séoul": "ICN",
    "seoul": "ICN", "delhi": "DEL", "mumbai": "BOM", "são paulo": "GRU",
    "sao paulo": "GRU", "rio de janeiro": "GIG", "rio": "GIG",
    "buenos aires": "EZE", "mexico": "MEX", "lyon": "LYS", "marseille": "MRS",
    "nice": "NCE", "toulouse": "TLS", "bordeaux": "BOD", "nantes": "NTE",
    "strasbourg": "SXB", "séville": "SVQ", "seville": "SVQ", "malaga": "AGP",
    "valencia": "VLC", "naples": "NAP", "florence": "FLR", "munich": "MUC",
    "francfort": "FRA", "frankfurt": "FRA", "hambourg": "HAM", "hamburg": "HAM",
    "dublin": "DUB", "édimbourg": "EDI", "edimbourg": "EDI", "manchester": "MAN",
    "copenhague": "CPH", "stockholm": "ARN", "oslo": "OSL", "helsinki": "HEL",
    "varsovie": "WAW", "budapest": "BUD", "bucarest": "OTP",
}

# Mois français (avec / sans accent) → numéro
MONTHS_FR = {
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4,
    "mai": 5, "juin": 6, "juillet": 7, "août": 8, "aout": 8,
    "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12, "decembre": 12,
}
_MONTH_NAMES_PATTERN = "|".join(MONTHS_FR.keys())


def _iata_from_autocomplete(city: str):
    """Repli : résout une ville en code IATA via l'autocomplete public Travelpayouts (sans token)."""
    try:
        r = requests.get(
            "https://autocomplete.travelpayouts.com/places2",
            params={"term": city, "locale": "en", "types[]": "city"},
            timeout=8,
        )
        if r.status_code == 200:
            for item in r.json():
                code = item.get("code")
                if code:
                    return code
    except Exception:
        pass
    return None


def _resolve_iata(name: str):
    """Ville (ou code) → code IATA. Retourne None si introuvable."""
    n = (name or "").strip()
    if not n:
        return None
    # déjà un code IATA (ex: "CDG")
    if len(n) == 3 and n.isalpha() and n.isupper():
        return n
    key = n.lower()
    if key in CITY_IATA:
        return CITY_IATA[key]
    return _iata_from_autocomplete(n)


def _resolve_date(period: str, fallback_days: int = 30) -> str:
    """
    Convertit une période ou une date en date exacte (YYYY-MM-DD).
    Accepte, du plus précis au moins précis :
      - "" → aujourd'hui + fallback_days
      - "2026-07-12" (déjà exact)
      - "2026-07" (→ le 15 du mois)
      - "12 juillet 2026" / "12 juillet" (jour + mois nommé, avec ou sans année)
      - "juillet 2026" / "juillet" (mois nommé seul → le 15 du mois)
    """
    p = (period or "").strip().lower()
    if not p:
        return (date.today() + timedelta(days=fallback_days)).isoformat()

    # Format exact YYYY-MM-DD
    if re.match(r"^\d{4}-\d{2}-\d{2}$", p):
        return p

    # Format YYYY-MM
    m = re.match(r"^(\d{4})-(\d{1,2})$", p)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), 15).isoformat()
        except ValueError:
            pass

    # Jour + mois nommé (+ année éventuelle), ex: "12 juillet 2026", "1er juillet"
    day_month_match = re.search(
        rf"(\d{{1,2}})\s*(?:er)?\s+({_MONTH_NAMES_PATTERN})\s*(20\d{{2}})?", p
    )
    if day_month_match:
        day = int(day_month_match.group(1))
        month_num = MONTHS_FR[day_month_match.group(2)]
        year_str = day_month_match.group(3)
        if year_str:
            year = int(year_str)
        else:
            today = date.today()
            year = today.year if month_num >= today.month else today.year + 1
        try:
            return date(year, month_num, day).isoformat()
        except ValueError:
            pass  # jour invalide pour ce mois (ex: 31 avril) → on retente sans le jour

    # Mois nommé seul (+ année éventuelle), jour par défaut = 15
    year = None
    ymatch = re.search(r"(20\d{2})", p)
    if ymatch:
        year = int(ymatch.group(1))
    for name, num in MONTHS_FR.items():
        if name in p:
            if year is None:
                today = date.today()
                # si le mois est déjà passé cette année, on vise l'an prochain
                year = today.year if num >= today.month else today.year + 1
            try:
                return date(year, num, 15).isoformat()
            except ValueError:
                break

    # Repli
    return (date.today() + timedelta(days=fallback_days)).isoformat()


def _resolve_outbound_date(period: str) -> str:
    """
    Alias de compatibilité : tools/budget.py importe cette fonction sous son
    ancien nom (avant le renommage en _resolve_date). Comportement identique,
    avec le fallback par défaut de 30 jours utilisé pour une date de départ.
    """
    return _resolve_date(period, fallback_days=30)


def _format_duration(minutes):
    """Minutes → 'Xh Ymin'."""
    try:
        minutes = int(minutes)
    except (TypeError, ValueError):
        return ""
    h, m = divmod(minutes, 60)
    if h and m:
        return f"{h}h{m:02d}"
    if h:
        return f"{h}h"
    return f"{m}min"


def _stops_label(count: int) -> str:
    if count == 0:
        return "Direct"
    return f"{count} escale" + ("s" if count > 1 else "")


def get_flights(
    origin: str,
    destination: str,
    month: str = "",
    return_month: str = "",
    one_way: bool = False,
) -> str:
    """
    Cherche des vols RÉELS via Google Flights (SerpApi) et renvoie un tableau
    Markdown des meilleures options.

    Args:
        origin: ville de départ
        destination: ville d'arrivée
        month: date/période de départ souhaitée (ex: "12 juillet 2026", "septembre")
        return_month: date/période de RETOUR si l'utilisateur l'a précisée
                      (ex: "26 juillet 2026"). Ignoré si one_way=True.
                      Si vide et one_way=False, la date de retour par défaut est
                      calculée à départ + 7 jours (pas la vraie préférence de
                      l'utilisateur — préférer toujours transmettre return_month
                      dès qu'elle est connue).
        one_way: True si l'utilisateur a explicitement demandé un aller simple
                 (pas de billet retour). False (défaut) = aller-retour.
    """
    if not SERPAPI_API_KEY:
        return ("Le service de prix de vols n'est pas configuré "
                "(clé SERPAPI_API_KEY manquante). Consulte Skyscanner ou Google Flights.")

    dep = _resolve_iata(origin)
    if not dep:
        return f"Je n'ai pas trouvé l'aéroport de départ pour '{origin}'. Précise une grande ville ou un code IATA (ex: CDG)."

    arr = _resolve_iata(destination)
    if not arr:
        return f"Je n'ai pas trouvé l'aéroport d'arrivée pour '{destination}'. Précise une grande ville ou un code IATA (ex: HND)."

    if dep == arr:
        return f"Le départ et l'arrivée correspondent au même aéroport ({dep})."

    outbound_date = _resolve_date(month, fallback_days=30)

    params = {
        "engine": "google_flights",
        "departure_id": dep,
        "arrival_id": arr,
        "outbound_date": outbound_date,
        "currency": "EUR",
        "hl": "fr",
        "api_key": SERPAPI_API_KEY,
    }

    return_date = None
    if one_way:
        params["type"] = "2"  # 2 = aller simple
    else:
        params["type"] = "1"  # 1 = aller-retour
        if return_month:
            return_date = _resolve_date(return_month, fallback_days=37)
            # Garde-fou : si la date de retour calculée tombe avant (ou le jour
            # même) le départ, ce n'est pas exploitable → repli sur +7 jours.
            if date.fromisoformat(return_date) <= date.fromisoformat(outbound_date):
                return_date = (date.fromisoformat(outbound_date) + timedelta(days=7)).isoformat()
        else:
            return_date = (date.fromisoformat(outbound_date) + timedelta(days=7)).isoformat()
        params["return_date"] = return_date

    try:
        r = requests.get(SERPAPI_URL, params=params, timeout=25)
        data = r.json()
    except Exception as e:
        return f"Erreur lors de la recherche de vols : {type(e).__name__}. Réessaie ou consulte Skyscanner."

    # SerpApi renvoie un champ "error" en cas de problème (quota, params, etc.)
    if isinstance(data, dict) and data.get("error"):
        return ("Je n'ai pas pu récupérer de vols pour cette route/ces dates "
                f"({data['error']}). Essaie d'autres dates, ou consulte Skyscanner / Google Flights.")

    flights = (data.get("best_flights") or []) + (data.get("other_flights") or [])
    if not flights:
        return (f"Aucun vol trouvé pour {origin} → {destination} autour du {outbound_date}. "
                "Essaie d'autres dates, ou consulte Skyscanner / Google Flights.")

    # Trier par prix croissant et garder les moins chers
    flights = [f for f in flights if f.get("price") is not None]
    flights.sort(key=lambda f: f["price"])
    top = flights[:MAX_RESULTS]

    trip_label = "Aller simple" if one_way else "Aller-retour"
    dates_label = (
        f"départ le {outbound_date}" if one_way
        else f"départ le {outbound_date}, retour le {return_date}"
    )

    lignes = [
        f"**Vols {origin} ({dep}) → {destination} ({arr})** — {trip_label}, {dates_label} "
        f"(prix réels Google Flights) :",
        "",
        "| Compagnie | Prix | Escales | Durée |",
        "|---|---|---|---|",
    ]

    for f in top:
        prix = f.get("price")
        segments = f.get("flights", [])
        airline = segments[0].get("airline", "Compagnie inconnue") if segments else "Compagnie inconnue"
        stops = max(len(segments) - 1, 0)
        duree = _format_duration(f.get("total_duration")) or "—"
        lignes.append(f"| {airline} | {prix} € | {_stops_label(stops)} | {duree} |")

    prix_type = "Prix aller simple" if one_way else "Prix aller-retour"
    lignes.append("")
    lignes.append(
        f"{prix_type} en classe éco, pour les dates indiquées. "
        "Les tarifs évoluent : pour réserver, consulte Google Flights ou Skyscanner."
    )
    return "\n".join(lignes)
"""
flights.py — Prix de vols RÉELS via SerpApi (moteur Google Flights).

- Vrais tarifs Google Flights (price, compagnie, escales, durée).
- Conversion ville → code IATA (table des grandes villes + repli autocomplete).
- Gestion du MOIS / de la période demandée (ex: "septembre", "juillet 2026").
- Dates par défaut si non précisées (départ +30 j, retour +7 j).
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


def _resolve_outbound_date(period: str) -> str:
    """
    Convertit une période en date de départ (YYYY-MM-DD), en visant le 15 du mois.
    Accepte : "" (→ +30 jours), "2026-09-15", "2026-09", "septembre", "septembre 2026".
    """
    p = (period or "").strip().lower()
    if not p:
        return (date.today() + timedelta(days=30)).isoformat()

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

    # Nom de mois (+ année éventuelle)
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
    return (date.today() + timedelta(days=30)).isoformat()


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


def get_flights(origin: str, destination: str, month: str = "") -> str:
    """
    Cherche des vols RÉELS (aller-retour) entre deux villes via Google Flights (SerpApi).
    `month` : mois/période souhaitée (ex: "septembre", "juillet 2026"). Vide → ~30 jours.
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

    outbound_date = _resolve_outbound_date(month)
    return_date = (date.fromisoformat(outbound_date) + timedelta(days=7)).isoformat()

    params = {
        "engine": "google_flights",
        "departure_id": dep,
        "arrival_id": arr,
        "outbound_date": outbound_date,
        "return_date": return_date,
        "currency": "EUR",
        "hl": "fr",
        "type": "1",  # 1 = aller-retour
        "api_key": SERPAPI_API_KEY,
    }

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

    # Trier par prix croissant et garder les 3 moins chers
    flights = [f for f in flights if f.get("price") is not None]
    flights.sort(key=lambda f: f["price"])
    top = flights[:3]

    lignes = [
        f"Vols {origin} ({dep}) → {destination} ({arr}) "
        f"— aller-retour, départ {outbound_date}, retour {return_date} "
        f"(prix réels Google Flights) :"
    ]
    for f in top:
        prix = f.get("price")
        segments = f.get("flights", [])
        airline = segments[0].get("airline", "Compagnie inconnue") if segments else "Compagnie inconnue"
        stops = max(len(segments) - 1, 0)
        stops_txt = "direct" if stops == 0 else (f"{stops} escale" + ("s" if stops > 1 else ""))
        duree = _format_duration(f.get("total_duration"))
        ligne = f"  • ~{prix} € — {airline} ({stops_txt}"
        if duree:
            ligne += f", {duree}"
        ligne += ")"
        lignes.append(ligne)

    lignes.append(
        "\nPrix aller-retour en classe éco, pour les dates indiquées. "
        "Les tarifs évoluent : pour réserver, consulte Google Flights ou Skyscanner."
    )
    return "\n".join(lignes)
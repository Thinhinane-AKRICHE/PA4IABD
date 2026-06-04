"""
budget.py — Estimation de budget de voyage (vrais prix + total calculé EN PYTHON).

- VOL : vrai prix (SerpApi Google Flights) → le moins cher.
- HÉBERGEMENT : vrai prix (SerpApi Google Hotels) → médiane des hôtels réels.
  Repli (si pas de résultat) : fourchette par catégorie, adaptée au coût du pays.
- VIE SUR PLACE (repas, activités, transport local) : estimation par catégorie,
  adaptée au coût du pays (facteur ville). Pas d'API gratuite fiable pour ça.

IMPORTANT : le TOTAL est calculé ICI (en Python), PAS par le LLM, pour éviter
toute erreur d'arithmétique. L'agent se contente de présenter les chiffres.
"""

import os
import requests
from datetime import date, timedelta
from dotenv import load_dotenv

from tools.flights import _resolve_iata, _resolve_outbound_date

load_dotenv()

SERPAPI_API_KEY = os.environ.get("SERPAPI_API_KEY", "")
SERPAPI_URL = "https://serpapi.com/search"


# ── Niveau de coût par ville (facteur appliqué aux fourchettes estimées) ──
CHEAP_CITIES = {
    "alger", "oran", "constantine", "annaba", "le caire", "caire", "tunis",
    "marrakech", "casablanca", "fès", "fes", "rabat", "tanger", "bangkok",
    "hanoi", "delhi", "mumbai", "bali", "denpasar", "istanbul", "dakar",
    "abidjan", "jakarta", "kuala lumpur", "phnom penh", "colombo",
}
EXPENSIVE_CITIES = {
    "tokyo", "londres", "london", "paris", "new york", "genève", "geneve",
    "zurich", "oslo", "copenhague", "reykjavik", "singapour", "singapore",
    "san francisco", "sydney", "dubaï", "dubai", "amsterdam", "stockholm",
    "helsinki",
}


def _cost_factor(city: str) -> float:
    c = (city or "").strip().lower()
    if c in CHEAP_CITIES:
        return 0.4
    if c in EXPENSIVE_CITIES:
        return 1.4
    return 1.0


# Fourchettes de base (avant facteur ville)
BASE_DAILY = {  # vie sur place, €/jour
    "éco": (25, 45), "eco": (25, 45), "économique": (25, 45),
    "moyen": (50, 90),
    "confort": (110, 180), "luxe": (110, 180),
}
BASE_NIGHT = {  # hébergement, €/nuit (repli si Google Hotels ne renvoie rien)
    "éco": (20, 50), "eco": (20, 50), "économique": (20, 50),
    "moyen": (60, 120),
    "confort": (150, 300), "luxe": (150, 300),
}

# Classe d'hôtel (étoiles) recherchée selon le style
HOTEL_CLASS = {
    "éco": "2", "eco": "2", "économique": "2",
    "moyen": "3",
    "confort": "4,5", "luxe": "4,5",
}


def _adjust(rng, factor):
    lo, hi = rng
    return round(lo * factor), round(hi * factor)


def _real_flight_price(origin: str, destination: str, month: str = ""):
    """Prix RÉEL du vol le moins cher (SerpApi Google Flights). Dict ou None."""
    if not SERPAPI_API_KEY or not (origin and origin.strip()):
        return None

    dep = _resolve_iata(origin)
    arr = _resolve_iata(destination)
    if not dep or not arr or dep == arr:
        return None

    outbound = _resolve_outbound_date(month)
    ret = (date.fromisoformat(outbound) + timedelta(days=7)).isoformat()

    params = {
        "engine": "google_flights",
        "departure_id": dep,
        "arrival_id": arr,
        "outbound_date": outbound,
        "return_date": ret,
        "currency": "EUR",
        "hl": "fr",
        "type": "1",
        "api_key": SERPAPI_API_KEY,
    }
    try:
        data = requests.get(SERPAPI_URL, params=params, timeout=25).json()
    except Exception:
        return None
    if not isinstance(data, dict) or data.get("error"):
        return None

    flights = (data.get("best_flights") or []) + (data.get("other_flights") or [])
    flights = [f for f in flights if isinstance(f.get("price"), (int, float))]
    if not flights:
        return None
    cheapest = min(flights, key=lambda f: f["price"])
    segs = cheapest.get("flights", [])
    airline = segs[0].get("airline", "Compagnie inconnue") if segs else "Compagnie inconnue"
    return {"price": int(round(cheapest["price"])), "airline": airline,
            "outbound": outbound, "return": ret}


def _real_hotel_price(city: str, check_in: str, check_out: str, style_key: str):
    """Prix RÉEL d'une nuit via SerpApi Google Hotels. Dict ou None."""
    if not SERPAPI_API_KEY:
        return None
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
    hc = HOTEL_CLASS.get(style_key)
    if hc:
        params["hotel_class"] = hc
    try:
        data = requests.get(SERPAPI_URL, params=params, timeout=25).json()
    except Exception:
        return None
    if not isinstance(data, dict) or data.get("error"):
        return None

    rates = []
    for p in (data.get("properties") or []):
        rpn = (p.get("rate_per_night") or {}).get("extracted_lowest")
        if isinstance(rpn, (int, float)) and rpn > 0:
            rates.append(rpn)
    if not rates:
        return None
    rates.sort()
    return {"median": round(rates[len(rates) // 2]),
            "low": round(rates[0]), "high": round(rates[-1]), "n": len(rates)}


def estimate_budget(destination: str, origin: str = "", days: int = 3,
                    style: str = "moyen", month: str = "") -> str:
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = 3
    if days < 1:
        days = 1
    nights = max(days - 1, 1)

    style_key = (style or "moyen").strip().lower()
    factor = _cost_factor(destination)

    check_in = _resolve_outbound_date(month)
    night_after = (date.fromisoformat(check_in) + timedelta(days=1)).isoformat()

    # ── 1) VOL (réel) ──
    flight = _real_flight_price(origin, destination, month) if (origin and origin.strip()) else None
    if flight:
        flight_total = flight["price"]
        flight_line = (f"~{flight_total} € aller-retour avec {flight['airline']} "
                       f"(départ {flight['outbound']}) — PRIX RÉEL")
    else:
        flight_total = None
        if origin and origin.strip():
            flight_line = "vol indisponible pour cette route/ces dates (à vérifier sur Google Flights)"
        else:
            flight_line = "VILLE DE DÉPART NON PRÉCISÉE — demande-la pour inclure le vol"

    # ── 2) HÉBERGEMENT (réel via Google Hotels, sinon repli adapté au pays) ──
    hotel = _real_hotel_price(destination, check_in, night_after, style_key)
    if hotel:
        nightly = hotel["median"]
        hotel_total = nightly * nights
        hotel_line = (f"~{nightly} €/nuit × {nights} nuits = {hotel_total} € "
                      f"(médiane de {hotel['n']} hôtels réels, Google Hotels) — PRIX RÉEL")
        hotel_real = True
    else:
        lo, hi = _adjust(BASE_NIGHT.get(style_key, BASE_NIGHT["moyen"]), factor)
        nightly = round((lo + hi) / 2)
        hotel_total = nightly * nights
        hotel_line = (f"~{nightly} €/nuit × {nights} nuits = {hotel_total} € "
                      f"(estimation, repli adapté au pays ×{factor}) — ESTIMÉ")
        hotel_real = False

    # ── 3) VIE SUR PLACE (estimation adaptée au pays) ──
    dlo, dhi = _adjust(BASE_DAILY.get(style_key, BASE_DAILY["moyen"]), factor)
    vie_low = dlo * days
    vie_high = dhi * days
    vie_line = (f"{dlo}–{dhi} €/jour × {days} jours = {vie_low}–{vie_high} € "
                f"(estimation, facteur pays ×{factor}) — ESTIMÉ")

    # ── 4) TOTAL (calculé en Python, pas par le LLM) ──
    base = (flight_total or 0) + hotel_total
    total_low = base + vie_low
    total_high = base + vie_high
    if flight_total is None:
        total_line = (f"{total_low} – {total_high} € (HORS VOL — ajoute le vol une fois "
                      f"la ville de départ connue)")
    else:
        total_line = f"{total_low} – {total_high} €"

    bloc = f"""BUDGET CALCULÉ — {destination} ({days} jours / {nights} nuits, style : {style_key})

═══ DÉTAIL (chiffres déjà calculés, NE PAS recalculer) ═══
✈️ VOL : {flight_line}
🏨 HÉBERGEMENT : {hotel_line}
🍽️ VIE SUR PLACE (repas, activités, transport local) : {vie_line}

═══ TOTAL ═══
{total_line}

═══ CONSIGNES (pour l'assistant) ═══
1. Présente ce budget tel quel : reprends EXACTEMENT les montants et le TOTAL ci-dessus.
   NE recalcule RIEN toi-même (les calculs sont déjà faits et vérifiés).
2. Ventile clairement : Vol / Hébergement / Vie sur place / TOTAL.
3. Indique ce qui est RÉEL (marqué « PRIX RÉEL » : vol, et hébergement si Google Hotels)
   et ce qui est ESTIMÉ (marqué « ESTIMÉ »).
4. Termine en renvoyant vers Google Flights (vol) et Booking.com (hébergement) pour réserver."""
    return bloc
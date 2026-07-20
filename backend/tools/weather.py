"""
Tool météo — Open-Meteo (gratuite, sans clé).
- get_weather : météo ACTUELLE (temps réel)
- get_seasonal_weather : moyennes SAISONNIÈRES réelles pour un mois (API archive)
"""

import calendar
from datetime import datetime
import requests


WEATHER_CODES = {
    0: "ciel clair ☀️", 1: "principalement clair 🌤️", 2: "partiellement nuageux ⛅",
    3: "couvert ☁️", 45: "brouillard 🌫️", 48: "brouillard givrant 🌫️",
    51: "bruine légère 🌦️", 53: "bruine modérée 🌦️", 55: "bruine dense 🌧️",
    61: "pluie légère 🌧️", 63: "pluie modérée 🌧️", 65: "forte pluie 🌧️",
    71: "neige légère 🌨️", 73: "neige modérée 🌨️", 75: "forte neige ❄️",
    80: "averses légères 🌦️", 81: "averses modérées 🌧️", 82: "fortes averses ⛈️",
    95: "orage ⛈️", 96: "orage avec grêle légère ⛈️", 99: "orage avec grêle forte ⛈️",
}


def _geocode(city: str):
    """Trouve les coordonnées d'une ville. Retourne (loc_dict) ou lève une exception gérée par l'appelant."""
    geo = requests.get(
        "https://geocoding-api.open-meteo.com/v1/search",
        params={"name": city, "count": 1, "language": "fr"},
        timeout=5,
    )
    geo.raise_for_status()
    data = geo.json()
    if not data.get("results"):
        return None
    return data["results"][0]


def get_weather(city: str) -> dict:
    """Météo ACTUELLE (temps réel) d'une ville."""
    try:
        location = _geocode(city)
        if not location:
            return {"error": f"Ville '{city}' non trouvée. Vérifie l'orthographe."}

        lat, lon = location["latitude"], location["longitude"]

        weather_response = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,weather_code,wind_speed_10m,relative_humidity_2m",
            },
            timeout=5,
        )
        weather_response.raise_for_status()
        current = weather_response.json().get("current", {})

        return {
            "city": location["name"],
            "country": location.get("country", "?"),
            "temperature": current.get("temperature_2m"),
            "weather": WEATHER_CODES.get(current.get("weather_code"), "conditions inconnues"),
            "wind_speed": current.get("wind_speed_10m"),
            "humidity": current.get("relative_humidity_2m"),
        }

    except requests.Timeout:
        return {"error": "L'API météo met trop de temps à répondre. Réessaie."}
    except requests.ConnectionError:
        return {"error": "Impossible de joindre l'API météo. Vérifie ta connexion."}
    except Exception as e:
        return {"error": f"Erreur inattendue : {str(e)}"}


def get_seasonal_weather(city: str, month: int) -> dict:
    """
    Moyennes SAISONNIÈRES réelles d'une ville pour un mois donné,
    calculées sur les données historiques (API archive Open-Meteo).
    `month` : entier de 1 (janvier) à 12 (décembre).
    """
    try:
        if not (1 <= month <= 12):
            return {"error": "Mois invalide."}

        location = _geocode(city)
        if not location:
            return {"error": f"Ville '{city}' non trouvée. Vérifie l'orthographe."}

        lat, lon = location["latitude"], location["longitude"]

        # On prend l'année écoulée (complète et déjà archivée)
        year = datetime.now().year - 1
        last_day = calendar.monthrange(year, month)[1]
        start = f"{year}-{month:02d}-01"
        end = f"{year}-{month:02d}-{last_day:02d}"

        arch = requests.get(
            "https://archive-api.open-meteo.com/v1/archive",
            params={
                "latitude": lat,
                "longitude": lon,
                "start_date": start,
                "end_date": end,
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum",
                "timezone": "auto",
            },
            timeout=10,
        )
        arch.raise_for_status()
        daily = arch.json().get("daily", {})

        tmax = [t for t in daily.get("temperature_2m_max", []) if t is not None]
        tmin = [t for t in daily.get("temperature_2m_min", []) if t is not None]
        precip = [p for p in daily.get("precipitation_sum", []) if p is not None]

        if not tmax or not tmin:
            return {"error": "Données saisonnières indisponibles pour cette période."}

        return {
            "city": location["name"],
            "country": location.get("country", "?"),
            "month": month,
            "year_ref": year,
            "avg_temp_max": round(sum(tmax) / len(tmax), 1),
            "avg_temp_min": round(sum(tmin) / len(tmin), 1),
            "total_precip_mm": round(sum(precip)) if precip else None,
            "rainy_days": sum(1 for p in precip if p and p > 1.0) if precip else None,
        }

    except requests.Timeout:
        return {"error": "L'API météo saisonnière met trop de temps à répondre."}
    except requests.ConnectionError:
        return {"error": "Impossible de joindre l'API météo saisonnière."}
    except Exception as e:
        return {"error": f"Erreur inattendue : {str(e)}"}
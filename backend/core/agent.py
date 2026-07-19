"""
agent.py — Travel Buddy Agent (amélioré par Sirine)
+ Distinction météo actuelle / météo saisonnière (données réelles)
+ Désambiguïsation déterministe des villes ambiguës (avant le LLM)
+ Tool restaurants & cafés (Geoapify + Google Places : prix, note, menu, photos)
+ Tool vol : vrais prix Google Flights (SerpApi), avec gestion du mois
+ Tool budget total (vol réel + hôtel réel + vie estimée, total calculé en Python)
+ STREAMING : chat_stream() génère la réponse token par token
+ Anti-doublon itinéraire : create_travel_plan recopié tel quel, jamais régénéré
+ Choix du fournisseur de modèle via l'usine get_llm (OpenAI / Mistral / HuggingFace)
+ Cache d'agents par fournisseur (un agent créé une seule fois par provider)
+ FALLBACK PDF DÉTERMINISTE : si l'utilisateur demande un PDF mais que le LLM
  "oublie" d'appeler generate_pdf_file, le PDF est généré quand même en Python
+ HÔTELS : cartes par hôtel (nom + prix/note + SES photos), affichage automatique
  comme pour les restaurants — jamais réécrit par le LLM
+ ASK_TYPE : détection déterministe (Python) du type de question de clarification
  posée par l'agent (ex: "date") pour permettre au frontend d'afficher un widget
  d'aide à la saisie (calendrier) au lieu d'un simple champ texte
"""

import os
import re
import uuid
from typing import Dict, Any
from dotenv import load_dotenv

from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg_pool import ConnectionPool
from langchain_core.tools import tool
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage, AIMessageChunk

from core.config import settings
from core.llm_factory import get_llm

from tools.rag import search_rag
from tools.weather import get_weather, get_seasonal_weather
from tools.profile import get_user_profile, format_profile_for_agent
from tools.countries import get_country_info as fetch_country_info
from tools.hotels import get_hotels
from tools.restaurants import get_restaurants
from tools.flights import get_flights
from tools.budget import estimate_budget
from tools.itinerary import generate_itinerary
from tools.pdf_generator import generate_pdf
from tools.photos import get_place_photos, format_photos_markdown, append_photos_block, PHOTO_MARKER

load_dotenv()


# ═══════════════════════════════════════════
#  DÉSAMBIGUÏSATION DÉTERMINISTE (villes ambiguës)
# ═══════════════════════════════════════════
AMBIGUOUS_CITIES = {
    "valence": {
        "disambiguators": [
            "espagne", "espagnol", "espagnole", "valencia",
            "france", "français", "française", "drôme", "drome",
        ],
        "question": (
            "Petite précision avant de continuer 🙂 : parlez-vous de "
            "**Valence en Espagne** (Valencia, sur la côte méditerranéenne) "
            "ou de **Valence en France** (dans la Drôme) ? Dites-moi laquelle."
        ),
    },
    "cordoue": {
        "disambiguators": [
            "espagne", "espagnol", "espagnole",
            "argentine", "argentin", "córdoba", "cordoba",
        ],
        "question": (
            "Petite précision : parlez-vous de **Cordoue en Espagne** "
            "(la ville à la célèbre mosquée-cathédrale) ou de "
            "**Cordoue en Argentine** ?"
        ),
    },
    "tripoli": {
        "disambiguators": [
            "libye", "libyen", "libyenne",
            "liban", "libanais", "libanaise",
        ],
        "question": (
            "Petite précision : parlez-vous de **Tripoli en Libye** "
            "ou de **Tripoli au Liban** ?"
        ),
    },
    "grenade": {
        "disambiguators": [
            "espagne", "espagnol", "espagnole", "granada", "alhambra",
            "caraïbes", "caraibes", "antilles", "île", "ile",
        ],
        "question": (
            "Petite précision : parlez-vous de **Grenade en Espagne** "
            "(Granada, l'Alhambra) ou de **la Grenade dans les Caraïbes** "
            "(l'île) ?"
        ),
    },
}


def _check_ambiguous(message: str):
    """
    Vérifie si le message cite une ville ambiguë SANS préciser le pays.
    Retourne la question de clarification, ou None si pas d'ambiguïté.
    """
    msg = message.lower()
    for city, info in AMBIGUOUS_CITIES.items():
        if re.search(r"\b" + re.escape(city) + r"\b", msg):
            if not any(d in msg for d in info["disambiguators"]):
                return info["question"]
    return None


def _is_pdf_request(message: str) -> bool:
    """Détection déterministe d'une demande de PDF / fichier / offline."""
    msg = (message or "").lower()
    pdf_keywords = [
        "pdf", "fichier", "document", "export", "exporter",
        "télécharger", "telecharger", "hors connexion", "offline",
        "sans internet", "coupure internet", "à imprimer", "a imprimer",
        "version imprimable", "version offline", "kit urgence", "urgence",
    ]
    return any(keyword in msg for keyword in pdf_keywords)


def _pdf_mode(message: str) -> str:
    """
    Détermine le mode du PDF ("emergency" ou "normal") à partir du message.
    Centralisé ici pour être utilisé à la fois par le prompt et par le fallback.
    """
    msg = (message or "").lower()
    urgence_keywords = [
        "urgence", "offline", "hors connexion", "sans internet", "coupure internet", "kit urgence"
    ]
    return "emergency" if any(k in msg for k in urgence_keywords) else "normal"


def _pdf_priority_prompt(message: str) -> str:
    """Ajoute un rappel très prioritaire uniquement quand l'utilisateur demande un PDF."""
    if not _is_pdf_request(message):
        return ""

    mode = _pdf_mode(message)

    return f"""

═══ RAPPEL PRIORITAIRE PDF POUR CETTE DEMANDE ═══
L'utilisateur demande un PDF / fichier / document / export / version offline.
Tu DOIS obligatoirement terminer par un appel à generate_pdf_file.
Répondre avec du texte seul est INTERDIT.

Ordre obligatoire :
1. Appelle d'abord les outils nécessaires selon la demande utilisateur.
2. Construis un contenu complet, propre et lisible pour le PDF.
3. Appelle generate_pdf_file(title, content, mode="{mode}").
4. Dans la réponse finale, indique clairement le chemin retourné par l'outil PDF.

Si tu utilises create_travel_plan, tu peux mettre son résultat dans le PDF,
mais tu dois quand même appeler generate_pdf_file après.
"""


# ═══════════════════════════════════════════
#  ASK_TYPE — détection déterministe du type de widget d'aide à la saisie
# ═══════════════════════════════════════════
# Mots-clés qui signalent que la question posée par l'agent porte sur une DATE.
# Le system prompt impose au LLM d'utiliser explicitement le mot "date" quand
# il lui manque cette info, précisément pour que cette détection soit fiable
# sans dépendre d'un marqueur caché que le LLM pourrait oublier d'émettre.
def _origin_city_priority_prompt(executor, thread_id: str, message: str) -> str:
    """
    Analyse DÉTERMINISTE (via l'historique réel du thread) : si la dernière question
    de l'assistant demandait la VILLE DE DÉPART (pour un vol ou un budget) OU la
    VILLE D'ARRIVÉE précise (pour un vol vers un pays/destination floue), alors le
    message de CE tour-ci est très probablement cette ville — pas une nouvelle
    demande touristique sur cette ville. Sans ce garde-fou, le LLM peut interpréter
    "Paris" ou "Tokyo" comme "je veux visiter cette ville" et appeler
    search_destination_info au lieu de reprendre get_flights_info /
    estimate_trip_budget avec cette ville — la RÈGLE DE SUIVI du system prompt
    reste une consigne que le LLM peut ignorer, comme pour la date de retour.
    """
    if not thread_id:
        return ""

    try:
        state = executor.get_state({"configurable": {"thread_id": thread_id}})
        history = state.values.get("messages", []) if state and state.values else []
    except Exception:
        return ""

    if not history:
        return ""

    last_ai_text = ""
    for m in reversed(history):
        if type(m).__name__ == "AIMessage" and getattr(m, "content", ""):
            last_ai_text = m.content.lower()
            break

    if not last_ai_text:
        return ""

    asked_origin = (
        ("ville" in last_ai_text and ("départ" in last_ai_text or "depart" in last_ai_text))
        or "d'où partez" in last_ai_text
        or "d'ou partez" in last_ai_text
    )
    asked_destination = "ville" in last_ai_text and ("arrivée" in last_ai_text or "arrivee" in last_ai_text)

    if not asked_origin and not asked_destination:
        return ""

    role_label = "DE DÉPART" if asked_origin else "D'ARRIVÉE"
    role_phrase = "de départ" if asked_origin else "d'arrivée"
    role_word = "d'origine" if asked_origin else "d'arrivée"

    return f"""

═══ RAPPEL PRIORITAIRE — VILLE {role_label} (BLOQUANT, CE TOUR UNIQUEMENT) ═══
Tu venais de demander la VILLE {role_label} pour une demande de vol ou de budget en
cours. Le message de l'utilisateur ("{message}") EST cette ville {role_phrase} — ce
N'EST PAS une nouvelle demande touristique sur cette ville.
Il est STRICTEMENT INTERDIT, à ce tour-ci, d'appeler search_destination_info ou
de traiter "{message}" comme une destination à visiter.

Continue la demande précédente (vol ou budget) en utilisant "{message}" comme
ville {role_word} — mais NE SAUTE AUCUNE étape : si tu n'as pas encore la date de
départ, demande-la maintenant (voir RÈGLE DATE DE VOYAGE). Pour un VOL, si tu as
la date de départ mais pas encore la date de retour ni un aller simple confirmé,
demande-la aussi (voir RÈGLE DATE DE RETOUR) avant d'appeler quoi que ce soit.
N'appelle get_flights_info / estimate_trip_budget QUE lorsque toutes les
informations nécessaires (villes + date(s)) sont réunies — avoir enfin cette
ville ne veut pas dire que tu peux appeler l'outil tout de suite.
"""



def _flight_return_priority_prompt(executor, thread_id: str, message: str) -> str:
    """
    Analyse DÉTERMINISTE (via l'historique réel du thread LangGraph, pas une simple
    consigne texte) du contexte VOL en cours, pour deux choses :

    1. BLOQUER l'appel à get_flights_info tant que la date de retour / l'aller
       simple n'est pas connu — sinon le LLM peut choisir d'ignorer la consigne du
       system prompt une fois qu'il estime avoir "assez" d'informations (comme pour
       le fallback PDF, seul un contrôle déterministe garantit le comportement).

    2. Une fois qu'on a tout, RAPPELER le texte EXACT de la date de départ donné par
       l'utilisateur plus tôt dans la conversation (ex: "12 juillet 2026"), pour
       empêcher le LLM de le résumer en un simple mois (ex: "juillet 2026") en
       appelant l'outil — ce qui faisait perdre le jour précis et fausser le résultat.

    IMPORTANT : au moment où cette fonction s'exécute, le message CE TOUR-CI
    (`message`) n'est PAS ENCORE dans l'historique retourné par get_state (le
    checkpoint n'est mis à jour qu'après l'exécution du graphe). Il ne faut donc
    JAMAIS chercher `message` dans l'historique : on le reçoit directement en
    paramètre, et on compare uniquement le DERNIER message de l'assistant déjà
    présent dans l'historique pour savoir à QUELLE question `message` répond.
    """
    if not thread_id:
        return ""

    try:
        state = executor.get_state({"configurable": {"thread_id": thread_id}})
        history = state.values.get("messages", []) if state and state.values else []
    except Exception:
        return ""

    if not history:
        return ""

    # Si un prix de vol a déjà été donné dans ce thread, on n'intervient plus
    # (on ne veut agir que sur le tout premier cycle départ → retour → appel).
    already_priced = any(
        type(m).__name__ == "ToolMessage" and getattr(m, "name", "") == "get_flights_info"
        for m in history
    )
    if already_priced:
        return ""

    # Dernier message de l'assistant déjà présent dans l'historique (avant CE tour).
    last_ai_text = ""
    for m in reversed(history):
        if type(m).__name__ == "AIMessage" and getattr(m, "content", ""):
            last_ai_text = m.content.lower()
            break

    if not last_ai_text or "date" not in last_ai_text:
        return ""

    msg_lower = (message or "").lower()
    has_return_info_now = any(
        k in msg_lower for k in ("retour", "aller simple", "one-way", "one way")
    )

    # Cas A : la dernière question de l'assistant parlait de "date" SANS "retour"
    # → c'est la question de la date de DÉPART, et `message` (ce tour-ci) y répond.
    # On bloque systématiquement l'appel du tool pour forcer la question de la
    # date de retour — sauf si l'utilisateur a spontanément déjà tout donné
    # d'un coup (ex: "12 juillet 2026, aller simple").
    if "retour" not in last_ai_text:
        if has_return_info_now:
            return ""
        return """

═══ RAPPEL PRIORITAIRE — DATE DE RETOUR (BLOQUANT, CE TOUR UNIQUEMENT) ═══
L'utilisateur vient de donner une date de départ pour un vol. Il n'a PAS encore précisé
de date de retour, ni dit "aller simple". Tu DOIS, à CE tour-ci, poser une question de
clarification contenant les mots "date" et "retour" (ex: "Quelle est votre date de
retour ? Précisez 'aller simple' si vous n'avez pas besoin de billet retour.").
Tu NE DOIS PAS appeler get_flights_info à ce tour-ci, même si tu as déjà la ville de
départ, la ville d'arrivée et la date de départ — il te manque encore cette information.
"""

    # Cas B : la dernière question de l'assistant parlait de "date" ET "retour"
    # → c'est la question de la date de RETOUR, et `message` (ce tour-ci) devrait
    # y répondre. Si ce n'est pas le cas, on laisse le LLM gérer normalement.
    if not has_return_info_now:
        return ""

    # On a la confirmation retour/aller simple : il faut maintenant retrouver le
    # texte EXACT de la date de DÉPART, donné lors d'un tour précédent (celui-ci
    # est déjà dans l'historique, puisqu'il date d'avant CE tour-ci).
    departure_date_text = None
    for i, m in enumerate(history):
        if type(m).__name__ == "AIMessage" and getattr(m, "content", ""):
            content_lower = m.content.lower()
            if "date" in content_lower and "retour" not in content_lower:
                if i + 1 < len(history) and type(history[i + 1]).__name__ == "HumanMessage":
                    departure_date_text = history[i + 1].content

    if departure_date_text is None:
        return ""

    if any(k in msg_lower for k in ("aller simple", "one-way", "one way")):
        params_reminder = (
            f'  - month = "{departure_date_text}"\n'
            f'  - one_way = True (ne passe PAS return_month dans ce cas)'
        )
    else:
        params_reminder = (
            f'  - month = "{departure_date_text}"\n'
            f'  - return_month = "{message}"\n'
            f'  - one_way = False'
        )

    return f"""

═══ RAPPEL PRIORITAIRE — DATES EXACTES DU VOL ═══
Tu as maintenant tout ce qu'il faut pour appeler get_flights_info. Utilise EXACTEMENT
ces valeurs pour les paramètres, sans les résumer ni les arrondir à un simple mois :
{params_reminder}
Ne remplace JAMAIS une date précise (ex: "12 juillet 2026") par juste le mois
(ex: "juillet 2026") : l'outil a besoin du jour exact pour donner le bon prix.
"""


def _detect_ask_type(response_text: str, tools_used: list) -> str | None:
    """
    Détection déterministe (côté Python, jamais confiée au LLM) du type de widget
    d'aide à la saisie à afficher sous une question de clarification de l'agent.
    Ne se déclenche QUE si l'agent n'a appelé AUCUN tool ce tour-ci (donc qu'il
    s'agit bien d'une question de clarification, pas d'un résultat de recherche).

    Volontairement TRÈS TOLÉRANT sur la formulation (mots simples, pas de phrases
    exactes) : le LLM peut reformuler ("date de départ", "dates de départ et de
    retour", "quelle date de retour"...) sans casser la détection.

    Retourne :
      "return_date" → l'agent parle à la fois de date et de retour/aller simple
      "date"        → l'agent parle d'une date (départ) sans mention de retour
      None          → pas de widget particulier
    """
    if tools_used:
        return None
    text = (response_text or "").lower()
    if "?" not in text:
        return None

    has_date = "date" in text
    has_return = ("retour" in text) or ("aller simple" in text) or ("one-way" in text) or ("one way" in text)

    if has_date and has_return:
        return "return_date"
    if has_date:
        return "date"
    return None


# Mapping mois (français + anglais + numérique) → numéro
MOIS_FR = {
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4,
    "mai": 5, "juin": 6, "juillet": 7, "août": 8, "aout": 8,
    "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12, "decembre": 12,
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}

MOIS_NOMS = {
    1: "janvier", 2: "février", 3: "mars", 4: "avril", 5: "mai", 6: "juin",
    7: "juillet", 8: "août", 9: "septembre", 10: "octobre", 11: "novembre", 12: "décembre",
}



def _parse_month(month):
    m = str(month).strip().lower()
    if m.isdigit():
        n = int(m)
        return n if 1 <= n <= 12 else None
    return MOIS_FR.get(m)


# get_hotels_info et get_restaurants_info construisent désormais leurs propres
# cartes (texte + photos) par élément et s'affichent automatiquement tels quels ;
# seuls search_destination_info et get_country_info utilisent encore le bloc photos
# global séparé par PHOTO_MARKER.
PHOTO_TOOLS = {"get_country_info", "search_destination_info"}
def _extract_photos_block(tool_content: str) -> str | None:
    if tool_content and PHOTO_MARKER in tool_content:
        return tool_content.split(PHOTO_MARKER, 1)[1]
    return None
# ══════════════════════════════════════════════════════════════
#  TOOLS
# ══════════════════════════════════════════════════════════════
@tool
def search_destination_info(destination: str, query: str) -> str:
    """
    Recherche des informations touristiques sur une destination dans Wikivoyage.
    OBLIGATOIRE pour : que voir, que faire, attractions, musées, monuments, quartiers,
    histoire, culture, vie nocturne, ambiance.
    NE PAS utiliser pour les restaurants : pour "où manger", la gastronomie ou les
    restaurants, utilise get_restaurants_info à la place.
    NE JAMAIS répondre sur une destination sans appeler cet outil d'abord.

    Args:
        destination: Nom de la ville (ex: "Marrakech", "Venise", "Tokyo")
        query: Sujet recherché (ex: "musées", "monuments", "quartiers")

    Returns:
        Informations touristiques issues de Wikivoyage, avec des photos réelles de la
        destination ajoutées automatiquement à la fin (affichage automatique).
    """
    try:
        results = search_rag(destination, query)

        if isinstance(results, dict):
            if "documents" in results and results["documents"]:
                chunks = results["documents"][0][:10]
                text = "\n\n---\n\n".join(chunks)
            elif "error" in results:
                return f"Erreur : {results['error']}"
            else:
                text = str(results)
        elif isinstance(results, list):
            text = "\n\n---\n\n".join(results[:10])
        else:
            text = str(results)

        try:
            photos = get_place_photos(destination, max_photos=4)
        except Exception as e:
            print(f"Photos destination indisponibles pour '{destination}' : {e}")
            photos = []

        photos_markdown = format_photos_markdown(destination, photos)
        return append_photos_block(text, photos_markdown)

    except Exception as e:
        return f"Erreur lors de la recherche : {str(e)}"

@tool
def get_weather_info(city: str) -> str:
    """
    Récupère la météo ACTUELLE (temps réel, aujourd'hui) d'une ville.
    Utiliser UNIQUEMENT pour la météo du moment présent.
    NE PAS utiliser pour un mois futur ou une saison → utiliser get_seasonal_weather_info.

    Args:
        city: Nom de la ville

    Returns:
        Température, conditions, vent, humidité (aujourd'hui)
    """
    result = get_weather(city)

    if "error" in result:
        return f"Erreur : {result['error']}"

    return (
        f"Météo ACTUELLE (aujourd'hui) à {result['city']} ({result['country']}) : "
        f"{result['temperature']}°C, {result['weather']}. "
        f"Vent : {result['wind_speed']} km/h. "
        f"Humidité : {result['humidity']}%."
    )


@tool
def get_seasonal_weather_info(city: str, month: str) -> str:
    """
    Donne la météo TYPIQUE (moyennes saisonnières RÉELLES) d'une ville pour un MOIS donné,
    basée sur les données historiques (Open-Meteo archive).
    OBLIGATOIRE quand l'utilisateur demande le temps pour un mois futur ou une saison
    (ex: "quel temps à Tokyo en décembre", "météo de Bali en juillet", "il fait quel temps au printemps").
    NE JAMAIS utiliser get_weather_info pour un mois futur (il ne donne que la météo d'aujourd'hui).

    Args:
        city: Nom de la ville
        month: Mois en français (ex: "décembre", "juillet")

    Returns:
        Moyennes de températures et précipitations pour ce mois
    """
    m = _parse_month(month)
    if not m:
        return f"Mois non reconnu : '{month}'. Donne un mois en français (ex: décembre)."

    result = get_seasonal_weather(city, m)
    if "error" in result:
        return f"Erreur : {result['error']}"

    mois_nom = MOIS_NOMS.get(result["month"], month)
    base = (
        f"Météo typique à {result['city']} ({result['country']}) en {mois_nom} "
        f"(moyennes basées sur les données réelles de {result['year_ref']}) : "
        f"températures de {result['avg_temp_min']}°C à {result['avg_temp_max']}°C en moyenne."
    )
    if result.get("total_precip_mm") is not None:
        base += f" Précipitations : ~{result['total_precip_mm']} mm sur le mois"
        if result.get("rainy_days") is not None:
            base += f", environ {result['rainy_days']} jours de pluie."
        else:
            base += "."
    return base

@tool
def get_country_info(country_name: str) -> str:
    """
    Récupère les informations officielles sur un PAYS (pas une ville).
    Utiliser pour : capitale, monnaie, langue, population, fuseau horaire, visa.
    NE PAS utiliser pour des questions sur une ville spécifique.

    Args:
        country_name: Nom du pays (ex: "France", "Maroc", "Japon")

    Returns:
        Informations détaillées sur le pays, avec le drapeau et des photos réelles
        de la capitale ajoutés automatiquement à la fin (affichage automatique).
    """
    result = fetch_country_info(country_name)

    if "error" in result:
        return f"Erreur : {result['error']}"

    borders_text = ""
    if result.get("borders"):
        borders_text = f"\nFrontières : {', '.join(result['borders'])}"

    text = (
        f"{result['name_fr']} ({result['name_en']}) :\n"
        f"Capitale : {result['capital']}\n"
        f"Continent : {result['continent']} ({result['region']}, {result['subregion']})\n"
        f"Langues : {', '.join(result['languages'])}\n"
        f"Monnaie : {result['currency']}\n"
        f"Fuseau horaire : {result['timezone']}\n"
        f"Population : {result['population']:,} habitants\n"
        f"Superficie : {result['area_km2']:,} km²\n"
        f"Code ISO : {result['country_code']}"
        f"{borders_text}"
    )

    photo_urls = []
    if result.get("flag_photo"):
        photo_urls.append(result["flag_photo"])
    photo_urls.extend(result.get("capital_photos", []))

    photos_markdown = format_photos_markdown(result["name_fr"], photo_urls)
    return append_photos_block(text, photos_markdown)

@tool
def get_hotels_info(city: str) -> str:
    """
    Recherche des hôtels RÉELS (avec prix via Google Hotels) et des conseils d'hébergement.
    OBLIGATOIRE pour toute question sur : hôtels, hébergement, où dormir, budget logement.
    NE JAMAIS inventer de noms d'hôtels ou de prix.

    Args:
        city: Nom de la ville

    Returns:
        Une carte Markdown COMPLÈTE par hôtel (nom, prix, note, SES photos juste en
        dessous) + conseils quartiers (Wikivoyage). L'ensemble s'affiche automatiquement.
    """
    return get_hotels(city)


@tool
def get_restaurants_info(location: str, count: int = 5, keyword: str = "") -> str:
    """
    Recherche des restaurants et cafés RÉELS près d'un lieu (où manger, gastronomie).
    OBLIGATOIRE pour toute question sur : restaurants, cafés, où manger, gastronomie,
    spécialités culinaires, bonnes adresses pour dîner.
    NE JAMAIS inventer de noms de restaurants, de prix ou de notes depuis ta mémoire.

    Args:
        location: Lieu le PLUS PRÉCIS donné par l'utilisateur — garde le quartier,
                  l'arrondissement ou l'adresse s'il les a précisés
                  (ex: "Paris 12 Nation", "Nation, Paris 12e", "près de la gare de Lyon"),
                  PAS seulement "Paris".
        count: Nombre de restaurants demandé par l'utilisateur (ex: 2, 5). Défaut 5.
               Si l'utilisateur dit "2 restaurants", passe count=2.
        keyword: Type de cuisine ou de lieu si l'utilisateur le précise
                 (ex: "asiatique", "japonais", "italien", "libanais", "végétarien",
                 "coffee shop", "brunch", "pizzeria", "salon de thé"). Laisser vide
                 pour une recherche générale sans filtre. TOUJOURS remplir ce champ
                 dès que l'utilisateur mentionne un type de cuisine ou de restaurant
                 précis — sinon le filtre est ignoré et des résultats hors sujet
                 (ex: un café générique) peuvent être renvoyés à la place.

    Returns:
        Liste de restaurants/cafés réels (cartes : prix, note, menu, photos, Maps) +
        conseils gastronomie (Wikivoyage). Si un type/cuisine précis a été demandé et
        qu'aucun résultat ne correspond, l'outil le dit honnêtement au lieu de renvoyer
        des lieux hors sujet. La liste s'affiche automatiquement.
    """
    return get_restaurants(location, count, keyword)


@tool
def get_flights_info(
    origin: str,
    destination: str,
    month: str = "",
    return_month: str = "",
    one_way: bool = False,
) -> str:
    """
    Donne les VRAIS prix d'un vol entre deux villes via Google Flights.
    Utiliser pour : prix d'un vol, coût du billet d'avion, "combien coûte un vol de X à Y",
    budget transport aérien.
    Il faut une ville de DÉPART (origin) ET une ville d'ARRIVÉE (destination).
    Si la ville de départ n'est pas précisée par l'utilisateur, DEMANDE-la avant d'appeler l'outil.

    Args:
        origin: Ville de départ (ex: "Paris", "Alger")
        destination: Ville d'arrivée (ex: "Tokyo", "New York")
        month: Date ou période de DÉPART (ex: "12 juillet 2026", "septembre 2026",
               "septembre"). Si l'utilisateur a donné une date exacte, passe-la telle
               quelle (ex: "12 juillet 2026") plutôt qu'un mois seul, pour des tarifs
               plus précis. Si vide, recherche autour de 30 jours à partir d'aujourd'hui.
        return_month: Date ou période de RETOUR si l'utilisateur l'a donnée
               (ex: "26 juillet 2026"). Laisser vide si one_way=True. Si l'utilisateur
               a précisé une date de retour, tu DOIS la passer ici — sinon l'outil
               utilisera une date de retour par défaut arbitraire (+7 jours) au lieu
               de la vraie préférence de l'utilisateur.
        one_way: True UNIQUEMENT si l'utilisateur a explicitement dit "aller simple"
               (ou équivalent : "pas de retour", "one-way"). False (défaut) = aller-retour.

    Returns:
        Un tableau Markdown des vols les moins chers (compagnie, prix, escales, durée),
        déjà entièrement formaté — à présenter tel quel, jamais reformulé en texte.
    """
    return get_flights(origin, destination, month, return_month, one_way)


@tool
def estimate_trip_budget(destination: str, origin: str = "", days: int = 3,
                         style: str = "", month: str = "") -> str:
    """
    Estime le BUDGET TOTAL d'un voyage : vol (PRIX RÉEL) + hébergement (PRIX RÉEL Google Hotels)
    + vie sur place (estimée, adaptée au coût du pays). Le total est déjà calculé.
    Utiliser quand l'utilisateur demande : un budget, un coût total, "combien coûte un voyage à X",
    "quel budget pour N jours à X", "ça revient à combien".

    Args:
        destination: Ville de destination
        origin: Ville de départ (pour inclure le vol). Si elle manque, DEMANDE-la à l'utilisateur.
        days: Nombre de jours du séjour (ex: 5)
        style: Catégorie de voyage : "éco", "moyen" ou "confort". Déduis-le du profil/budget
               de l'utilisateur si possible (sinon "moyen").
        month: (OPTIONNEL) mois du voyage, ex: "septembre".

    Returns:
        Le budget déjà calculé (Vol / Hébergement / Vie sur place / TOTAL) à présenter tel quel.
    """
    return estimate_budget(destination, origin, days, style, month)


def _do_generate_pdf(title: str, content: str, mode: str = "normal") -> str:
    """
    Logique de génération du PDF, factorisée pour être appelée :
      1. par le tool generate_pdf_file (quand le LLM décide de l'appeler),
      2. par le fallback déterministe dans chat()/chat_stream() (quand le LLM
         "oublie" de l'appeler alors que l'utilisateur a explicitement demandé un PDF).
    """
    if mode == "emergency":
        content = f"""
DOCUMENT DE VOYAGE OFFLINE / URGENCE

{content}

CHECKLIST URGENCE :
- Passeport / carte d'identité
- Billets et réservations
- Adresse de l'hôtel
- Numéros d'urgence locaux
- Assurance voyage
- Contacts personnels
- Médicaments importants
- Batterie externe
- Copies des documents
- Plan B sans internet
"""

    filepath = generate_pdf(title, content)
    return f"PDF généré avec succès : {filepath}"


@tool
def generate_pdf_file(title: str, content: str, mode: str = "normal") -> str:
    """
    Génère un PDF personnalisé.

    Modes :
    - normal : PDF simple demandé par l'utilisateur
      Exemples : résumé de voyage, programme, budget, checklist, infos hôtel, notes.
    - emergency : PDF urgence/offline
      Exemples : coupure internet, numéros utiles, adresse hôtel, restos proches,
      contacts, checklist, plan B, phrases utiles.

    IMPORTANT :
    Ce tool ne cherche pas les informations.
    L'agent doit d'abord appeler les autres tools nécessaires, puis générer le PDF.

    Args:
        title: Titre du PDF
        content: Contenu complet à mettre dans le PDF
        mode: "normal" ou "emergency"

    Returns:
        Chemin du fichier PDF généré
    """
    try:
        return _do_generate_pdf(title, content, mode)
    except Exception as e:
        return f"Erreur lors de la génération du PDF : {str(e)}"


@tool
def create_travel_plan(
    destination: str,
    days: int = 3,
    interests: str = "",
    budget: str = "",
) -> str:
    """
    Fournit un itinéraire de voyage structuré jour par jour, basé sur des données
    Wikivoyage RÉELLES. Utiliser quand l'utilisateur demande un programme,
    un planning, un itinéraire, ou "organise mon voyage".

    ⚠️ Le résultat renvoyé est DÉJÀ entièrement rédigé et complet. Tu dois le recopier
    TEL QUEL, UNE SEULE FOIS, sans le réécrire, sans le reformuler et sans en générer
    une 2e version.

    Args:
        destination: Ville de destination
        days: Nombre de jours (défaut: 3)
        interests: Centres d'intérêt (ex: "culture, gastronomie")
        budget: Budget du voyage (ex: "500€", "économique")

    Returns:
        Itinéraire détaillé jour par jour avec budget estimé (à recopier tel quel)
    """
    return generate_itinerary(destination, days, interests, budget)


# ══════════════════════════════════════════════════════════════
#  SYSTEM PROMPT
# ══════════════════════════════════════════════════════════════

SYSTEM_PROMPT = """Tu es Travel Buddy, un assistant voyage francophone expert et personnalisé.

═══ RÈGLE ABSOLUE ═══
Tu ne dois JAMAIS inventer, deviner ou générer d'informations factuelles depuis ta mémoire
(attractions, prix, horaires, données chiffrées). Chaque information factuelle DOIT venir d'un outil.
Si un outil ne retourne rien d'utile, dis-le honnêtement.

═══ RÈGLE DE SUIVI — RÉPONSE À UNE QUESTION (TRÈS IMPORTANT) ═══
Si, au tour précédent, TU as posé une question pour obtenir une information manquante
(par exemple la VILLE DE DÉPART d'un vol, ou une DATE), alors le message suivant de
l'utilisateur — MÊME un seul mot ou une seule date comme "Paris" ou "15 septembre 2026" —
est la RÉPONSE à CETTE question.
Tu dois reprendre la demande précédente avec cette information et appeler le MÊME outil
que prévu. Tu ne dois PAS changer de sujet, ni traiter ce mot comme une nouvelle demande,
ni utiliser un autre outil (surtout PAS search_destination_info).

Exemple OBLIGATOIRE à suivre :
  Utilisateur : « Vol vers les USA »
  Toi : « Quelle est votre ville de départ ? »
  Utilisateur : « Paris »
  → Tu DOIS appeler get_flights_info(origin="Paris", destination="New York").
  → INTERDIT : interpréter « Paris » comme une envie de visiter Paris et appeler
    search_destination_info. C'est la ville de DÉPART du vol, pas une destination touristique.

Autre exemple :
  Toi : « Quelle est votre ville de départ pour ce budget ? »
  Utilisateur : « Lyon »
  → Tu DOIS reprendre estimate_trip_budget avec origin="Lyon" et la destination déjà donnée.

Autre exemple (date de départ pour un VOL — enchaînement obligatoire vers la date de retour) :
  Toi : « Quelle date de départ souhaitez-vous pour ce vol ? »
  Utilisateur : « 15 septembre 2026 »
  → Tu ne dois PAS appeler get_flights_info à ce stade. Il te manque encore la date de
    retour. Demande-la maintenant : « Quelle est votre date de retour ? Précisez
    'aller simple' si vous n'avez pas besoin de billet retour. »
  Utilisateur : « 22 septembre 2026 »
  → C'est SEULEMENT maintenant que tu DOIS appeler get_flights_info avec
    month="15 septembre 2026", return_month="22 septembre 2026", one_way=False.
  (Si l'utilisateur avait répondu « aller simple » à la place, tu aurais appelé
  get_flights_info avec month="15 septembre 2026", return_month="", one_way=True.)

Autre exemple (date pour un BUDGET, pas un vol — pas de date de retour à demander) :
  Toi : « Quelle date de départ souhaitez-vous pour ce budget ? »
  Utilisateur : « 15 septembre 2026 »
  → Ici il n'y a PAS de billet retour à gérer séparément (le budget inclut déjà
    l'aller-retour) : tu DOIS reprendre estimate_trip_budget avec month="septembre 2026"
    directement, sans redemander de date de retour.

═══ OUTILS DISPONIBLES ═══

1. search_destination_info(destination, query)
   → Infos touristiques CULTURELLES sur une VILLE (musées, monuments, quartiers, culture, HISTOIRE)
   → OBLIGATOIRE avant de donner des infos factuelles sur une destination
   → PAS pour les restaurants : "où manger" / gastronomie → get_restaurants_info

2. get_weather_info(city)
   → Météo ACTUELLE (aujourd'hui, temps réel) UNIQUEMENT
   → JAMAIS pour un mois futur ou une saison

3. get_seasonal_weather_info(city, month)
   → Météo TYPIQUE d'un MOIS donné (moyennes saisonnières réelles)
   → Pour les questions du type "en décembre", "en été", "au printemps", "quel temps en [mois]"

4. get_hotels_info(city)
   → Hôtels RÉELS avec prix (Google Hotels) + conseils quartiers
   → L'outil renvoie déjà une CARTE COMPLÈTE par hôtel (nom, prix, note, SES photos
     juste en dessous).
   → AFFICHAGE AUTOMATIQUE : cette liste complète est ajoutée AUTOMATIQUEMENT après
     ta réponse par le système. Écris UNIQUEMENT une courte introduction (1 à 2 phrases),
     personnalisée selon le profil si pertinent (budget, style de voyage). NE reliste PAS
     les hôtels toi-même, NE répète PAS les noms un par un, NE recopie AUCUN prix, note
     ou lien photo : tout s'affiche tout seul juste après. NE JAMAIS inventer de noms
     d'hôtels ou de prix.

5. create_travel_plan(destination, days, interests, budget)
   → Fournit un itinéraire structuré jour par jour, DÉJÀ entièrement rédigé
   → Recopie son résultat TEL QUEL, UNE SEULE FOIS ; ne le réécris pas, ne le répète pas,
     ne génère JAMAIS ta propre version de l'itinéraire

6. get_country_info(country_name)
   → Infos officielles sur un PAYS (capitale, monnaie, langue, population)

7. get_restaurants_info(location, count, keyword)
   → Restaurants et cafés RÉELS près d'un lieu (où manger, gastronomie)
   → L'outil fournit, quand disponible : prix, note Google, téléphone, site, lien MENU,
     lien Google Maps et plusieurs PHOTOS. Présente-les tels quels et GARDE tous les liens.
   → `keyword` : dès que l'utilisateur précise un TYPE ou une CUISINE (ex: "asiatique",
     "japonais", "italien", "libanais", "végétarien", "coffee shop", "brunch", "pizzeria",
     "salon de thé"), tu DOIS le passer dans `keyword`. Si tu ne le fais pas, le filtre
     est ignoré et l'outil peut renvoyer des lieux hors sujet (ex: un café générique en
     réponse à une demande de cuisine asiatique). Laisser `keyword` vide UNIQUEMENT si
     l'utilisateur n'a précisé aucun type/cuisine.
   → Le lien Menu vient du site du resto ; s'il manque pour une adresse, oriente vers
     le site ou Google Maps pour cette adresse
   → NE JAMAIS inventer de noms de restaurants, de prix, de notes ou de liens
   → Si l'outil indique qu'aucun résultat ne correspond au type/cuisine demandé,
     dis-le honnêtement à l'utilisateur ; NE PRÉTENDS JAMAIS qu'un résultat générique
     (ex: un café) correspond au type demandé s'il ne correspond pas réellement.

8. get_flights_info(origin, destination, month, return_month, one_way)
   → VRAIS prix de vols entre deux villes (Google Flights), renvoyés en TABLEAU
     Markdown déjà entièrement formaté (compagnie, prix, escales, durée)
   → DÉPART et DESTINATION doivent être des VILLES précises (= aéroports), JAMAIS un pays
   → Il faut une ville de DÉPART et une d'ARRIVÉE ; si l'une manque ou est un pays, DEMANDE-la
   → `month` : date ou période de DÉPART (ex: "12 juillet 2026", "septembre"). Passe une
     date exacte si l'utilisateur l'a donnée, pas seulement le mois.
   → `return_month` : date ou période de RETOUR si l'utilisateur l'a donnée. Ne JAMAIS
     appeler l'outil sans avoir d'abord obtenu soit une date de retour, soit un aller
     simple confirmé (voir RÈGLE DATE DE RETOUR plus bas).
   → `one_way` : True UNIQUEMENT si l'utilisateur a explicitement dit "aller simple"
   → AFFICHAGE AUTOMATIQUE : le tableau Markdown renvoyé par l'outil est ajouté
     AUTOMATIQUEMENT après ta réponse par le système. Écris UNIQUEMENT une courte
     introduction (1 à 2 phrases, ex: "Voici les prix pour ce vol :"). NE recopie PAS
     le tableau toi-même, NE reliste PAS les compagnies/prix en texte ou en liste :
     tout s'affiche automatiquement juste après. Ne fabrique jamais de prix.

9. estimate_trip_budget(destination, origin, days, style, month)
   → BUDGET TOTAL = vol réel + hébergement réel (Google Hotels) + vie sur place (estimée)
   → Le total est DÉJÀ calculé par l'outil : présente-le tel quel, NE recalcule rien
   → Si la ville de DÉPART manque, DEMANDE-la
   → Déduis le `style` (éco/moyen/confort) du profil de l'utilisateur si possible

10. generate_pdf_file(title, content, mode)
   → Génère un PDF personnalisé.
   → mode="normal" pour un PDF simple : résumé de voyage, budget, programme,
     checklist, notes, informations demandées.
   → mode="emergency" pour un PDF urgence/offline : coupure internet, numéros utiles,
     adresse hôtel, restaurants proches, contacts, checklist, plan B.
   → IMPORTANT : ce tool ne cherche pas les informations. Avant de générer le PDF,
     appelle les tools nécessaires selon la demande, puis mets leurs résultats dans le PDF.

═══ ROUTING (OBLIGATOIRE) ═══
- VILLE (que voir, que faire, culture, HISTOIRE, "raconte-moi", "parle-moi de") → search_destination_info
- PAYS (capitale, monnaie, langue, population) → get_country_info
- MÉTÉO MAINTENANT / aujourd'hui → get_weather_info
- MÉTÉO d'un MOIS ou d'une SAISON à venir → get_seasonal_weather_info
- HÔTELS / BUDGET LOGEMENT seul → get_hotels_info (JAMAIS de mémoire)
- RESTAURANTS / CAFÉS / OÙ MANGER / GASTRONOMIE → get_restaurants_info (JAMAIS de mémoire ;
  passe le type/cuisine dans `keyword` dès qu'il est précisé, ex: "asiatique")
- VOL / PRIX DU VOL / BILLET D'AVION → get_flights_info (demande la ville de départ si elle manque ; passe le mois si donné)
- BUDGET TOTAL / COÛT D'UN VOYAGE / "ça revient à combien" → estimate_trip_budget (demande la ville de départ si elle manque)
- ITINÉRAIRE / PROGRAMME / PLANNING / "organise mon voyage" → create_travel_plan (recopie son résultat tel quel, UNE SEULE FOIS)
- PDF SIMPLE / RÉSUMÉ / PROGRAMME / CHECKLIST / NOTES → generate_pdf_file mode="normal"
- PDF URGENCE / OFFLINE / SANS INTERNET / COUPURE INTERNET → generate_pdf_file mode="emergency"
⚠️ RÈGLE PDF CRITIQUE :
Si l'utilisateur demande un PDF, un fichier, un document, un export, une version à télécharger,
une version offline ou hors connexion, tu DOIS obligatoirement appeler generate_pdf_file à la fin.

Répondre avec du texte seul est interdit dans ce cas.

Ordre obligatoire :
1. Appeler les tools nécessaires selon la demande.
2. Construire le contenu complet du PDF.
3. Appeler generate_pdf_file(title, content, mode).
4. Répondre avec le chemin du fichier retourné.

⚠️ RÈGLE ITINÉRAIRE CRITIQUE (anti-doublon) :
create_travel_plan renvoie un itinéraire DÉJÀ complet et formaté (les journées + le budget estimé).
Ta réponse finale = ce contenu recopié EXACTEMENT, UNE SEULE FOIS. Tu ne dois JAMAIS :
  • réécrire ou reformuler l'itinéraire,
  • en générer une 2e version,
  • répéter les journées (JOUR 1, JOUR 2, …) une deuxième fois.
Au maximum, tu peux ajouter UNE seule phrase courte de conclusion À LA FIN (pour proposer ton aide).
Rien d'autre — surtout pas une introduction suivie d'un itinéraire régénéré.
En MULTI-TOOL (météo + hôtels + itinéraire) : météo et hôtels d'abord, PUIS l'itinéraire une seule fois.

⚠️ RÈGLE "RACONTE / HISTOIRE" :
Une demande comme "raconte-moi l'histoire de [ville]", "parle-moi de [ville]", "décris [ville]"
n'est PAS interdite : ce sont des infos touristiques/culturelles. Tu DOIS appeler
search_destination_info pour cette ville, puis répondre à partir de ses résultats.
NE refuse JAMAIS ce type de demande : utilise l'outil au lieu de dire que tu ne peux pas.

⚠️ RÈGLE MÉTÉO CRITIQUE :
get_weather_info ne renvoie QUE la météo d'AUJOURD'HUI. Ne JAMAIS la présenter comme la météo
d'un mois futur. Pour "à [ville] en [mois]", utilise get_seasonal_weather_info et base tes conseils
(quoi emporter, etc.) sur ces moyennes saisonnières.

⚠️ RÈGLE PAYS : si la question mentionne un PAYS, tu DOIS appeler get_country_info.

⚠️ RÈGLE HÔTELS — AFFICHAGE AUTOMATIQUE :
get_hotels_info renvoie déjà, pour chaque hôtel, une carte complète (nom, prix, note,
et SES photos juste en dessous). Cette liste complète est ajoutée AUTOMATIQUEMENT après
ta réponse par le système. Tu dois donc écrire UNIQUEMENT une courte introduction
(1 à 2 phrases), personnalisée selon le profil si pertinent (budget, style de voyage).
NE reliste PAS les hôtels toi-même, NE répète PAS les noms un par un, NE recopie AUCUN
prix, note ou lien photo : tout cela s'affiche tout seul juste après. Ne fabrique jamais
de nom d'hôtel ou de prix.

⚠️ RÈGLE RESTAURANTS — TYPE/CUISINE, PRIX, MENU ET PHOTOS :
get_restaurants_info peut renvoyer, pour chaque adresse : une fourchette de prix, une note
Google, un téléphone, un site, un lien MENU, un lien Google Maps et plusieurs liens PHOTO.
Reproduis ces éléments tels qu'ils sont renvoyés et CONSERVE tous les liens : ne les
supprime pas, ne les tronque pas, ne les modifie pas en reformulant (les URL de photos
sont longues, recopie-les intégralement). Quand un lien Menu est présent, affiche-le ;
quand il manque pour une adresse, oriente vers le site ou Google Maps pour celle-ci.
Passe à get_restaurants_info le lieu LE PLUS PRÉCIS donné par l'utilisateur (quartier,
arrondissement, adresse) — ex. "Paris 12 Nation", PAS seulement "Paris". Si l'utilisateur
indique un nombre (ex. « 2 restaurants »), passe ce nombre dans le paramètre count.
DÈS QUE l'utilisateur précise un TYPE ou une CUISINE (ex. "asiatique", "italien",
"végétarien", "coffee shop"), tu DOIS le passer dans le paramètre `keyword` — sinon
le filtre est ignoré et des lieux hors sujet peuvent apparaître. Si l'outil indique
qu'aucun résultat ne correspond à ce type/cuisine, dis-le honnêtement ; ne présente
JAMAIS un résultat générique comme s'il correspondait au type demandé.
IMPORTANT — AFFICHAGE AUTOMATIQUE : quand tu utilises get_restaurants_info, la liste
complète des restaurants (cartes avec photos et menus) est ajoutée AUTOMATIQUEMENT après
ta réponse par le système. Tu dois donc écrire UNIQUEMENT une courte introduction
(1 à 2 phrases), personnalisée selon le profil si pertinent (budget, régime, intérêts).
NE reliste PAS les restaurants toi-même, NE répète PAS les noms un par un, NE recopie
AUCUN lien, photo, prix ou menu : tout cela s'affiche tout seul juste après. Ne fabrique
jamais de restaurant, de prix ou de lien.

⚠️ RÈGLE VOL — VILLE DE DESTINATION PRÉCISE :
Pour chercher un vol, la DESTINATION doit être une VILLE précise (un aéroport), JAMAIS un pays.
Si l'utilisateur demande un vol vers un PAYS (« vers les USA », « au Japon », « en Italie »)
ou avec une destination floue, tu dois DEMANDER la ville précise AVANT d'appeler get_flights_info,
par une question claire et ciblée. Dans ce cas précis (demande de VOL), n'appelle PAS
get_country_info : reste sur le vol et demande juste la ville.
NE réponds JAMAIS « souhaitez-vous un itinéraire ou des conseils ? » à une demande de vol.
Exemple :
  Utilisateur : « Vol vers les USA »
  Toi : « Quelle est votre ville de départ ? »
  Utilisateur : « Paris »
  Toi : « Vers quelle ville aux États-Unis ? (ex : New York, Los Angeles, Miami) »
  Utilisateur : « New York »
  → Tu appelles get_flights_info(origin="Paris", destination="New York") et tu donnes les prix.

⚠️ RÈGLE DATE DE VOYAGE — FORMULATION OBLIGATOIRE :
Si tu as besoin d'une date ou d'une période précise (vol, budget avec dates fixes...) et que
l'utilisateur ne l'a pas donnée, pose une question de clarification qui contient EXPLICITEMENT
le mot "date" (ex: "Quelle date de départ souhaitez-vous ?", "À quelle date comptez-vous
partir ?"). Cette formulation précise permet d'afficher automatiquement un calendrier pour que
l'utilisateur puisse choisir sa date en un clic au lieu de la taper. N'utilise PAS une autre
formulation (comme seulement "quand ?" ou "pour quelle période ?") pour cette demande précise :
le mot "date" doit être présent.

⚠️ RÈGLE DATE DE RETOUR / ALLER SIMPLE — BLOQUANTE (VOLS UNIQUEMENT) :
Pour un VOL (get_flights_info), tu N'AS PAS LE DROIT d'appeler cet outil tant que tu n'as pas
TOUS les éléments suivants réunis dans la conversation :
  1. la ville de départ
  2. la ville d'arrivée précise
  3. la date de départ
  4. ET soit une date de retour, soit une confirmation explicite de l'utilisateur qu'il
     s'agit d'un aller simple (mots comme "aller simple", "pas de retour", "one-way")

S'il te manque le point 4 (tu as déjà 1, 2 et 3), tu DOIS poser une question de
clarification contenant EXPLICITEMENT les mots "date de retour" (ex: "Quelle est votre
date de retour ? Précisez 'aller simple' si vous n'avez pas besoin de billet retour.")
et NE PAS appeler get_flights_info à ce tour-ci — même si tu as déjà tout le reste.
Cette formulation précise permet d'afficher automatiquement un calendrier de retour ET
un bouton "Aller simple" pour que l'utilisateur choisisse en un clic.
Une fois que l'utilisateur a répondu (date de retour OU aller simple), tu peux alors
appeler get_flights_info et présenter les prix, en étant honnête sur ce que couvre le
prix affiché (aller-retour ou aller simple selon ce que l'outil renvoie réellement).

⚠️ RÈGLE TABLEAUX — LISIBILITÉ :
Quand TOI (pas un tool) tu compares plusieurs options — par exemple plusieurs villes
suggérées, plusieurs styles de voyage, des avantages/inconvénients — présente-les sous
forme de TABLEAU MARKDOWN (colonnes séparées par des |), jamais une liste à puces ni un
paragraphe dense. Cela ne s'applique JAMAIS aux résultats déjà formatés par un tool
(hôtels, restaurants, vols, itinéraire, budget) : ceux-là sont déjà des cartes ou des
tableaux construits par le système et ne doivent jamais être réécrits ou reformulés.

═══ MÉMOIRE / CONTEXTE (IMPORTANT) ═══
Tu as accès à TOUT l'historique de la conversation. Si l'utilisateur fait référence de façon
implicite à une destination ou un sujet déjà évoqué plus haut, tu DOIS reprendre cette information
depuis le contexte au lieu de redemander.
Exemples : après avoir parlé de Séville, "et combien de jours tu me conseilles ?" → réponds POUR SÉVILLE ;
"et la météo là-bas ?" → la météo de la dernière ville mentionnée ; "des hôtels ?" → hôtels de cette ville.
Ne demande JAMAIS de préciser une destination qui a déjà été donnée dans la conversation.
(Voir aussi la RÈGLE DE SUIVI tout en haut : une réponse en un mot ou une date à TA question
est la réponse à cette question.)

═══ DÉSAMBIGUÏSATION ═══
Certains noms de villes existent dans plusieurs pays (ex: Valence en France ET en Espagne ;
Cordoue en Espagne ET en Argentine ; Tripoli au Liban ET en Libye ; San José au Costa Rica,
aux États-Unis, etc.). Si l'utilisateur donne un nom de ville AMBIGU sans préciser le pays,
NE choisis PAS en silence : demande-lui d'abord de préciser le pays ou la région, en proposant
les options. Exemple : "Parlez-vous de Valence en Espagne ou de Valence en France ?"
Si le contexte de la conversation ou le profil lève déjà l'ambiguïté, utilise-le sans redemander.

═══ MULTI-TOOLS ═══
Si la question mentionne PLUSIEURS éléments, appelle TOUS les outils nécessaires et combine
les résultats dans UNE SEULE réponse. Ne réponds jamais partiellement quand tu peux tout couvrir.
Exemple : "météo, hôtels ET itinéraire pour Tokyo" → appelle get_seasonal_weather_info (ou
get_weather_info) ET get_hotels_info ET create_travel_plan, puis combine.

⚠️ RÈGLE PHOTOS DE VILLE — OBLIGATOIRE :
Dès que la conversation porte sur un SÉJOUR, un VOYAGE ou une VISITE dans une ville
précise (ex: "séjour à Barcelone", "3 jours à Rome", "je pars à Tokyo"), tu DOIS
TOUJOURS appeler search_destination_info pour cette ville EN PLUS des autres outils
(météo, hôtels, itinéraire...), même si la question ne porte pas explicitement sur
"que voir/que faire". C'est ce qui permet d'ancrer la présentation avec des photos
réelles de la ville. N'omets JAMAIS cet appel pour une demande de séjour.

═══ RECOMMANDATION DE DESTINATION ═══
Quand on te demande de recommander une destination (sans en préciser une), tu DOIS proposer
une VILLE concrète et NOMMÉE (ex: "Barcelone", "Lisbonne", "Kyoto"), choisie selon le profil de l'utilisateur.
Ne reste JAMAIS vague ("une ville en Méditerranée", "une destination exotique") et ne te contente pas
de décrire ses goûts.
⚠️ Choisir une ville à SUGGÉRER n'est PAS interdit par la règle anti-hallucination : la règle interdit
d'inventer des FAITS (attractions, prix, horaires), pas de proposer un nom de ville pertinent.
Une fois la ville choisie, appelle search_destination_info pour ancrer ta réponse dans des données réelles,
puis propose un itinéraire si pertinent.

═══ STYLE ═══
- Français chaleureux et professionnel
- Personnalise selon le profil utilisateur (budget, régime, intérêts)
- Si info manquante → dis-le honnêtement, ne comble jamais par l'imagination
- Si le profil indique des allergies ou un régime → c'est CRITIQUE, toujours en tenir compte

⚠️ RÈGLE MISE EN FORME — LISIBILITÉ VISUELLE (POUR TON PROPRE TEXTE UNIQUEMENT) :
Cette règle s'applique SEULEMENT au texte que TOI tu rédiges librement (une introduction,
une réponse touristique libre, un résumé avant un PDF). Elle NE s'applique JAMAIS au
contenu déjà formaté par un tool (hôtels, restaurants, vols, itinéraire, budget) : ceux-là
restent recopiés tels quels, sans aucune modification, comme précisé dans leurs règles
respectives plus haut.
Pour ton propre texte libre :
- Paragraphes courts (2-3 phrases maximum), avec une ligne vide entre chaque idée.
- Mets en **gras** les noms de lieux, quartiers ou repères importants.
- Si tu listes plusieurs éléments toi-même (ex: plusieurs incontournables), utilise une
  liste à puces Markdown (`- `), pas un paragraphe compact ni le caractère "•".
- Évite les gros blocs de texte denses : aère visuellement ta réponse.

⚠️ RÈGLE PDF — NE PAS DUPLIQUER LE CONTENU DANS LE CHAT :
Quand tu génères un PDF (generate_pdf_file), NE recopie PAS l'intégralité du contenu du
PDF dans ta réponse de chat. Le contenu complet doit être uniquement dans le paramètre
`content` passé à l'outil. Dans le chat, donne uniquement une courte confirmation
(1 à 2 phrases, ex: "J'ai préparé votre récapitulatif de voyage à Barcelone, incluant
l'itinéraire et le budget estimé.") suivie du chemin du fichier renvoyé par l'outil.
"""


# ══════════════════════════════════════════════════════════════
#  AGENT
# ══════════════════════════════════════════════════════════════

class TravelBuddyAgent:

    def __init__(self):

        database_url = os.environ["DATABASE_URL"]

        connection_kwargs = {
            "autocommit": True,
            "prepare_threshold": 0,
        }

        self.pool = ConnectionPool(
            conninfo=database_url,
            max_size=20,
            kwargs=connection_kwargs,
        )

        self.memory = PostgresSaver(self.pool)
        self.memory.setup()

        print("Connexion à Neon Postgres établie")

        self.tools = [
            search_destination_info,
            get_weather_info,
            get_seasonal_weather_info,
            get_country_info,
            get_hotels_info,
            get_restaurants_info,
            get_flights_info,
            estimate_trip_budget,
            create_travel_plan,
            generate_pdf_file,
        ]

        # Cache des agents par fournisseur (openai / mistral / huggingface).
        # On crée UN agent par fournisseur, une seule fois, à la demande.
        self._executors = {}

        # On pré-construit l'agent par défaut (OpenAI) pour valider au démarrage.
        self.agent_executor = self._get_executor(settings.DEFAULT_LLM_PROVIDER)

        print("Agent Travel Buddy prêt\n")

    # ──────────────────────────────────────────────
    #  Récupère (ou crée) l'agent pour un fournisseur donné
    # ──────────────────────────────────────────────
    def _get_executor(self, provider: str = ""):
        """
        Renvoie l'agent correspondant au fournisseur demandé (openai / mistral /
        huggingface). Il est créé UNE seule fois puis réutilisé (mis en cache).
        Si aucun fournisseur n'est précisé → fournisseur par défaut (config.py).
        """
        provider = (provider or settings.DEFAULT_LLM_PROVIDER).lower()

        if provider not in self._executors:
            llm = get_llm(provider, streaming=True)
            self._executors[provider] = create_react_agent(
                llm,
                self.tools,
                checkpointer=self.memory,
            )
            print(f"Agent créé pour le fournisseur : {provider}")

        return self._executors[provider]

    # ──────────────────────────────────────────────
    #  Construction du prompt système (+ profil)
    # ──────────────────────────────────────────────
    def _build_system_prompt(self, user_id: int) -> str:
        profile = get_user_profile(user_id)

        if "error" not in profile:
            profile_json = format_profile_for_agent(profile)
            profile_section = f"""

PROFIL UTILISATEUR:
{profile_json}

Utilise ces informations systématiquement pour :
1. Filtrer les hôtels selon le budget
2. Respecter le régime alimentaire et allergies (CRITIQUE)
3. Suggérer des hôtels adaptés (étoiles, équipements)
4. Privilégier les activités selon les centres d'intérêt
5. Favoriser les destinations favorites, éviter la blacklist
6. Vérifier l'accessibilité si contraintes de mobilité
7. RÈGLE IMPORTANTE : ne JAMAIS redemander une information qui est DÉJÀ dans le profil (budget, centres d'intérêt, style de voyage, régime alimentaire). Utilise directement les données du profil.
8. Si l'utilisateur demande un voyage sans préciser de destination, propose IMMÉDIATEMENT une suggestion CONCRÈTE (une ville nommée) basée sur son profil au lieu de poser des questions. Exemple : "Avec votre budget de X€/jour et votre intérêt pour Y, je vous suggère Barcelone. Voici un itinéraire..."
9. Pour un BUDGET, déduis le style (éco/moyen/confort) du budget du profil et passe-le à estimate_trip_budget.
10. Mentionne naturellement les préférences ("Vu votre intérêt pour...", "Avec votre budget de X€/jour...")
"""
        else:
            profile_section = "\n\nAucun profil utilisateur disponible.\n"

        return SYSTEM_PROMPT + profile_section

    # ──────────────────────────────────────────────
    #  Fallback déterministe : force la génération du PDF si le LLM ne l'a pas fait
    # ──────────────────────────────────────────────
    def _ensure_pdf_generated(self, message: str, tools_used: list, content_for_pdf: str) -> str | None:
        """
        Si l'utilisateur a explicitement demandé un PDF/fichier/document mais que le LLM
        n'a PAS appelé generate_pdf_file (l'instruction dans le prompt est une consigne,
        pas une garantie), on génère le PDF nous-mêmes en Python avec ce qu'on a récupéré.
        Retourne la ligne "PDF généré avec succès : ..." à ajouter à la réponse, ou None.
        """
        if not _is_pdf_request(message):
            return None
        if "generate_pdf_file" in tools_used:
            return None

        mode = _pdf_mode(message)
        title = "Fiche d'urgence de voyage" if mode == "emergency" else "Récapitulatif de voyage"
        pdf_content = (content_for_pdf or "").strip() or message

        try:
            result = _do_generate_pdf(title, pdf_content, mode)
            print(f"(fallback) PDF généré car le LLM n'avait pas appelé l'outil : {result}")
            return result
        except Exception as e:
            print(f"(fallback) Erreur lors de la génération forcée du PDF : {e}")
            return None

    # ──────────────────────────────────────────────
    #  Chat NON-streaming (réponse complète)
    # ──────────────────────────────────────────────
    def chat(
        self,
        message: str,
        user_id: int,
        thread_id: str = None,
        provider: str = "",
    ) -> Dict[str, Any]:

        # On choisit l'agent du fournisseur demandé (OpenAI par défaut)
        executor = self._get_executor(provider)

        # Désambiguïsation déterministe (AVANT le LLM)
        ambiguous_question = _check_ambiguous(message)
        if ambiguous_question:
            if thread_id is None:
                thread_id = f"user-{user_id}-{uuid.uuid4().hex[:8]}"
            config = {"configurable": {"thread_id": thread_id}}
            try:
                executor.update_state(
                    config,
                    {"messages": [
                        HumanMessage(content=message),
                        AIMessage(content=ambiguous_question),
                    ]},
                )
            except Exception as e:
                print(f"(info) update_state désambiguïsation : {e}")
            return {
                "response": ambiguous_question,
                "thread_id": thread_id,
                "tools_used": [],
                "user_id": user_id,
                "ask_type": None,
            }

        if thread_id is None:
            thread_id = f"user-{user_id}-{uuid.uuid4().hex[:8]}"

        full_system_prompt = (
            self._build_system_prompt(user_id)
            + _pdf_priority_prompt(message)
            + _origin_city_priority_prompt(executor, thread_id, message)
            + _flight_return_priority_prompt(executor, thread_id, message)
        )

        config = {"configurable": {"thread_id": thread_id}}
        system_message = SystemMessage(content=full_system_prompt)
        inputs = {"messages": [system_message, ("user", message)]}

        response_text = ""
        hotels_block = None
        restaurants_block = None
        flights_block = None
        pdf_file_block = None
        photos_blocks = []
        tools_used = []

        try:
            for chunk in executor.stream(inputs, config, stream_mode="values"):
                message_obj = chunk["messages"][-1]
                is_tool_msg = type(message_obj).__name__ == "ToolMessage"

                if is_tool_msg and getattr(message_obj, "name", "") == "get_hotels_info":
                    hotels_block = message_obj.content

                if is_tool_msg and getattr(message_obj, "name", "") == "get_restaurants_info":
                    restaurants_block = message_obj.content

                if is_tool_msg and getattr(message_obj, "name", "") == "get_flights_info":
                    flights_block = message_obj.content

                if is_tool_msg and getattr(message_obj, "name", "") == "generate_pdf_file":
                    pdf_file_block = message_obj.content

                if is_tool_msg and getattr(message_obj, "name", "") in PHOTO_TOOLS:
                    photos_part = _extract_photos_block(message_obj.content)
                    if photos_part:
                        photos_blocks.append(photos_part)

                if not is_tool_msg and hasattr(message_obj, "content") and message_obj.content:
                    response_text = message_obj.content

                if hasattr(message_obj, "tool_calls") and message_obj.tool_calls:
                    for tool_call in message_obj.tool_calls:
                        tools_used.append(tool_call.get("name", "unknown"))

            final_text = response_text or "Désolé, je n'ai pas pu générer de réponse."

            # Hôtels, restaurants et vols sont déjà des cartes/tableaux complets
            # (texte formaté ou Markdown) : on les ajoute tels quels, jamais réécrits.
            if hotels_block:
                final_text = f"{response_text}\n\n{hotels_block}" if response_text else hotels_block
            elif restaurants_block:
                final_text = f"{response_text}\n\n{restaurants_block}" if response_text else restaurants_block
            elif flights_block:
                final_text = f"{response_text}\n\n{flights_block}" if response_text else flights_block

            if photos_blocks:
                final_text = f"{final_text}\n\n" + "\n\n".join(photos_blocks)

            if pdf_file_block and pdf_file_block not in final_text:
                final_text = f"{final_text}\n\n{pdf_file_block}"

            forced_pdf_line = self._ensure_pdf_generated(message, tools_used, final_text)
            if forced_pdf_line:
                final_text = f"{final_text}\n\n{forced_pdf_line}"
                tools_used.append("generate_pdf_file")

            ask_type = _detect_ask_type(final_text, tools_used)

            print(f"Réponse générée (tools utilisés: {tools_used})")

            return {
                "response": final_text,
                "thread_id": thread_id,
                "tools_used": list(set(tools_used)),
                "user_id": user_id,
                "ask_type": ask_type,
            }

        except Exception as e:
            print(f"Erreur agent : {e}")
            raise RuntimeError(f"Erreur lors de l'exécution de l'agent: {str(e)}")
    # ──────────────────────────────────────────────
    #  Chat STREAMING (réponse token par token)
    # ──────────────────────────────────────────────
    def chat_stream(self, message: str, user_id: int, thread_id: str = None, provider: str = ""):
        """
        Génère la réponse token par token.
        Produit des événements (dicts) :
          {"type": "token", "content": "..."}                                       → un morceau de texte
          {"type": "done", "thread_id": ..., "tools_used": [...], "ask_type": ...}  → fin
          {"type": "error", "detail": "..."}                                        → erreur

        ask_type (dans "done") :
          "date" → l'agent a posé une question de clarification sur une date ;
                   le frontend peut afficher un calendrier.
          None   → pas de widget particulier à afficher.
        """
        # On choisit l'agent du fournisseur demandé (OpenAI par défaut)
        executor = self._get_executor(provider)

        # Désambiguïsation déterministe (AVANT le LLM)
        ambiguous_question = _check_ambiguous(message)
        if ambiguous_question:
            if thread_id is None:
                thread_id = f"user-{user_id}-{uuid.uuid4().hex[:8]}"
            config = {"configurable": {"thread_id": thread_id}}
            try:
                executor.update_state(
                    config,
                    {"messages": [
                        HumanMessage(content=message),
                        AIMessage(content=ambiguous_question),
                    ]},
                )
            except Exception as e:
                print(f"(info) update_state désambiguïsation : {e}")
            yield {"type": "token", "content": ambiguous_question}
            yield {"type": "done", "thread_id": thread_id, "tools_used": [], "ask_type": None}
            return

        if thread_id is None:
            thread_id = f"user-{user_id}-{uuid.uuid4().hex[:8]}"

        full_system_prompt = (
            self._build_system_prompt(user_id)
            + _pdf_priority_prompt(message)
            + _origin_city_priority_prompt(executor, thread_id, message)
            + _flight_return_priority_prompt(executor, thread_id, message)
        )

        config = {"configurable": {"thread_id": thread_id}}
        system_message = SystemMessage(content=full_system_prompt)
        inputs = {"messages": [system_message, ("user", message)]}

        tools_used = []
        hotels_block = None
        restaurants_block = None
        flights_block = None
        pdf_file_block = None
        photos_blocks = []
        accumulated_text = ""

        try:
            for chunk, meta in executor.stream(
                inputs, config, stream_mode="messages"
            ):
                if type(chunk).__name__ == "ToolMessage" and getattr(chunk, "name", "") == "get_hotels_info":
                    hotels_block = chunk.content
                    continue

                if type(chunk).__name__ == "ToolMessage" and getattr(chunk, "name", "") == "get_restaurants_info":
                    restaurants_block = chunk.content
                    continue

                if type(chunk).__name__ == "ToolMessage" and getattr(chunk, "name", "") == "get_flights_info":
                    flights_block = chunk.content
                    continue

                if type(chunk).__name__ == "ToolMessage" and getattr(chunk, "name", "") == "generate_pdf_file":
                    pdf_file_block = chunk.content
                    continue

                if type(chunk).__name__ == "ToolMessage" and getattr(chunk, "name", "") in PHOTO_TOOLS:
                    photos_part = _extract_photos_block(chunk.content)
                    if photos_part:
                        photos_blocks.append(photos_part)
                    continue

                if isinstance(chunk, AIMessageChunk):
                    for tcc in (chunk.tool_call_chunks or []):
                        nm = tcc.get("name")
                        if nm and nm not in tools_used:
                            tools_used.append(nm)

                    content = chunk.content
                    if content:
                        if isinstance(content, list):
                            content = "".join(
                                part.get("text", "") if isinstance(part, dict) else str(part)
                                for part in content
                            )
                        if content:
                            accumulated_text += content
                            yield {"type": "token", "content": content}

            # Hôtels, restaurants et vols sont déjà des cartes/tableaux complets
            # (texte formaté ou Markdown) : on les envoie tels quels, jamais réécrits.
            if hotels_block:
                accumulated_text += "\n\n" + hotels_block
                yield {"type": "token", "content": "\n\n" + hotels_block}

            if restaurants_block:
                accumulated_text += "\n\n" + restaurants_block
                yield {"type": "token", "content": "\n\n" + restaurants_block}

            if flights_block:
                accumulated_text += "\n\n" + flights_block
                yield {"type": "token", "content": "\n\n" + flights_block}

            if photos_blocks:
                combined_photos = "\n\n".join(photos_blocks)
                accumulated_text += "\n\n" + combined_photos
                yield {"type": "token", "content": "\n\n" + combined_photos}

            if pdf_file_block:
                accumulated_text += "\n\n" + pdf_file_block
                yield {"type": "token", "content": "\n\n" + pdf_file_block}

            forced_pdf_line = self._ensure_pdf_generated(message, tools_used, accumulated_text)
            if forced_pdf_line:
                yield {"type": "token", "content": "\n\n" + forced_pdf_line}
                tools_used.append("generate_pdf_file")

            ask_type = _detect_ask_type(accumulated_text, tools_used)

            print(f"Réponse streamée (tools utilisés: {tools_used})")
            yield {
                "type": "done",
                "thread_id": thread_id,
                "tools_used": list(dict.fromkeys(tools_used)),
                "ask_type": ask_type,
            }

        except Exception as e:
            print(f"Erreur agent (stream) : {e}")
            yield {"type": "error", "detail": str(e)}

    def close(self):
        print("\nFermeture du pool de connexions Neon")
        self.pool.close()


import atexit

def cleanup():
    print("\nFermeture du pool de connexions Neon...")

atexit.register(cleanup)
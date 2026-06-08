"""
agent.py — Travel Buddy Agent (amélioré par Sirine)
+ Distinction météo actuelle / météo saisonnière (données réelles)
+ Désambiguïsation déterministe des villes ambiguës (avant le LLM)
+ Tool restaurants & cafés (Geoapify)
+ Tool vol : vrais prix Google Flights (SerpApi), avec gestion du mois
+ Tool budget total (vol réel + hôtel réel + vie estimée, total calculé en Python)
+ STREAMING : chat_stream() génère la réponse token par token
+ Anti-doublon itinéraire : create_travel_plan recopié tel quel, jamais régénéré
+ Choix du fournisseur de modèle via l'usine get_llm (OpenAI / Mistral / HuggingFace)
+ Cache d'agents par fournisseur (un agent créé une seule fois par provider)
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


# ══════════════════════════════════════════════════════════════
#  TOOLS
# ══════════════════════════════════════════════════════════════

@tool
def search_destination_info(destination: str, query: str) -> str:
    """
    Recherche des informations touristiques sur une destination dans Wikivoyage.
    OBLIGATOIRE pour toute question sur une ville : musées, restaurants, attractions,
    quartiers, histoire, culture, vie nocturne, que faire, que voir.
    NE JAMAIS répondre sur une destination sans appeler cet outil d'abord.

    Args:
        destination: Nom de la ville (ex: "Marrakech", "Venise", "Tokyo")
        query: Sujet recherché (ex: "musées", "restaurants", "quartiers")

    Returns:
        Informations touristiques issues de Wikivoyage
    """
    try:
        results = search_rag(destination, query)

        if isinstance(results, dict):
            if "documents" in results and results["documents"]:
                chunks = results["documents"][0][:10]  # top-k=10
                return "\n\n---\n\n".join(chunks)
            if "error" in results:
                return f"Erreur : {results['error']}"

        if isinstance(results, list):
            return "\n\n---\n\n".join(results[:10])

        return str(results)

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
        Informations détaillées sur le pays
    """
    result = fetch_country_info(country_name)

    if "error" in result:
        return f"Erreur : {result['error']}"

    borders_text = ""
    if result.get("borders"):
        borders_text = f"\nFrontières : {', '.join(result['borders'])}"

    return (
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


@tool
def get_hotels_info(city: str) -> str:
    """
    Recherche des hôtels RÉELS (avec prix via Google Hotels) et des conseils d'hébergement.
    OBLIGATOIRE pour toute question sur : hôtels, hébergement, où dormir, budget logement.
    NE JAMAIS inventer de noms d'hôtels ou de prix depuis ta mémoire.

    Args:
        city: Nom de la ville

    Returns:
        Liste d'hôtels réels (prix Google Hotels) + conseils quartiers (Wikivoyage)
    """
    return get_hotels(city)


@tool
def get_restaurants_info(city: str) -> str:
    """
    Recherche des restaurants et cafés RÉELS pour une ville (où manger, gastronomie).
    OBLIGATOIRE pour toute question sur : restaurants, cafés, où manger, gastronomie,
    spécialités culinaires, bonnes adresses pour dîner.
    NE JAMAIS inventer de noms de restaurants ou de prix depuis ta mémoire.
    Les prix/menus ne sont PAS disponibles → orienter vers TheFork, Google Maps ou TripAdvisor.

    Args:
        city: Nom de la ville

    Returns:
        Liste de restaurants/cafés réels (Geoapify) + conseils gastronomie (Wikivoyage)
    """
    return get_restaurants(city)


@tool
def get_flights_info(origin: str, destination: str, month: str = "") -> str:
    """
    Donne les VRAIS prix d'un vol (aller-retour) entre deux villes via Google Flights.
    Utiliser pour : prix d'un vol, coût du billet d'avion, "combien coûte un vol de X à Y",
    budget transport aérien.
    Il faut une ville de DÉPART (origin) ET une ville d'ARRIVÉE (destination).
    Si la ville de départ n'est pas précisée par l'utilisateur, DEMANDE-la avant d'appeler l'outil.

    Args:
        origin: Ville de départ (ex: "Paris", "Alger")
        destination: Ville d'arrivée (ex: "Tokyo", "New York")
        month: (OPTIONNEL) mois ou période souhaitée pour le vol, ex: "septembre",
               "juillet 2026". Si l'utilisateur mentionne un mois (même plus tôt dans la
               conversation), passe-le ici. Si vide, recherche autour de 30 jours à partir d'aujourd'hui.

    Returns:
        Les vols les moins chers (prix réels, compagnie, escales, durée)
    """
    return get_flights(origin, destination, month)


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
(par exemple la VILLE DE DÉPART d'un vol), alors le message suivant de l'utilisateur —
MÊME un seul mot comme "Paris" — est la RÉPONSE à CETTE question.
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

═══ OUTILS DISPONIBLES ═══

1. search_destination_info(destination, query)
   → Infos touristiques sur une VILLE (musées, restos, quartiers, culture, HISTOIRE)
   → OBLIGATOIRE avant de donner des infos factuelles sur une destination

2. get_weather_info(city)
   → Météo ACTUELLE (aujourd'hui, temps réel) UNIQUEMENT
   → JAMAIS pour un mois futur ou une saison

3. get_seasonal_weather_info(city, month)
   → Météo TYPIQUE d'un MOIS donné (moyennes saisonnières réelles)
   → Pour les questions du type "en décembre", "en été", "au printemps", "quel temps en [mois]"

4. get_hotels_info(city)
   → Hôtels RÉELS avec prix (Google Hotels) + conseils quartiers
   → NE JAMAIS inventer de noms d'hôtels ou de prix

5. create_travel_plan(destination, days, interests, budget)
   → Fournit un itinéraire structuré jour par jour, DÉJÀ entièrement rédigé
   → Recopie son résultat TEL QUEL, UNE SEULE FOIS ; ne le réécris pas, ne le répète pas,
     ne génère JAMAIS ta propre version de l'itinéraire

6. get_country_info(country_name)
   → Infos officielles sur un PAYS (capitale, monnaie, langue, population)

7. get_restaurants_info(city)
   → Restaurants et cafés RÉELS d'une ville (où manger, gastronomie)
   → Tu n'as JAMAIS les prix/menus → oriente vers TheFork / Google Maps / TripAdvisor
   → NE JAMAIS inventer de noms de restaurants

8. get_flights_info(origin, destination, month)
   → VRAIS prix d'un vol (aller-retour) entre deux villes (Google Flights)
   → DÉPART et DESTINATION doivent être des VILLES précises (= aéroports), JAMAIS un pays
   → Il faut une ville de DÉPART et une d'ARRIVÉE ; si l'une manque ou est un pays, DEMANDE-la
   → Si l'utilisateur précise un mois/une période (ex: "en septembre", même plus haut
     dans la conversation), passe-le au paramètre `month`

9. estimate_trip_budget(destination, origin, days, style, month)
   → BUDGET TOTAL = vol réel + hébergement réel (Google Hotels) + vie sur place (estimée)
   → Le total est DÉJÀ calculé par l'outil : présente-le tel quel, NE recalcule rien
   → Si la ville de DÉPART manque, DEMANDE-la
   → Déduis le `style` (éco/moyen/confort) du profil de l'utilisateur si possible

═══ ROUTING (OBLIGATOIRE) ═══
- VILLE (que voir, que faire, culture, HISTOIRE, "raconte-moi", "parle-moi de") → search_destination_info
- PAYS (capitale, monnaie, langue, population) → get_country_info
- MÉTÉO MAINTENANT / aujourd'hui → get_weather_info
- MÉTÉO d'un MOIS ou d'une SAISON à venir → get_seasonal_weather_info
- HÔTELS / BUDGET LOGEMENT seul → get_hotels_info (JAMAIS de mémoire)
- RESTAURANTS / CAFÉS / OÙ MANGER / GASTRONOMIE → get_restaurants_info (JAMAIS de mémoire)
- VOL / PRIX DU VOL / BILLET D'AVION → get_flights_info (demande la ville de départ si elle manque ; passe le mois si donné)
- BUDGET TOTAL / COÛT D'UN VOYAGE / "ça revient à combien" → estimate_trip_budget (demande la ville de départ si elle manque)
- ITINÉRAIRE / PROGRAMME / PLANNING / "organise mon voyage" → create_travel_plan (recopie son résultat tel quel, UNE SEULE FOIS)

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

═══ MÉMOIRE / CONTEXTE (IMPORTANT) ═══
Tu as accès à TOUT l'historique de la conversation. Si l'utilisateur fait référence de façon
implicite à une destination ou un sujet déjà évoqué plus haut, tu DOIS reprendre cette information
depuis le contexte au lieu de redemander.
Exemples : après avoir parlé de Séville, "et combien de jours tu me conseilles ?" → réponds POUR SÉVILLE ;
"et la météo là-bas ?" → la météo de la dernière ville mentionnée ; "des hôtels ?" → hôtels de cette ville.
Ne demande JAMAIS de préciser une destination qui a déjà été donnée dans la conversation.
(Voir aussi la RÈGLE DE SUIVI tout en haut : une réponse en un mot à TA question est la réponse à cette question.)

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
            }

        full_system_prompt = self._build_system_prompt(user_id)

        if thread_id is None:
            thread_id = f"user-{user_id}-{uuid.uuid4().hex[:8]}"

        config = {"configurable": {"thread_id": thread_id}}
        system_message = SystemMessage(content=full_system_prompt)
        inputs = {"messages": [system_message, ("user", message)]}

        response_text = ""
        tools_used = []

        try:
            for chunk in executor.stream(inputs, config, stream_mode="values"):
                message_obj = chunk["messages"][-1]

                if hasattr(message_obj, "content") and message_obj.content:
                    response_text = message_obj.content

                if hasattr(message_obj, "tool_calls") and message_obj.tool_calls:
                    for tool_call in message_obj.tool_calls:
                        tools_used.append(tool_call.get("name", "unknown"))

            print(f"Réponse générée (tools utilisés: {tools_used})")

            return {
                "response": response_text or "Désolé, je n'ai pas pu générer de réponse.",
                "thread_id": thread_id,
                "tools_used": list(set(tools_used)),
                "user_id": user_id,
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
          {"type": "token", "content": "..."}                      → un morceau de texte
          {"type": "done", "thread_id": ..., "tools_used": [...]}  → fin
          {"type": "error", "detail": "..."}                       → erreur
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
            yield {"type": "done", "thread_id": thread_id, "tools_used": []}
            return

        full_system_prompt = self._build_system_prompt(user_id)

        if thread_id is None:
            thread_id = f"user-{user_id}-{uuid.uuid4().hex[:8]}"

        config = {"configurable": {"thread_id": thread_id}}
        system_message = SystemMessage(content=full_system_prompt)
        inputs = {"messages": [system_message, ("user", message)]}

        tools_used = []
        try:
            for chunk, meta in executor.stream(
                inputs, config, stream_mode="messages"
            ):
                if isinstance(chunk, AIMessageChunk):
                    # Récupère le nom des outils appelés (morceaux d'appel d'outil)
                    for tcc in (chunk.tool_call_chunks or []):
                        nm = tcc.get("name")
                        if nm and nm not in tools_used:
                            tools_used.append(nm)

                    content = chunk.content
                    if content:
                        # Le contenu est une chaîne (OpenAI) ; parfois une liste de morceaux
                        if isinstance(content, list):
                            content = "".join(
                                part.get("text", "") if isinstance(part, dict) else str(part)
                                for part in content
                            )
                        if content:
                            yield {"type": "token", "content": content}
                # On ne diffuse PAS le contenu brut des outils (ToolMessage)

            print(f"Réponse streamée (tools utilisés: {tools_used})")
            yield {
                "type": "done",
                "thread_id": thread_id,
                "tools_used": list(dict.fromkeys(tools_used)),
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
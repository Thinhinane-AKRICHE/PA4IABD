# ✈️ TravelBuddy — Assistant Voyage IA

Application full-stack d'assistant de voyage conversationnel : un agent **LangGraph** multi-outils (météo, hôtels, vols, restaurants, budget, itinéraires RAG-augmentés) exposé via une **API FastAPI** avec authentification, et consommé par un frontend **Next.js**. Déployée sur AWS (ECS Fargate + Amplify).

---

## Table des matières

1. [Aperçu](#aperçu)
2. [Architecture](#architecture)
3. [Stack technique](#stack-technique)
4. [Structure du projet](#structure-du-projet)
5. [Installation & setup](#installation--setup)
6. [Variables d'environnement](#variables-denvironnement)
7. [Outils de l'agent](#outils-de-lagent)
8. [API — endpoints](#api--endpoints)
9. [Base de données](#base-de-données)
10. [Frontend](#frontend)
11. [Exemples d'utilisation](#exemples-dutilisation)
12. [Déploiement](#déploiement)
13. [Limitations connues](#limitations-connues)
14. [Licence](#licence)

---

## Aperçu

L'utilisateur crée un compte, discute avec l'agent en langage naturel pour planifier un voyage (destination, dates, budget, centres d'intérêt), et reçoit des réponses **streamées** enrichies de vraies données (prix de vols/hôtels, météo, infos pays, photos, restaurants), avec possibilité de générer un **PDF d'itinéraire** et de sauvegarder ses voyages. L'agent tient compte du profil de voyage de l'utilisateur (régime alimentaire, style, budget habituel...) et de sa géolocalisation pour les requêtes « autour de moi ».

## Architecture

```mermaid
flowchart TD
    U[Utilisateur] --> FE["Frontend Next.js<br/>(chat, login, profil, voyages)"]
    FE -->|"JWT Bearer + SSE"| API["FastAPI<br/>/api/auth /api/chat /api/profile /api/voyages"]
    API --> AGENT["Agent LangGraph (ReAct)<br/>LLM: GPT-4.1-nano (OpenAI) / Mistral / HF"]
    AGENT --> RAG["RAG Wikivoyage<br/>(ChromaDB + OpenAI Embeddings)"]
    AGENT --> WEATHER["Météo<br/>(Open-Meteo)"]
    AGENT --> COUNTRY["Infos pays<br/>(RestCountries)"]
    AGENT --> HOTELS["Hôtels<br/>(SerpApi / Geoapify)"]
    AGENT --> FLIGHTS["Vols<br/>(SerpApi Google Flights)"]
    AGENT --> RESTOS["Restaurants<br/>(Geoapify / Google Places)"]
    AGENT --> BUDGET["Budget estimé<br/>(calcul Python)"]
    AGENT --> PDF["Génération PDF<br/>(ReportLab)"]
    API --> PG[("PostgreSQL<br/>users, profils, conversations, voyages")]
    AGENT -->|"mémoire de session"| PG
```

**Décisions déterministes autour du LLM** (dans `core/agent.py`) : avant/après l'appel au modèle, du code Python gère la désambiguïsation des villes homonymes, la détection des demandes de PDF, la réinjection du contexte (ville de départ, date de retour) quand l'utilisateur répond en un mot à une question de clarification, et le formatage des résultats d'outils (hôtels, vols, restaurants, PDF, photos) — ces blocs sont **ré-affichés tels quels**, jamais reformulés par le LLM, pour éviter toute hallucination de prix ou de liens.

### Zoom sur le RAG (Wikivoyage)

```
PDF/Article Wikivoyage → chunking (500 mots, overlap 50) → Embeddings (OpenAI text-embedding-3-small) → ChromaDB
                                                                                          ↑
                                                                            requête ciblée (destination + intérêts)
```

Pattern **Retrieve → Augment → Generate** : la ville est indexée automatiquement au premier appel (`ingest_destination`), avec cache négatif pour ne pas retenter les destinations sans article Wikivoyage.

---

## Stack technique

| Composant | Technologie |
|---|---|
| Backend | [FastAPI](https://fastapi.tiangolo.com/) (Python 3.11) |
| Orchestration agent | [LangGraph](https://github.com/langchain-ai/langgraph) (`create_react_agent`) |
| LLM principal | GPT-4.1-nano (OpenAI), Mistral et HuggingFace en alternative |
| Mémoire de conversation | `langgraph-checkpoint-postgres` (persistée en base) |
| RAG / Vector DB | [ChromaDB](https://www.trychroma.com/) + OpenAI Embeddings |
| Base de données | PostgreSQL (Neon en production) |
| Authentification | JWT (`python-jose`) + bcrypt (`passlib`) |
| Frontend | [Next.js 16](https://nextjs.org/) (React 19, TypeScript, Tailwind v4) |
| Météo | [Open-Meteo](https://open-meteo.com/) (gratuit, sans clé) |
| Infos pays | [RestCountries](https://restcountries.com/) (gratuit, sans clé) |
| Vols / hôtels / trends | [SerpApi](https://serpapi.com/) (Google Flights/Hotels/Trends) |
| Hôtels / restaurants / géocodage | [Geoapify](https://www.geoapify.com/) |
| Photos & lieux | [Google Places API](https://developers.google.com/maps/documentation/places/web-service) |
| Génération PDF | [ReportLab](https://www.reportlab.com/) |
| Déploiement backend | AWS ECS Fargate + ECR + EFS (persistance ChromaDB) |
| Déploiement frontend | AWS Amplify |

---

## Structure du projet

```
.
├── backend/
│   ├── main.py                      # Entrée FastAPI (CORS, routers, health check)
│   ├── core/
│   │   ├── agent.py                 # Orchestrateur LangGraph + logique déterministe
│   │   ├── llm_factory.py           # Sélection du LLM (openai/mistral/huggingface)
│   │   ├── config.py                # Settings (pydantic-settings)
│   │   ├── context.py, database.py, db_utils.py
│   ├── api/routes/
│   │   ├── auth.py                  # Register/login/me/logout (JWT)
│   │   ├── chat.py                  # Chat + streaming SSE + historique
│   │   ├── profile.py               # Profil de voyage utilisateur
│   │   └── voyages.py               # CRUD des voyages sauvegardés
│   ├── tools/                       # Les 10 outils appelables par l'agent (voir plus bas)
│   ├── db/
│   │   ├── init_database.sql        # Schéma PostgreSQL de référence
│   │   └── models.py, postgres_manager.py   # (legacy, non utilisé par l'API)
│   ├── scripts/                     # Scripts de maintenance (ingestion RAG, setup DB)
│   ├── utils/wikivoyage_loader.py   # Récupération d'articles Wikivoyage
│   ├── chroma_db/                   # Persistance locale ChromaDB (non versionné)
│   ├── generated_files/pdfs/        # PDFs générés (servis via /generated_files)
│   ├── Dockerfile
│   ├── task-definition.json         # Déploiement ECS Fargate
│   └── requirements.txt
├── frontend/
│   ├── src/app/
│   │   ├── chat/                    # Interface de chat (streaming, markdown, datepicker, géoloc)
│   │   ├── login/, signup/          # Authentification
│   │   ├── profile/                 # Édition du profil de voyage
│   │   ├── voyages/                 # Liste des voyages sauvegardés
│   │   ├── components/Sidebar.tsx   # Navigation + historique de conversations
│   │   └── lib/api.ts, types.ts     # Client API (JWT, SSE) + types partagés
│   ├── middleware.tsx                # Désactivé (JWT en localStorage, protection côté client)
│   └── Dockerfile
├── docker-compose.yml                # Postgres + pgAdmin + backend + frontend (dev local)
├── init_db.sh                        # Bootstrap de la base (attend Postgres, applique le schéma)
└── pgadmin/                           # Config pgAdmin pour le dev local
```

---

## Installation & setup

### Prérequis

- Docker + Docker Compose (recommandé), **ou** Python 3.11+ et Node.js 20+ en local
- Une clé API OpenAI
- Une clé API [Geoapify](https://www.geoapify.com/) (requise — hôtels/restaurants/géocodage)
- Optionnel mais recommandé : [SerpApi](https://serpapi.com/) (vols, prix hôtels réels), [Google Places](https://developers.google.com/maps/documentation/places/web-service) (photos)

### Option A — Docker Compose (recommandé)

```bash
git clone https://github.com/Thinhinane-AKRICHE/PA4IABD.git
cd PA4IABD
cp backend/.env.example backend/.env   # puis remplir les clés, voir tableau ci-dessous
docker compose up --build
```

- Backend : http://localhost:8000
- Frontend : http://localhost:3000
- pgAdmin : http://localhost:5050

Le schéma PostgreSQL (`backend/db/init_database.sql`) est appliqué automatiquement au premier démarrage du conteneur `postgres`.

### Option B — Setup manuel

**Backend :**

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate        # Windows
source .venv/bin/activate     # Linux/macOS
pip install -r requirements.txt
cp .env.example .env          # puis remplir les clés
uvicorn main:app --reload --port 8000
```

**Base de données** (si vous n'utilisez pas Docker) : créer une base PostgreSQL, définir `DATABASE_URL` dans `.env`, puis appliquer le schéma :

```bash
psql "$DATABASE_URL" -f backend/db/init_database.sql
```

**Frontend :**

```bash
cd frontend
npm install
npm run dev
```

---

## Variables d'environnement

À définir dans `backend/.env` :

| Variable | Requise | Description |
|---|---|---|
| `OPENAI_API_KEY` |  | LLM principal (GPT-4.1-nano) + embeddings RAG |
| `DATABASE_URL` |  | Connexion PostgreSQL (ex. Neon) |
| `JWT_SECRET_KEY` |  | Signature des tokens JWT |
| `GEOAPIFY_API_KEY` | | Géocodage, hôtels, restaurants |
| `GOOGLE_PLACES_API_KEY` | optionnel | Photos de lieux, recherche de restaurants par cuisine |
| `SERPAPI_API_KEY` | optionnel | Vrais prix vols/hôtels (SerpApi), tendances |
| `TICKETMASTER_API_KEY` | optionnel | Événements locaux (outil `trends`, non branché à l'agent actuellement) |
| `MISTRAL_API_KEY` / `MISTRAL_MODEL` | optionnel | Fournisseur LLM alternatif |
| `HF_TOKEN` / `HF_MODEL` | optionnel | Fournisseur LLM HuggingFace |
| `CHROMA_PERSIST_DIR` | optionnel | Répertoire de persistance ChromaDB (défaut `/app/chroma_db`) |
| `PUBLIC_BASE_URL` | optionnel | URL publique du backend, utilisée pour les liens de téléchargement PDF (défaut `http://localhost:8000`) |

> ⚠️ `backend/.env.example` ne liste que `OPENAI_API_KEY`, `DATABASE_URL` et `JWT_SECRET_KEY` — complétez avec les variables optionnelles ci-dessus selon les fonctionnalités souhaitées.

Côté frontend (`frontend/.env.local`) :

| Variable | Description |
|---|---|
| `NEXT_PUBLIC_API_URL` | URL de l'API backend (défaut `http://localhost:8000`) |

---

## Outils de l'agent

L'agent choisit dynamiquement quels outils appeler selon la question. Les 10 outils branchés dans `core/agent.py` :

| Outil | Source de données | Description |
|---|---|---|
| `search_destination_info` (RAG) | Wikivoyage + ChromaDB | Recherche sémantique dans les guides de voyage indexés |
| `get_weather_info` | Open-Meteo | Prévisions météo à court terme |
| `get_seasonal_weather_info` | Open-Meteo (archives) | Moyennes saisonnières par mois |
| `get_country_info` | RestCountries | Langue, monnaie, décalage horaire, visa, capitale (+ photo) |
| `get_hotels_info` | SerpApi → Geoapify → RAG (fallback en cascade) | Recherche d'hôtels avec prix et photos réels si disponibles |
| `get_flights_info` | SerpApi (Google Flights) | Prix de vols réels, résolution des villes en codes IATA |
| `get_restaurants_info` | Geoapify / Google Places | Restaurants avec note, prix, menu (scrapé), priorité à la géoloc utilisateur |
| `estimate_trip_budget` | Calcul Python (vols + hôtels réels + coût de vie estimé) | Budget total, jamais calculé par le LLM |
| `create_travel_plan` (itinéraire) | RAG + LLM dédié (GPT-4.1-nano) | Itinéraire jour par jour ancré dans Wikivoyage |
| `generate_pdf_file` | ReportLab | Génère un PDF téléchargeable de l'itinéraire |


Le profil utilisateur (`tools/profile.py`) n'est pas un « tool » appelé par le LLM : il est injecté directement dans le prompt système à chaque requête pour personnaliser les réponses (régime alimentaire, budget habituel, destinations favorites/évitées).

---

## API — endpoints

Authentification par **JWT Bearer** (`Authorization: Bearer <token>`, expiration 7 jours).

**`/api/auth`**
| Méthode | Route | Description |
|---|---|---|
| POST | `/register` | Crée un compte + profil de voyage par défaut, retourne un JWT |
| POST | `/login` | Vérifie les identifiants, retourne un JWT |
| GET | `/me` | Profil de l'utilisateur courant |
| POST | `/logout` | No-op côté serveur (le client supprime son token) |

**`/api/chat`**
| Méthode | Route | Description |
|---|---|---|
| POST | `/` | Tour de chat (réponse complète) |
| POST | `/stream` | Réponse en streaming (SSE) |
| POST | `/new` | Démarre un nouveau fil de conversation |
| GET | `/conversations` | Liste les conversations sauvegardées |
| GET | `/history/{thread_id}` | Historique complet d'un fil |
| DELETE | `/conversations/{thread_id}` | Supprime une conversation |

**`/api/profile`**
| Méthode | Route | Description |
|---|---|---|
| GET | `/{user_id}` | Profil de voyage complet |
| PUT | `/{user_id}` | Mise à jour partielle du profil |

**`/api/voyages`**
| Méthode | Route | Description |
|---|---|---|
| POST | `/` | Sauvegarde un voyage |
| GET | `/` | Liste des voyages de l'utilisateur |
| GET | `/{voyage_id}` | Détail d'un voyage |
| PUT | `/{voyage_id}` | Mise à jour partielle |
| DELETE | `/{voyage_id}` | Suppression |

**Divers** : `GET /` (message d'accueil), `GET /api/health` (statut API + connexion DB + stats du pool).

---

## Base de données

Schéma défini dans `backend/db/init_database.sql` :

- **`users`**, **`user_travel_profile`** — comptes et préférences de voyage (budget, style, régime alimentaire, transport, centres d'intérêt...)
- **`user_favorite_destinations`**, **`user_blacklist_destinations`** — destinations aimées/évitées
- **`conversations`**, **`conversation_messages`** — historique de chat (utilisé activement par l'API)
- **`trips`**, **`trip_hotels`**, **`trip_restaurants`**, **`trip_activities`** — modèle de voyage détaillé (JSONB), en grande partie remplacé côté frontend par une table `voyages` plus simple (voir [Limitations connues](#limitations-connues))
- **`search_history`**, **`weather_cache`**, **`countries_info`**, **`rag_documents`**, **`rag_chunks`** — tables de cache/analytics, non utilisées par le code actuel (les outils appellent les APIs en direct ; le RAG utilise ChromaDB, pas ces tables)

---

## Frontend

Application Next.js (React 19, App Router, TypeScript, Tailwind v4) :

- **`/login`, `/signup`** — authentification
- **`/chat`** — interface principale : réponses en streaming, rendu Markdown (tableaux vols/hôtels/budget, cartes photo), datepicker inline pour les questions de clarification (dates), géolocalisation navigateur pour les requêtes « autour de moi », liens de téléchargement PDF cliquables
- **`/profile`** — édition du profil de voyage
- **`/voyages`** — liste des voyages sauvegardés avec statut (à venir/en cours/terminé)

Le JWT est stocké en `localStorage` (pas de cookies) ; la protection des routes se fait **côté client** (chaque page vérifie l'authentification via `useEffect`), le middleware Next.js étant désactivé pour cette raison.

---

## Exemples d'utilisation

**Planification complète :**
```
> "Je veux 3 jours à Tokyo végétarien avec un budget de 600€"
→ L'agent appelle : RAG (Tokyo) + Météo + Pays (Japon) + Hôtels + Itinéraire + Budget + Profil
```

**Question ciblée météo :**
```
> "Quel temps fait-il à Lisbonne la semaine prochaine ?"
→ L'agent appelle uniquement : Météo
```

**Recherche d'hôtels :**
```
> "Trouve-moi un hôtel pas cher à Barcelone du 15 au 20 juillet"
→ L'agent appelle : Hôtels + Pays (Espagne)
```

**Recherche géolocalisée :**
```
> "Un bon restaurant italien près de moi"
→ Le frontend envoie les coordonnées GPS ; l'agent priorise la position réelle sur le géocodage du texte
```

**Génération de PDF :**
```
> "Génère-moi un PDF de mon itinéraire à Venise"
→ L'agent (ou un fallback Python si le LLM omet l'appel) génère un PDF téléchargeable via /generated_files
```

---

## Déploiement

- **Backend** : AWS ECS Fargate (région `eu-west-3`), image poussée sur ECR, secrets via AWS Secrets Manager, volume **EFS** pour la persistance de ChromaDB entre redéploiements. Un correctif force la résolution DNS en IPv4 (contournement d'un problème de connectivité IPv6 entre Fargate et Neon).
- **Frontend** : AWS Amplify.
- CORS configuré pour `http://localhost:3000` et le domaine Amplify de production.

---

## Limitations connues

- L'outil `trends` (Ticketmaster + Google Trends) n'est pas encore enregistré auprès de l'agent.
- Les routes `/api/voyages` utilisent une table `voyages` qui ne correspond pas exactement au schéma `trips` défini dans `init_database.sql` (schéma créé hors migration) — à harmoniser.
- `backend/db/models.py` / `postgres_manager.py` et `backend/scripts/setup_db.py` forment une couche SQLAlchemy legacy non utilisée par l'API (le vrai setup passe par `init_db.sh` + `init_database.sql`).

---

## Licence

MIT

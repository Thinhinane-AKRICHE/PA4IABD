"""
Module pour récupérer et formater le profil utilisateur depuis la base de données.
Aligné sur le schéma init_database.sql (version simplifiée).
"""

import os
import json
import psycopg2
from typing import Dict, Any
from dotenv import load_dotenv

load_dotenv()


def get_db_connection():
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise ValueError("DATABASE_URL non définie")
    try:
        conn = psycopg2.connect(
            database_url,
            connect_timeout=10,
            sslmode="prefer",
            keepalives=1,
            keepalives_idle=30,
            keepalives_interval=10,
            keepalives_count=5,
        )
        return conn
    except Exception as e:
        print(f"Erreur connexion DB: {e}")
        raise


def get_user_profile(user_id: int) -> Dict[str, Any]:
    """Récupère le profil complet d'un utilisateur."""
    conn = None
    cur = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()

        # ── Table users (schéma réel) ──
        cur.execute("""
            SELECT id, nom, prenom, email, telephone,
                   date_naissance, langue_preferee
            FROM users
            WHERE id = %s
        """, (user_id,))
        user = cur.fetchone()

        if not user:
            return {"error": f"Utilisateur {user_id} non trouvé"}

        # ── Table user_travel_profile (schéma simplifié) ──
        cur.execute("""
            SELECT
                budget_quotidien_moyen,
                devise_preferee,
                style_voyage,
                rythme_prefere,
                regime_alimentaire,
                cuisines_preferees,
                etoiles_min_preferees,
                prefere_centre_ville,
                modes_transport_preferes,
                centres_interet,
                voyage_generalement_avec,
                nombre_enfants
            FROM user_travel_profile
            WHERE user_id = %s
        """, (user_id,))
        profile = cur.fetchone()

        # ── Destinations favorites ──
        cur.execute("""
            SELECT pays, ville, note, deja_visite
            FROM user_favorite_destinations
            WHERE user_id = %s
            ORDER BY note DESC
        """, (user_id,))
        favorites_rows = cur.fetchall()

        # ── Destinations blacklist ──
        cur.execute("""
            SELECT pays, ville, raison
            FROM user_blacklist_destinations
            WHERE user_id = %s
        """, (user_id,))
        blacklist_rows = cur.fetchall()

        # ── Construction du résultat ──
        result = {
            "user_id": user[0],
            "nom": user[1],
            "prenom": user[2],
            "email": user[3],
            "telephone": user[4],
            "date_naissance": user[5],
            "langue_preferee": user[6],
        }

        if profile:
            result.update({
                "budget_quotidien_moyen": profile[0],
                "devise_preferee": profile[1],
                "style_voyage": profile[2],
                "rythme_prefere": profile[3],
                "regime_alimentaire": profile[4] or [],
                "cuisines_preferees": profile[5] or [],
                "etoiles_min_preferees": profile[6],
                "prefere_centre_ville": profile[7],
                "modes_transport_preferes": profile[8] or [],
                "centres_interet": profile[9] or [],
                "voyage_generalement_avec": profile[10],
                "nombre_enfants": profile[11],
            })

        result["destinations_favorites"] = [
            {"pays": r[0], "ville": r[1], "note": r[2], "deja_visite": r[3]}
            for r in favorites_rows
        ]
        result["destinations_blacklist"] = [
            {"pays": r[0], "ville": r[1], "raison": r[2]}
            for r in blacklist_rows
        ]

        return result

    except Exception as e:
        print(f"Erreur get_user_profile: {e}")
        return {"error": f"Erreur lors de la récupération du profil : {str(e)}"}
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


def format_profile_for_agent(profile: Dict[str, Any]) -> str:
    """Formate le profil en JSON lisible pour le LLM."""
    if "error" in profile:
        return ""

    clean = {}

    if profile.get("prenom"):
        clean["prenom"] = profile["prenom"]
    if profile.get("nom"):
        clean["nom"] = profile["nom"]

    if profile.get("budget_quotidien_moyen"):
        clean["budget"] = {
            "par_jour": profile["budget_quotidien_moyen"],
            "devise": profile.get("devise_preferee", "EUR"),
        }

    if profile.get("style_voyage"):
        clean["style_voyage"] = profile["style_voyage"]

    if profile.get("rythme_prefere"):
        clean["rythme"] = profile["rythme_prefere"]

    if profile.get("centres_interet"):
        clean["centres_interet"] = profile["centres_interet"]

    if profile.get("regime_alimentaire"):
        clean["regime_alimentaire"] = profile["regime_alimentaire"]

    if profile.get("cuisines_preferees"):
        clean["cuisines_preferees"] = profile["cuisines_preferees"]

    if profile.get("etoiles_min_preferees"):
        clean["etoiles_min"] = profile["etoiles_min_preferees"]

    if profile.get("prefere_centre_ville") is not None:
        clean["prefere_centre_ville"] = profile["prefere_centre_ville"]

    if profile.get("modes_transport_preferes"):
        clean["transports"] = profile["modes_transport_preferes"]

    if profile.get("voyage_generalement_avec"):
        clean["voyage_avec"] = profile["voyage_generalement_avec"]

    if profile.get("destinations_favorites"):
        clean["destinations_favorites"] = [
            {"pays": f["pays"], "ville": f.get("ville"), "note": f.get("note")}
            for f in profile["destinations_favorites"]
        ]

    if profile.get("destinations_blacklist"):
        clean["destinations_a_eviter"] = [
            {"pays": b["pays"], "raison": b.get("raison")}
            for b in profile["destinations_blacklist"]
        ]

    return json.dumps(clean, ensure_ascii=False, indent=2)
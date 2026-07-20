from fastapi import APIRouter, HTTPException, Depends, status
from pydantic import BaseModel
from typing import Optional, List

from api.dependencies import get_db_connection
from api.routes.auth import get_current_user
from tools.profile import get_user_profile

router = APIRouter(prefix="/profile", tags=["Profile"])


# ============================================
# MODEL — préférences de voyage modifiables
# (les noms = colonnes de user_travel_profile)
# ============================================
class TravelProfileUpdate(BaseModel):
    budget_quotidien_moyen: Optional[int] = None
    devise_preferee: Optional[str] = None
    style_voyage: Optional[str] = None
    rythme_prefere: Optional[str] = None
    regime_alimentaire: Optional[List[str]] = None
    cuisines_preferees: Optional[List[str]] = None
    etoiles_min_preferees: Optional[int] = None
    prefere_centre_ville: Optional[bool] = None
    modes_transport_preferes: Optional[List[str]] = None
    centres_interet: Optional[List[str]] = None
    voyage_generalement_avec: Optional[str] = None
    nombre_enfants: Optional[int] = None


# ============================================
# GET /profile/{user_id}  → profil complet
# ============================================
@router.get("/{user_id}")
async def read_profile(user_id: int, current_user: dict = Depends(get_current_user)):
    # Sécurité : on ne lit QUE son propre profil
    if user_id != current_user["user_id"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Accès non autorisé à ce profil")

    profile = get_user_profile(user_id)
    if "error" in profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail=profile["error"])
    return profile


# ============================================
# PUT /profile/{user_id}  → met à jour les prefs (UPSERT)
# ============================================
@router.put("/{user_id}")
async def update_profile(user_id: int,
                         data: TravelProfileUpdate,
                         current_user: dict = Depends(get_current_user)):
    if user_id != current_user["user_id"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Accès non autorisé à ce profil")

    # Ne garder que les champs réellement envoyés
    payload = data.model_dump(exclude_unset=True)
    if not payload:
        return get_user_profile(user_id)

    # Les colonnes viennent d'un modèle Pydantic fixe (liste blanche)
    # → pas d'injection possible via les noms. Les valeurs sont en %s.
    columns = list(payload.keys())
    values = [payload[c] for c in columns]

    insert_cols = ", ".join(["user_id"] + columns)
    placeholders = ", ".join(["%s"] * (len(columns) + 1))
    set_clause = ", ".join(f"{c} = EXCLUDED.{c}" for c in columns)

    sql = f"""
        INSERT INTO user_travel_profile ({insert_cols})
        VALUES ({placeholders})
        ON CONFLICT (user_id) DO UPDATE
        SET {set_clause}, updated_at = NOW()
    """

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, [user_id] + values)
                conn.commit()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                            detail=f"Erreur mise à jour profil: {str(e)}")

    # On renvoie le profil frais pour rafraîchir le frontend
    return get_user_profile(user_id)
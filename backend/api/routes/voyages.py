# api/routes/voyages.py
"""
Routes pour la gestion des voyages sauvegardés par l'utilisateur
(itinéraires enregistrés depuis le chat, ou ajoutés manuellement).
"""
from fastapi import APIRouter, HTTPException, Depends

from models.voyage import VoyageCreate, VoyageUpdate, VoyageResponse
from api.dependencies import get_db_connection
from api.routes.auth import get_current_user

router = APIRouter(prefix="/voyages", tags=["Voyages"])

_SELECT_COLUMNS = """
    id, user_id, titre, destination, jours, budget, interets,
    itineraire, statut, date_debut, date_fin, created_at, updated_at
"""


def _row_to_voyage(r) -> dict:
    return {
        "id": r[0],
        "user_id": r[1],
        "titre": r[2],
        "destination": r[3],
        "jours": r[4],
        "budget": r[5],
        "interets": r[6],
        "itineraire": r[7],
        "statut": r[8],
        "date_debut": r[9],
        "date_fin": r[10],
        "created_at": r[11],
        "updated_at": r[12],
    }


@router.post("/", response_model=VoyageResponse)
async def create_voyage(
    voyage: VoyageCreate,
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    INSERT INTO voyages
                        (user_id, titre, destination, jours, budget, interets, itineraire, date_debut, date_fin)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING {_SELECT_COLUMNS}
                    """,
                    (
                        user_id, voyage.titre, voyage.destination, voyage.jours,
                        voyage.budget, voyage.interets, voyage.itineraire,
                        voyage.date_debut, voyage.date_fin,
                    ),
                )
                row = cur.fetchone()
        return _row_to_voyage(row)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur création voyage: {str(e)}")


@router.get("/")
async def list_voyages(current_user: dict = Depends(get_current_user)):
    user_id = current_user["user_id"]
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {_SELECT_COLUMNS}
                    FROM voyages
                    WHERE user_id = %s
                    ORDER BY created_at DESC
                    """,
                    (user_id,),
                )
                rows = cur.fetchall()
        return {"voyages": [_row_to_voyage(r) for r in rows]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur liste voyages: {str(e)}")


@router.get("/{voyage_id}", response_model=VoyageResponse)
async def get_voyage(voyage_id: int, current_user: dict = Depends(get_current_user)):
    user_id = current_user["user_id"]
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {_SELECT_COLUMNS}
                    FROM voyages
                    WHERE id = %s AND user_id = %s
                    """,
                    (voyage_id, user_id),
                )
                row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Voyage introuvable")
        return _row_to_voyage(row)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur récupération voyage: {str(e)}")


@router.put("/{voyage_id}", response_model=VoyageResponse)
async def update_voyage(
    voyage_id: int,
    voyage: VoyageUpdate,
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]
    fields = voyage.dict(exclude_unset=True)
    if not fields:
        raise HTTPException(status_code=400, detail="Aucun champ à mettre à jour")

    set_clause = ", ".join(f"{k} = %s" for k in fields.keys())
    values = list(fields.values())

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE voyages
                    SET {set_clause}, updated_at = NOW()
                    WHERE id = %s AND user_id = %s
                    RETURNING {_SELECT_COLUMNS}
                    """,
                    (*values, voyage_id, user_id),
                )
                row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Voyage introuvable")
        return _row_to_voyage(row)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur mise à jour voyage: {str(e)}")


@router.delete("/{voyage_id}")
async def delete_voyage(voyage_id: int, current_user: dict = Depends(get_current_user)):
    user_id = current_user["user_id"]
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM voyages WHERE id = %s AND user_id = %s RETURNING id",
                    (voyage_id, user_id),
                )
                row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Voyage introuvable")
        return {"deleted": True, "id": voyage_id}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur suppression voyage: {str(e)}")
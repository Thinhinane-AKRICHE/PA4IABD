# models/voyage.py

from pydantic import BaseModel
from typing import Optional
from datetime import date, datetime


class VoyageCreate(BaseModel):
    titre: str
    destination: str
    jours: Optional[int] = None
    budget: Optional[str] = None
    interets: Optional[str] = None
    itineraire: str
    date_debut: Optional[date] = None
    date_fin: Optional[date] = None


class VoyageUpdate(BaseModel):
    titre: Optional[str] = None
    statut: Optional[str] = None
    date_debut: Optional[date] = None
    date_fin: Optional[date] = None


class VoyageResponse(BaseModel):
    id: int
    user_id: int
    titre: str
    destination: str
    jours: Optional[int] = None
    budget: Optional[str] = None
    interets: Optional[str] = None
    itineraire: str
    statut: str
    date_debut: Optional[date] = None
    date_fin: Optional[date] = None
    created_at: datetime
    updated_at: datetime
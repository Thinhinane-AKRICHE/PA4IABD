-- =========================================================
-- Table : voyages
-- Itinéraires enregistrés par l'utilisateur depuis le chat.
-- Schéma déduit de backend/models/voyage.py (contrat Pydantic)
-- et de backend/api/routes/voyages.py (_SELECT_COLUMNS).
-- Idempotent : peut être relancé sans risque.
-- =========================================================

CREATE TABLE IF NOT EXISTS voyages (
    id           SERIAL PRIMARY KEY,

    -- Multi-tenancy : chaque voyage appartient à un utilisateur.
    -- ON DELETE CASCADE : si le compte est supprimé, ses voyages partent avec.
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,

    -- Champs obligatoires (str sans Optional dans VoyageCreate)
    titre        TEXT NOT NULL,
    destination  TEXT NOT NULL,
    itineraire   TEXT NOT NULL,

    -- Champs facultatifs (Optional[...] dans VoyageCreate)
    jours        INTEGER,
    budget       TEXT,
    interets     TEXT,
    date_debut   DATE,
    date_fin     DATE,

    -- Absent de VoyageCreate mais obligatoire dans VoyageResponse
    -- => la base doit fournir la valeur. Valeurs connues côté frontend
    --    (STATUT_LABELS) : 'a_venir', 'en_cours', 'termine'.
    statut       TEXT NOT NULL DEFAULT 'a_venir',

    -- Jamais envoyés par l'INSERT, mais obligatoires dans VoyageResponse
    created_at   TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at   TIMESTAMP NOT NULL DEFAULT NOW()
);

-- La requête la plus fréquente est :
--   SELECT ... FROM voyages WHERE user_id = %s ORDER BY created_at DESC
-- Cet index évite un parcours complet de la table.
CREATE INDEX IF NOT EXISTS idx_voyages_user_id ON voyages(user_id);

-- Vérification : affiche les colonnes créées
\d voyages

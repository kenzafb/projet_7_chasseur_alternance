"""Adresse donnée par l'entreprise (D247) : entreprises_modes.adresse_donnee,
adresse_donnee_reponse_id, adresse_donnee_envoyee_le. Les réponses déjà en
base qui donnent une adresse (hors refus, action pas encore cochée « faite »)
la posent sur la candidature envoyée de leur mode.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-02 20:00:00.000000

"""
import json
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0024'
down_revision: Union[str, Sequence[str], None] = '0023'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Ajoute les trois colonnes et reprend les réponses existantes."""
    with op.batch_alter_table('entreprises_modes', schema=None) as batch_op:
        batch_op.add_column(sa.Column('adresse_donnee', sa.String(length=254), nullable=True))
        batch_op.add_column(sa.Column('adresse_donnee_reponse_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('adresse_donnee_envoyee_le', sa.DateTime(timezone=True), nullable=True))
    bind = op.get_bind()
    lignes = bind.execute(sa.text(
        "SELECT id, user_id, entreprise_id, mode, type, categorie, actions FROM reponses "
        "WHERE entreprise_id IS NOT NULL AND mode != '' ORDER BY recu_le")).fetchall()
    for rid, uid, eid, mode, type_, categorie, actions in lignes:
        if type_ == 'humaine' and categorie == 'refus':
            continue
        try:
            acts = json.loads(actions) if isinstance(actions, str) else (actions or [])
        except ValueError:
            continue
        adresse = next((str(a.get('valeur') or '').strip().lower() for a in acts
                        if a.get('type') == 'adresse' and not a.get('faite') and a.get('valeur')), '')
        if adresse:
            bind.execute(sa.text(
                "UPDATE entreprises_modes SET adresse_donnee = :a, adresse_donnee_reponse_id = :r "
                "WHERE user_id = :u AND entreprise_id = :e AND mode = :m AND mail_envoye = 1 "
                "AND adresse_donnee IS NULL"), {"a": adresse, "r": rid, "u": uid, "e": eid, "m": mode})


def downgrade() -> None:
    """Retire les trois colonnes."""
    with op.batch_alter_table('entreprises_modes', schema=None) as batch_op:
        batch_op.drop_column('adresse_donnee_envoyee_le')
        batch_op.drop_column('adresse_donnee_reponse_id')
        batch_op.drop_column('adresse_donnee')

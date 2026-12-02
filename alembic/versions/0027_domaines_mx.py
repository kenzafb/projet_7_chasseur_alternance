"""Vérification DNS avant envoi (D252) : cache des domaines, table domaines_mx.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-03 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0027'
down_revision: Union[str, Sequence[str], None] = '0026'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Crée domaines_mx (vide)."""
    op.create_table(
        'domaines_mx',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('domaine', sa.String(length=255), nullable=False),
        sa.Column('etat', sa.String(length=20), nullable=False),
        sa.Column('raison', sa.String(length=30), server_default='', nullable=False),
        sa.Column('detail', sa.String(length=100), server_default='', nullable=False),
        sa.Column('verifie_le', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('domaine'),
    )


def downgrade() -> None:
    """Supprime domaines_mx."""
    op.drop_table('domaines_mx')

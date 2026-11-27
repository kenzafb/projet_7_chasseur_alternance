"""Offres : lieu en coordonnées et sa précision (D220), pour la distance au
domicile et à l'école ; vides pour les lignes existantes (calculés à la
lecture d'après le lieu affiché).

Revision ID: 0020
Revises: 0019
Create Date: 2026-11-27 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0020'
down_revision: Union[str, Sequence[str], None] = '0019'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Ajoute latitude, longitude (vides) et precision_lieu ("")."""
    with op.batch_alter_table('candidatures', schema=None) as batch_op:
        batch_op.add_column(sa.Column('latitude', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('longitude', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('precision_lieu', sa.String(length=10), server_default='', nullable=False))


def downgrade() -> None:
    """Retire latitude, longitude et precision_lieu."""
    with op.batch_alter_table('candidatures', schema=None) as batch_op:
        batch_op.drop_column('precision_lieu')
        batch_op.drop_column('longitude')
        batch_op.drop_column('latitude')

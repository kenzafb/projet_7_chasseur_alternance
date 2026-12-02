"""Temps de trajet en transports (D256) : cache par couple départ et arrivée, table trajets.

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-03 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0028'
down_revision: Union[str, Sequence[str], None] = '0027'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Crée trajets (vide)."""
    op.create_table(
        'trajets',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('depart', sa.String(length=30), nullable=False),
        sa.Column('arrivee', sa.String(length=30), nullable=False),
        sa.Column('minutes', sa.Integer(), nullable=True),
        sa.Column('correspondances', sa.Integer(), nullable=True),
        sa.Column('a_pied', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('jour', sa.Date(), nullable=False),
        sa.Column('calcule_le', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'depart', 'arrivee'),
    )


def downgrade() -> None:
    """Supprime trajets."""
    op.drop_table('trajets')

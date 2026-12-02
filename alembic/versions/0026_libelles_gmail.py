"""Rangement Gmail des mails rattachés (D250) : table libelles_gmail.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-03 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0026'
down_revision: Union[str, Sequence[str], None] = '0025'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Crée libelles_gmail (vide : rien n'est encore rangé)."""
    op.create_table(
        'libelles_gmail',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('message_id', sa.String(length=255), nullable=False),
        sa.Column('libelle', sa.String(length=120), nullable=False),
        sa.Column('etat', sa.String(length=20), server_default='range', nullable=False),
        sa.Column('archive', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column('range_le', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'message_id'),
    )


def downgrade() -> None:
    """Supprime libelles_gmail."""
    op.drop_table('libelles_gmail')

"""Brouillons Gmail (D267) : reponses.brouillon_gmail_le, date du dépôt du
brouillon de réponse dans Gmail ; vide : pas encore déposé. Jamais deux
brouillons pour le même mail.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-10 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0029'
down_revision: Union[str, Sequence[str], None] = '0028'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Ajoute brouillon_gmail_le (vide partout)."""
    with op.batch_alter_table('reponses') as batch_op:
        batch_op.add_column(sa.Column('brouillon_gmail_le', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Retire brouillon_gmail_le."""
    with op.batch_alter_table('reponses') as batch_op:
        batch_op.drop_column('brouillon_gmail_le')

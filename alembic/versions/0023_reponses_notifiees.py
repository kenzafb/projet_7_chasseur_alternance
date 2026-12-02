"""Réponses notifiées (D242) : reponses.notifiee_le. Les réponses déjà en
base sont marquées notifiées (à leur date de notation) : seules les
nouvelles feront l'objet d'une notification.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-02 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0023'
down_revision: Union[str, Sequence[str], None] = '0022'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Ajoute notifiee_le, rempli pour les réponses existantes."""
    with op.batch_alter_table('reponses', schema=None) as batch_op:
        batch_op.add_column(sa.Column('notifiee_le', sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE reponses SET notifiee_le = coalesce(note_le, recu_le)")


def downgrade() -> None:
    """Retire notifiee_le."""
    with op.batch_alter_table('reponses', schema=None) as batch_op:
        batch_op.drop_column('notifiee_le')

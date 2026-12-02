"""Offres notifiées (D249) : candidatures.notifiee_le. Les offres déjà en
base sont marquées vues : seules les nouvelles feront l'objet d'une alerte.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-02 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0025'
down_revision: Union[str, Sequence[str], None] = '0024'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Ajoute notifiee_le, rempli pour les offres existantes."""
    with op.batch_alter_table('candidatures', schema=None) as batch_op:
        batch_op.add_column(sa.Column('notifiee_le', sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE candidatures SET notifiee_le = coalesce(date_trouvee, CURRENT_TIMESTAMP)")


def downgrade() -> None:
    """Retire notifiee_le."""
    with op.batch_alter_table('candidatures', schema=None) as batch_op:
        batch_op.drop_column('notifiee_le')

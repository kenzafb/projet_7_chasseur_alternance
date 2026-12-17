"""Invitations à usage unique (securite) : table invitations (empreinte du
code, créatrice, expiration, utilisation) ; users.administrateur, posé sur
le premier compte (le plus petit id).

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-17 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0031'
down_revision: Union[str, Sequence[str], None] = '0030'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Pas de batch_alter_table (voir 0015) : ADD COLUMN et DROP COLUMN en place.


def upgrade() -> None:
    op.create_table(
        'invitations',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('empreinte', sa.String(64), nullable=False, unique=True),
        sa.Column('cree_par', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('cree_le', sa.DateTime(timezone=True), nullable=False),
        sa.Column('expire_le', sa.DateTime(timezone=True), nullable=False),
        sa.Column('utilisee_le', sa.DateTime(timezone=True), nullable=True),
        sa.Column('utilisee_par', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
    )
    op.add_column('users', sa.Column('administrateur', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute("UPDATE users SET administrateur = 1 WHERE id = (SELECT MIN(id) FROM users)")


def downgrade() -> None:
    op.drop_column('users', 'administrateur')
    op.drop_table('invitations')

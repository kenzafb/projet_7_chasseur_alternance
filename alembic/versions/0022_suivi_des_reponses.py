"""Suivi des réponses : actions tirées des réponses (D236), relances
proposées (D238). Colonne neuve vide, table neuve vide.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-02 17:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0022'
down_revision: Union[str, Sequence[str], None] = '0021'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Ajoute reponses.actions ([]) et crée relances."""
    with op.batch_alter_table('reponses', schema=None) as batch_op:
        batch_op.add_column(sa.Column('actions', sa.JSON(), server_default=sa.text("'[]'"), nullable=False))
    op.create_table('relances',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('entreprise_id', sa.Integer(), nullable=False),
    sa.Column('mode', sa.String(length=20), nullable=False),
    sa.Column('destinataire', sa.String(length=255), server_default='', nullable=False),
    sa.Column('objet', sa.String(length=300), server_default='', nullable=False),
    sa.Column('brouillon', sa.Text(), server_default='', nullable=False),
    sa.Column('brouillon_note', sa.Text(), server_default='', nullable=False),
    sa.Column('etat', sa.String(length=20), server_default='proposee', nullable=False),
    sa.Column('message_id', sa.String(length=255), server_default='', nullable=False),
    sa.Column('propose_le', sa.DateTime(timezone=True), nullable=False),
    sa.Column('notifiee_le', sa.DateTime(timezone=True), nullable=True),
    sa.Column('envoyee_le', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['entreprise_id'], ['entreprises.id'], name=op.f('fk_relances_entreprise_id_entreprises'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_relances_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_relances')),
    sa.UniqueConstraint('user_id', 'entreprise_id', name=op.f('uq_relances_user_id_entreprise_id'))
    )


def downgrade() -> None:
    """Retire relances et reponses.actions."""
    op.drop_table('relances')
    with op.batch_alter_table('reponses', schema=None) as batch_op:
        batch_op.drop_column('actions')

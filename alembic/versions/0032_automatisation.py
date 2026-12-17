"""Automatisation (D274) : abonnements aux notifications push (un par
appareil), types de notifications coupés par compte
(users.notifications_coupees), envoi programmé par mode
(profils.programmation) et journées d'envoi (journees_envoi).

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-17 23:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0032'
down_revision: Union[str, Sequence[str], None] = '0031'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Pas de batch_alter_table (voir 0015) : ADD COLUMN et DROP COLUMN en place.


def upgrade() -> None:
    op.create_table(
        'abonnements_push',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('endpoint', sa.Text(), nullable=False, unique=True),
        sa.Column('p256dh', sa.String(200), nullable=False),
        sa.Column('auth', sa.String(100), nullable=False),
        sa.Column('appareil', sa.String(100), nullable=False, server_default=''),
        sa.Column('cree_le', sa.DateTime(timezone=True), nullable=False),
        sa.Column('utilise_le', sa.DateTime(timezone=True), nullable=True),
        sa.Column('dernier_code', sa.Integer(), nullable=True),
    )
    op.create_index('ix_abonnements_push_user_id', 'abonnements_push', ['user_id'])
    op.add_column('users', sa.Column('notifications_coupees', sa.JSON(), nullable=False,
                                     server_default=sa.text("'[]'")))
    op.add_column('profils', sa.Column('programmation', sa.JSON(), nullable=False,
                                       server_default=sa.text("'{}'")))
    op.create_table(
        'journees_envoi',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('mode', sa.String(20), nullable=False),
        sa.Column('jour', sa.Date(), nullable=False),
        sa.Column('etat', sa.String(20), nullable=False, server_default='recherche'),
        sa.Column('liste', sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column('faits', sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column('pretes', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('envoyes', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('echecs', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('prochain_le', sa.DateTime(timezone=True), nullable=True),
        sa.Column('valide_le', sa.DateTime(timezone=True), nullable=True),
        sa.Column('notifiees', sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column('note', sa.Text(), nullable=False, server_default=''),
        sa.Column('cree_le', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('user_id', 'mode', 'jour'),
    )


def downgrade() -> None:
    op.drop_table('journees_envoi')
    op.drop_column('profils', 'programmation')
    op.drop_column('users', 'notifications_coupees')
    op.drop_index('ix_abonnements_push_user_id', 'abonnements_push')
    op.drop_table('abonnements_push')

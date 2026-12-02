"""Boîte de réception (D229) : envois avec leur Message-ID, réponses
rattachées, historique des statuts, état des adresses (invalide, valide
confirmée). Tables neuves, vides : rien n'est recopié.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-02 09:44:12.473058

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0021'
down_revision: Union[str, Sequence[str], None] = '0020'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Crée envois, reponses, historique_statuts, etats_adresses."""
    op.create_table('envois',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('entreprise_id', sa.Integer(), nullable=False),
    sa.Column('mode', sa.String(length=20), nullable=False),
    sa.Column('message_id', sa.String(length=255), nullable=False),
    sa.Column('destinataires', sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
    sa.Column('envoye_le', sa.DateTime(timezone=True), nullable=False),
    sa.Column('origine', sa.String(length=20), server_default='application', nullable=False),
    sa.ForeignKeyConstraint(['entreprise_id'], ['entreprises.id'], name=op.f('fk_envois_entreprise_id_entreprises'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_envois_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_envois')),
    sa.UniqueConstraint('user_id', 'message_id', name=op.f('uq_envois_user_id_message_id'))
    )
    with op.batch_alter_table('envois', schema=None) as batch_op:
        batch_op.create_index('ix_envois_user_id_mode', ['user_id', 'mode'], unique=False)

    op.create_table('reponses',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('message_id', sa.String(length=255), nullable=False),
    sa.Column('envoi_id', sa.Integer(), nullable=True),
    sa.Column('entreprise_id', sa.Integer(), nullable=True),
    sa.Column('mode', sa.String(length=20), server_default='', nullable=False),
    sa.Column('recu_le', sa.DateTime(timezone=True), nullable=False),
    sa.Column('expediteur', sa.String(length=255), server_default='', nullable=False),
    sa.Column('objet', sa.String(length=300), server_default='', nullable=False),
    sa.Column('type', sa.String(length=20), nullable=False),
    sa.Column('categorie', sa.String(length=20), server_default='', nullable=False),
    sa.Column('justification', sa.Text(), server_default='', nullable=False),
    sa.Column('texte', sa.Text(), server_default='', nullable=False),
    sa.Column('brouillon', sa.Text(), server_default='', nullable=False),
    sa.Column('brouillon_note', sa.Text(), server_default='', nullable=False),
    sa.Column('etat', sa.String(length=20), server_default='traitee', nullable=False),
    sa.Column('raison_a_trier', sa.Text(), server_default='', nullable=False),
    sa.Column('candidats', sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
    sa.Column('adresse', sa.String(length=255), server_default='', nullable=False),
    sa.Column('code_bounce', sa.String(length=10), server_default='', nullable=False),
    sa.Column('raison_bounce', sa.String(length=30), server_default='', nullable=False),
    sa.Column('statut_avant', sa.String(length=30), server_default='', nullable=False),
    sa.Column('statut_apres', sa.String(length=30), server_default='', nullable=False),
    sa.Column('note_le', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['entreprise_id'], ['entreprises.id'], name=op.f('fk_reponses_entreprise_id_entreprises'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['envoi_id'], ['envois.id'], name=op.f('fk_reponses_envoi_id_envois'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_reponses_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_reponses')),
    sa.UniqueConstraint('user_id', 'message_id', name=op.f('uq_reponses_user_id_message_id'))
    )
    with op.batch_alter_table('reponses', schema=None) as batch_op:
        batch_op.create_index('ix_reponses_user_id_mode', ['user_id', 'mode'], unique=False)

    op.create_table('etats_adresses',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('email', sa.String(length=255), nullable=False),
    sa.Column('etat', sa.String(length=20), nullable=False),
    sa.Column('code', sa.String(length=10), server_default='', nullable=False),
    sa.Column('raison', sa.String(length=30), server_default='', nullable=False),
    sa.Column('reponse_id', sa.Integer(), nullable=True),
    sa.Column('note_le', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['reponse_id'], ['reponses.id'], name=op.f('fk_etats_adresses_reponse_id_reponses'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_etats_adresses_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_etats_adresses')),
    sa.UniqueConstraint('user_id', 'email', name=op.f('uq_etats_adresses_user_id_email'))
    )
    op.create_table('historique_statuts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('entreprise_id', sa.Integer(), nullable=False),
    sa.Column('mode', sa.String(length=20), nullable=False),
    sa.Column('ancien', sa.String(length=30), server_default='', nullable=False),
    sa.Column('nouveau', sa.String(length=30), nullable=False),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('reponse_id', sa.Integer(), nullable=True),
    sa.Column('le', sa.DateTime(timezone=True), nullable=False),
    sa.Column('annule_le', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['entreprise_id'], ['entreprises.id'], name=op.f('fk_historique_statuts_entreprise_id_entreprises'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['reponse_id'], ['reponses.id'], name=op.f('fk_historique_statuts_reponse_id_reponses'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_historique_statuts_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_historique_statuts'))
    )
    with op.batch_alter_table('historique_statuts', schema=None) as batch_op:
        batch_op.create_index('ix_historique_statuts_user_id_entreprise_id', ['user_id', 'entreprise_id'], unique=False)



def downgrade() -> None:
    """Retire les quatre tables."""
    with op.batch_alter_table('historique_statuts', schema=None) as batch_op:
        batch_op.drop_index('ix_historique_statuts_user_id_entreprise_id')

    op.drop_table('historique_statuts')
    op.drop_table('etats_adresses')
    with op.batch_alter_table('reponses', schema=None) as batch_op:
        batch_op.drop_index('ix_reponses_user_id_mode')

    op.drop_table('reponses')
    with op.batch_alter_table('envois', schema=None) as batch_op:
        batch_op.drop_index('ix_envois_user_id_mode')

    op.drop_table('envois')

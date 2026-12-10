"""Candidatures externes (D269) : table propositions_externes (accusés de
réception et mails « Chasseur/À rattacher » proposés, rien n'est créé sans
confirmation) ; entreprises_modes.plateforme, poste, lien_candidature ;
candidatures.lien_candidature ; users.externes_depuis, date de départ des
accusés proposés, posée à la date de la migration pour les comptes existants.

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-10 23:00:00.000000

"""
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0030'
down_revision: Union[str, Sequence[str], None] = '0029'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _texte(nom, taille=None, defaut=""):
    type_ = sa.String(taille) if taille else sa.Text()
    return sa.Column(nom, type_, nullable=False, server_default=defaut)


# Pas de batch_alter_table (voir 0015) : sur SQLite, il recrée la table, et la
# suppression de l'ancienne table users efface en cascade les données de chaque
# compte. ADD COLUMN et DROP COLUMN modifient les tables en place.


def upgrade() -> None:
    op.create_table(
        'propositions_externes',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('message_id', sa.String(255), nullable=False),
        sa.Column('origine', sa.String(20), nullable=False),
        sa.Column('recu_le', sa.DateTime(timezone=True), nullable=False),
        _texte('expediteur', 255), _texte('nom_expediteur', 200),
        sa.Column('destinataires', sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        _texte('objet', 300), _texte('type_mail', 20), _texte('texte'),
        _texte('plateforme', 60), _texte('entreprise', 300), _texte('poste', 300), _texte('mode', 20),
        _texte('categorie', 20), _texte('justification'), _texte('raison_a_trier'),
        _texte('statut_propose', 30, 'envoye'), _texte('etat', 20, 'a_traiter'),
        sa.Column('entreprise_id', sa.Integer(), sa.ForeignKey('entreprises.id', ondelete='SET NULL'), nullable=True),
        sa.Column('cree_le', sa.DateTime(timezone=True), nullable=False),
        sa.Column('traitee_le', sa.DateTime(timezone=True), nullable=True),
        sa.Column('libelle_retire_le', sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('user_id', 'message_id'),
    )
    for nom, taille in (('plateforme', 60), ('poste', 300), ('lien_candidature', None)):
        op.add_column('entreprises_modes', _texte(nom, taille))
    op.add_column('candidatures', _texte('lien_candidature'))
    op.add_column('users', sa.Column('externes_depuis', sa.DateTime(timezone=True), nullable=True))
    # Date de départ : la date de la migration (la fusion), pour les comptes existants
    users = sa.table('users', sa.column('externes_depuis', sa.DateTime(timezone=True)))
    op.execute(users.update().values(externes_depuis=datetime.now(timezone.utc)))


def downgrade() -> None:
    op.drop_column('users', 'externes_depuis')
    op.drop_column('candidatures', 'lien_candidature')
    for nom in ('lien_candidature', 'poste', 'plateforme'):
        op.drop_column('entreprises_modes', nom)
    op.drop_table('propositions_externes')

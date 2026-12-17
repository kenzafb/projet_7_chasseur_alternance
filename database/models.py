"""
database/models.py
==================
Schéma de la base, seule source de vérité : les migrations Alembic
(dossier alembic/) sont générées à partir de ce fichier, et `alembic check`
vérifie qu'elles le reflètent exactement.

Toutes les données sont rattachées à un utilisateur via user_id, avec
suppression en cascade : supprimer un user supprime ses profils,
candidatures, entreprises, offres vues, emails contactés, compte d'envoi
et compteurs d'envoi.

Dates : colonnes DateTime(timezone=True), valeurs en UTC. SQLite ne stocke
pas le fuseau et relit des dates naïves : database/dates.py les considère
comme UTC. Les structures (listes, objets) sont en colonnes JSON.
"""

from datetime import datetime, timezone
from sqlalchemy import (
    Column, Integer, String, Text, Boolean, Date, Float,
    ForeignKey, DateTime, JSON, UniqueConstraint, Index, MetaData, false, text,
)
from sqlalchemy.orm import relationship, declarative_base

# Noms de contraintes explicites : indispensables aux migrations SQLite
# (mode batch d'Alembic) et stables d'un SGBD à l'autre.
CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

Base = declarative_base(metadata=MetaData(naming_convention=CONVENTION))


def maintenant_utc() -> datetime:
    return datetime.now(timezone.utc)


def _user_id():
    """Clé étrangère vers users, supprimée avec l'utilisateur."""
    return Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)


def _relation_vers_user(retour: str):
    return relationship("User", back_populates=retour)


def _relation_depuis_user(classe: str):
    # passive_deletes : la base supprime les lignes (ON DELETE CASCADE)
    return relationship(classe, back_populates="user",
                        cascade="all, delete-orphan", passive_deletes=True)


# ─── Utilisateur (identité de connexion) ──────────────────────────────────────
class User(Base):
    __tablename__ = "users"

    id                = Column(Integer, primary_key=True)
    email             = Column(String(255), unique=True, nullable=False, index=True)
    mot_de_passe_hash = Column(String(255), nullable=False)
    cree_le           = Column(DateTime(timezone=True), default=maintenant_utc)
    # Mot de passe temporaire donné par l'administratrice
    # (scripts/reinitialiser_mot_de_passe.py, D123) : à changer avant tout le reste
    mot_de_passe_temporaire = Column(Boolean, nullable=False, default=False, server_default=false())
    # Candidatures externes (D269) : accusés proposés s'ils sont reçus à partir de
    # cette date (la migration 0030 par défaut, réglable dans Paramètres) ; vide : au premier relevé
    externes_depuis = Column(DateTime(timezone=True), nullable=True)
    # Administratrice (securite) : crée les codes d'invitation dans Paramètres.
    # Le premier compte, à la migration 0031 ou à la première inscription
    administrateur = Column(Boolean, nullable=False, default=False, server_default=false())
    # Notifications (automatisation) : types coupés par la personne ; absent : actif
    notifications_coupees = Column(JSON, nullable=False, default=list, server_default=text("'[]'"))

    # Liens vers les données de l'utilisateur (un profil par mode)
    profils          = _relation_depuis_user("Profil")
    candidatures     = _relation_depuis_user("Candidature")
    entreprises      = _relation_depuis_user("Entreprise")
    entreprises_modes = _relation_depuis_user("EntrepriseMode")
    offres_vues      = _relation_depuis_user("OffreVue")
    emails_contactes = _relation_depuis_user("EmailContacte")
    compte_envoi     = relationship("CompteEnvoi", back_populates="user", uselist=False,
                                    cascade="all, delete-orphan", passive_deletes=True)
    compteurs_envoi  = _relation_depuis_user("CompteurEnvoi")
    campagnes        = _relation_depuis_user("Campagne")
    envois           = _relation_depuis_user("Envoi")
    reponses         = _relation_depuis_user("ReponseMail")
    historique_statuts = _relation_depuis_user("HistoriqueStatut")
    etats_adresses   = _relation_depuis_user("EtatAdresse")
    relances         = _relation_depuis_user("Relance")
    propositions_externes = _relation_depuis_user("PropositionExterne")
    abonnements_push = _relation_depuis_user("AbonnementPush")
    journees_envoi = _relation_depuis_user("JourneeEnvoi")


# ─── Profil (un par utilisateur et par mode) ──────────────────────────────────
class Profil(Base):
    __tablename__ = "profils"
    __table_args__ = (UniqueConstraint("user_id", "mode"),)

    id      = Column(Integer, primary_key=True)
    user_id = _user_id()
    mode    = Column(String(20), nullable=False, default="alternance", server_default="alternance")   # alternance | job | stage

    # Champs simples
    prenom           = Column(String(100), default="")
    nom              = Column(String(100), default="")
    email_contact    = Column(String(255), default="")
    telephone        = Column(String(50),  default="")
    ville            = Column(String(150), default="")
    linkedin         = Column(String(255), default="")
    github           = Column(String(255), default="")

    # Champs texte long
    formation        = Column(Text, default="")
    experience       = Column(Text, default="")
    langues          = Column(Text, default="")
    disponibilite    = Column(Text, default="")
    paragraphe_perso = Column(Text, default="")
    niveau_vise       = Column(Text, default="")   # diplôme préparé par le contrat (ex. "Bac+2")
    formation_apporte = Column(Text, default="")   # compétences que la formation va apporter
    criteres_eviter   = Column(Text, default="")   # ce que la personne préfère éviter
    # Champs spécifiques au mode JOB
    niveau_etudes     = Column(Text, default="")   # niveau/diplôme déjà obtenu
    duree_souhaitee   = Column(Text, default="")   # ex. "1 à 2,5 mois"
    dispo_horaires    = Column(Text, default="")   # ex. "soir, week-end OK"
    mobilite          = Column(Text, default="")   # permis, zones accessibles
    types_jobs_ok     = Column(Text, default="")   # types de jobs acceptés
    types_jobs_eviter = Column(Text, default="")   # types de jobs refusés
    localisation_pref = Column(Text, default="")   # localisation préférée (job, optionnel)
    # Champs spécifiques au mode STAGE (formation : colonne commune ci-dessus).
    # Dates du calendrier, pas des instants : colonnes Date, sans fuseau
    date_debut        = Column(Date, nullable=True)   # premier jour du stage
    date_fin          = Column(Date, nullable=True)   # dernier jour du stage
    etablissement     = Column(String(200), default="")   # école, université
    missions          = Column(Text, default="")   # missions visées
    portfolio         = Column(String(255), default="")   # lien vers un portfolio
    # Analyse des offres en attente lancée d'elle-même après chaque recherche
    analyse_auto      = Column(Boolean, nullable=False, default=False, server_default=false())
    # Réglages avancés du mode (Paramètres, D145) : plafonds de lancement,
    # toute la file d'analyse. Vide : défauts de config.LIMITES_LANCEMENT
    reglages          = Column(JSON, nullable=False, default=dict, server_default=text("'{}'"))
    # Envoi programmé du mode (D274, shared/programmation.py) : activé, objectif
    # de mails par jour, plage et jours d'envoi, validation, seuil des offres
    programmation     = Column(JSON, nullable=False, default=dict, server_default=text("'{}'"))

    lettre_type      = Column(Text, default="")   # trame de lettre de motivation (l'IA ne fait que le paragraphe entreprise)
    email_objet      = Column(String(300), default="")   # objet du mail de candidature spontanée
    email_type       = Column(Text, default="")   # trame d'email pour candidatures spontanées
    # [{"nom": "...", "fichier": "user_1/cv.pdf"}, ...] : chemin relatif à UPLOADS_DIR
    pieces_jointes   = Column(JSON, default=list)

    # Structures → stockées en JSON
    competences = Column(JSON, default=list)   # ["Linux...", "Python...", ...]
    projets     = Column(JSON, default=list)   # [{"nom":..., "url":..., "description":...}]
    recherche   = Column(JSON, default=dict)   # {"titre_poste":[...], "localisation":..., ...}

    user = _relation_vers_user("profils")


# ─── Candidature (offres FT / LBA analysées) ──────────────────────────────────
class Candidature(Base):
    __tablename__ = "candidatures"
    __table_args__ = (
        UniqueConstraint("user_id", "mode", "ref_offre"),
        Index("ix_candidatures_user_id_mode", "user_id", "mode"),
    )

    id      = Column(Integer, primary_key=True)
    user_id = _user_id()
    mode    = Column(String(20), nullable=False, default="alternance", server_default="alternance")   # alternance | job

    # Identifiant métier (hash md5 de l'offre) pour la déduplication
    ref_offre = Column(String(64), nullable=False)

    titre          = Column(String(300), default="")
    entreprise     = Column(String(300), default="")
    lieu           = Column(String(200), default="")
    zone           = Column(String(100), default="")
    domaine        = Column(String(100), default="")
    lien           = Column(Text, default="")
    source         = Column(String(100), default="")
    description    = Column(Text, default="")

    score          = Column(Integer, default=0)
    verdict        = Column(String(50), default="")
    eligible       = Column(Boolean, default=True)
    points_forts   = Column(JSON, default=list)
    points_faibles = Column(JSON, default=list)
    resume_analyse = Column(Text, default="")

    lettre            = Column(Text, default="")
    email_candidature = Column(String(255), default="")
    objet_email       = Column(String(300), default="")
    statut            = Column(String(50), default="nouveau")   # nouveau, en_cours, gardee, archive, envoye...
    raison_archivage  = Column(String(40), default="")   # ineligible, note_basse, ecole_cfa, hors_domaine, hors_informatique, stage, public_specifique, manuel
    # Offre ouverte au moins une fois dans le volet de la page Offres (D145).
    # Rien à voir avec la table offres_vues, qui dédoublonne les recherches
    vue               = Column(Boolean, nullable=False, default=False, server_default=false())
    # Marques posées par la recherche (shared.marques, D154) : niveau_different, organisme_formation
    marques           = Column(JSON, nullable=False, default=list, server_default=text("'[]'"))

    # Code métier ROME donné par France Travail (romeCode, D203) ; vide : inconnu
    code_rome         = Column(String(5), nullable=False, default="", server_default="")
    # Phrase du profil citée par l'IA pour un « Hors sujet », même rétrogradé (D205)
    hors_sujet_car    = Column(Text, nullable=False, default="", server_default="")
    # Vue par l'alerte de la campagne (D249) : jamais deux fois ; vide : pas encore
    notifiee_le       = Column(DateTime(timezone=True), nullable=True)
    # Lieu de l'offre (D220) : coordonnées et précision (exact, commune,
    # approx) ; vides : calculés à la lecture d'après le lieu affiché
    latitude          = Column(Float, nullable=True)
    longitude         = Column(Float, nullable=True)
    precision_lieu    = Column(String(10), nullable=False, default="", server_default="")

    # Dernière lettre PDF générée : chemin relatif à LETTRES_PDF_DIR
    # ("user_<id>/lettre_<hex>.pdf"), servie par /api/lettre_pdf/<ref_offre>
    lettre_pdf        = Column(String(255), default="")
    # « J'ai postulé » (D269) : lien de la page où la candidature a été déposée (facultatif)
    lien_candidature  = Column(Text, nullable=False, default="", server_default="")

    date_trouvee     = Column(DateTime(timezone=True))
    date_candidature = Column(DateTime(timezone=True))
    notes            = Column(Text, default="")

    user = _relation_vers_user("candidatures")


# ─── Entreprise (candidatures spontanées) ─────────────────────────────────────
# Une entreprise est unique par utilisateur (SIRET, puis SIREN) : ses données
# publiques (site, emails, contacts) sont communes à tous les modes et ne
# sont scrapées qu'une fois. Ce qui dépend du mode (sélection, envoi, date,
# suivi) est dans EntrepriseMode, une ligne par mode où elle est sélectionnée.
class Entreprise(Base):
    __tablename__ = "entreprises"

    id      = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)

    nom_commercial = Column(String(300), default="")
    ville          = Column(String(150), default="")
    code_postal    = Column(String(10),  default="")
    siren          = Column(String(20),  index=True, default="")
    site_web       = Column(Text, default="")
    secteur        = Column(String(200), default="")
    # Code NAF dans les deux nomenclatures (D112) : NAF rév. 2 jusqu'au
    # 31 décembre 2026, NAF 2025 ensuite ; vide si inconnu (correspondance
    # multiple de l'INSEE sans code donné par la source)
    naf_rev2       = Column(String(10), nullable=False, default="", server_default="")
    naf_2025       = Column(String(10), nullable=False, default="", server_default="")
    # Sources qui ont trouvé l'entreprise : ["sirene"], ["lba"] (entreprise à
    # fort potentiel de La Bonne Alternance) ou les deux, dans l'ordre où
    # elles l'ont trouvée. Aucune priorité de l'une sur l'autre (D44).
    sources        = Column(JSON, nullable=False, default=list, server_default=text("'[]'"))

    emails_trouves = Column(JSON, default=list)
    telephones     = Column(JSON, default=list)
    contact_rh     = Column(String(200), default="")

    traite         = Column(Boolean, default=False)
    extra          = Column(JSON, default=dict)   # champs FT/scraper non mappés (siret, dirigeant...)

    user  = _relation_vers_user("entreprises")
    modes = relationship("EntrepriseMode", back_populates="entreprise",
                         cascade="all, delete-orphan", passive_deletes=True)


# ─── État d'une entreprise dans un mode (sélection, envoi, suivi) ─────────────
class EntrepriseMode(Base):
    __tablename__ = "entreprises_modes"
    __table_args__ = (
        UniqueConstraint("entreprise_id", "mode"),
        Index("ix_entreprises_modes_user_id_mode", "user_id", "mode"),
    )

    id            = Column(Integer, primary_key=True)
    entreprise_id = Column(Integer, ForeignKey("entreprises.id", ondelete="CASCADE"), nullable=False)
    user_id       = _user_id()
    mode          = Column(String(20), nullable=False)   # alternance | job | stage

    selectionnee_le    = Column(DateTime(timezone=True), default=maintenant_utc)
    mail_envoye        = Column(Boolean, nullable=False, default=False, server_default=false())
    mail_envoye_le     = Column(DateTime(timezone=True))
    statut_suivi       = Column(String(30), default="envoye")   # envoye, reponse, entretien, refus, bounce ("à relancer" calculé via mail_envoye_le)
    mail_destinataires = Column(JSON, default=list)
    mail_note          = Column(String(200), default="")
    # Contactée avant la refonte (scripts/importer_contacts_historiques.py) :
    # jamais envoyée par l'application, date connue ou non
    historique         = Column(Boolean, nullable=False, default=False, server_default=false())
    # Adresse de recrutement donnée par l'entreprise dans une réponse à cette candidature
    # (D247) : proposée UNE fois à la campagne suivante, en réponse au fil ; jamais après un refus
    adresse_donnee            = Column(String(254), nullable=True)
    adresse_donnee_reponse_id = Column(Integer, nullable=True)
    adresse_donnee_envoyee_le = Column(DateTime(timezone=True), nullable=True)
    # Candidature faite hors de l'application (D269) : mail_note NOTE_EXTERNE ou
    # NOTE_SITE, sans destinataire ; plateforme (Workday...), poste, lien du site
    plateforme       = Column(String(60), nullable=False, default="", server_default="")
    poste            = Column(String(300), nullable=False, default="", server_default="")
    lien_candidature = Column(Text, nullable=False, default="", server_default="")

    entreprise = relationship("Entreprise", back_populates="modes")
    user       = _relation_vers_user("entreprises_modes")


# ─── Offres déjà vues (dédup des recherches, par utilisateur et par mode) ─────
class OffreVue(Base):
    __tablename__ = "offres_vues"
    __table_args__ = (UniqueConstraint("user_id", "mode", "ref_offre"),)

    id        = Column(Integer, primary_key=True)
    user_id   = _user_id()
    mode      = Column(String(20), nullable=False, default="alternance", server_default="alternance")
    ref_offre = Column(String(64), nullable=False)
    vue_le    = Column(DateTime(timezone=True), default=maintenant_utc)

    user = _relation_vers_user("offres_vues")


# ─── Emails déjà contactés (dédup des envois spontanés, par user et par mode) ─
class EmailContacte(Base):
    __tablename__ = "emails_contactes"
    __table_args__ = (UniqueConstraint("user_id", "mode", "email"),)

    id          = Column(Integer, primary_key=True)
    user_id     = _user_id()
    mode        = Column(String(20), nullable=False, default="alternance", server_default="alternance")
    email       = Column(String(255), nullable=False)
    contacte_le = Column(DateTime(timezone=True), default=maintenant_utc)

    user = _relation_vers_user("emails_contactes")


# ─── Compte d'envoi (SMTP de l'utilisateur, un seul par utilisateur) ──────────
class CompteEnvoi(Base):
    __tablename__ = "comptes_envoi"

    id      = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)

    adresse      = Column(String(255), nullable=False)        # adresse d'expédition (From)
    nom_affiche  = Column(String(150), default="")            # nom affiché devant l'adresse
    preset       = Column(String(20), nullable=False)         # gmail | autre
    serveur      = Column(String(255), nullable=False)        # hôte SMTP
    port         = Column(Integer, nullable=False)            # 465 | 587
    chiffrement  = Column(String(10), nullable=False)         # ssl | starttls
    identifiant  = Column(String(255), nullable=False)
    # Chiffré par Fernet (shared/chiffrement.py, clé CLE_CHIFFREMENT) ;
    # jamais renvoyé par l'API ni écrit dans un log
    mot_de_passe_chiffre = Column(Text, nullable=False)
    # Mode test : chaque candidature spontanée part vers l'adresse d'expédition,
    # le vrai destinataire dans l'objet ; rien n'est enregistré comme contacté.
    # Vrai à la création d'un compte (compte_envoi_db), faux pour les comptes
    # antérieurs à la migration 0006
    mode_test    = Column(Boolean, nullable=False, default=False, server_default=false())
    # Dernière connexion et authentification réussies ; remis à NULL quand
    # les paramètres de connexion changent ou que l'authentification échoue
    verifie_le   = Column(DateTime(timezone=True))
    modifie_le   = Column(DateTime(timezone=True), default=maintenant_utc)

    user = relationship("User", back_populates="compte_envoi")


# ─── Mails envoyés par utilisateur et par jour (plafond quotidien) ────────────
class CompteurEnvoi(Base):
    __tablename__ = "compteurs_envoi"
    __table_args__ = (UniqueConstraint("user_id", "jour"),)

    id      = Column(Integer, primary_key=True)
    user_id = _user_id()
    jour    = Column(Date, nullable=False)   # jour calendaire dans FUSEAU_AFFICHAGE
    nombre  = Column(Integer, nullable=False, default=0)

    user = _relation_vers_user("compteurs_envoi")


# ─── Campagnes automatiques d'entreprises à contacter (D213) ──────────────────
class Campagne(Base):
    __tablename__ = "campagnes"
    __table_args__ = (Index("ix_campagnes_user_id", "user_id"),)

    id      = Column(Integer, primary_key=True)
    user_id = _user_id()
    debut   = Column(DateTime(timezone=True), nullable=False)
    fin     = Column(DateTime(timezone=True))
    etat    = Column(String(20), nullable=False, default="en_cours", server_default="en_cours")   # en_cours, terminee, arretee, erreur, interrompue
    bilan   = Column(JSON, nullable=False, default=dict, server_default=text("'{}'"))   # par mode
    journal = Column(Text, nullable=False, default="", server_default="")

    user = _relation_vers_user("campagnes")


# ─── Boîte de réception (D229) ────────────────────────────────────────────────
# Chaque mail de candidature spontanée envoyé, avec son Message-ID : c'est par
# lui (In-Reply-To, References) qu'une réponse est rattachée à son envoi, donc
# à son entreprise et à son mode. Rien pour le mode test.
class Envoi(Base):
    __tablename__ = "envois"
    __table_args__ = (
        UniqueConstraint("user_id", "message_id"),
        Index("ix_envois_user_id_mode", "user_id", "mode"),
    )

    id            = Column(Integer, primary_key=True)
    user_id       = _user_id()
    entreprise_id = Column(Integer, ForeignKey("entreprises.id", ondelete="CASCADE"), nullable=False)
    mode          = Column(String(20), nullable=False)
    message_id    = Column(String(255), nullable=False)   # avec les chevrons : <...@gmail.com>
    destinataires = Column(JSON, nullable=False, default=list, server_default=text("'[]'"))
    envoye_le     = Column(DateTime(timezone=True), nullable=False)
    # application (envoyé par le Chasseur) ; archive (retrouvé dans la boîte, D228)
    origine       = Column(String(20), nullable=False, default="application", server_default="application")

    user = _relation_vers_user("envois")


# Réponse reçue, RATTACHÉE à une candidature (ou à plusieurs possibles) : un
# mail non rattaché n'est jamais enregistré (D229). Le texte gardé est celui
# de la réponse, sans la citation de mon mail.
class ReponseMail(Base):
    __tablename__ = "reponses"
    __table_args__ = (
        UniqueConstraint("user_id", "message_id"),
        Index("ix_reponses_user_id_mode", "user_id", "mode"),
    )

    id            = Column(Integer, primary_key=True)
    user_id       = _user_id()
    message_id    = Column(String(255), nullable=False)
    envoi_id      = Column(Integer, ForeignKey("envois.id", ondelete="SET NULL"), nullable=True)
    entreprise_id = Column(Integer, ForeignKey("entreprises.id", ondelete="CASCADE"), nullable=True)
    mode          = Column(String(20), nullable=False, default="", server_default="")   # vide : à trier
    recu_le       = Column(DateTime(timezone=True), nullable=False)
    expediteur    = Column(String(255), nullable=False, default="", server_default="")
    objet         = Column(String(300), nullable=False, default="", server_default="")
    type          = Column(String(20), nullable=False)    # bounce | automatique | humaine
    # positive | refus | demande_infos | redirection | accuse (D270) | autre ; vide : pas trié par l'IA
    categorie     = Column(String(20), nullable=False, default="", server_default="")
    justification = Column(Text, nullable=False, default="", server_default="")   # phrase du mail
    texte         = Column(Text, nullable=False, default="", server_default="")
    brouillon     = Column(Text, nullable=False, default="", server_default="")
    brouillon_note = Column(Text, nullable=False, default="", server_default="")  # refus du brouillon...
    # traitee | a_trier (à trier à la main) | repondue (j'ai déjà répondu)
    etat          = Column(String(20), nullable=False, default="traitee", server_default="traitee")
    raison_a_trier = Column(Text, nullable=False, default="", server_default="")
    candidats     = Column(JSON, nullable=False, default=list, server_default=text("'[]'"))
    adresse       = Column(String(255), nullable=False, default="", server_default="")   # bounce : adresse visée
    code_bounce   = Column(String(10), nullable=False, default="", server_default="")    # 5.1.1, 4.2.2...
    raison_bounce = Column(String(30), nullable=False, default="", server_default="")    # inexistante...
    statut_avant  = Column(String(30), nullable=False, default="", server_default="")
    statut_apres  = Column(String(30), nullable=False, default="", server_default="")
    note_le       = Column(DateTime(timezone=True), default=maintenant_utc)
    # Actions à faire tirées du mail (D236) : [{"type": "lien" | "adresse", "valeur", "faite"}]
    actions       = Column(JSON, nullable=False, default=list, server_default=text("'[]'"))
    # Vue par la notification groupée du relevé (D242) : jamais deux fois ; vide : pas encore
    notifiee_le   = Column(DateTime(timezone=True), nullable=True)
    # Brouillon de réponse déposé dans Gmail (D267) : jamais deux fois ; vide : pas encore
    brouillon_gmail_le = Column(DateTime(timezone=True), nullable=True)

    user = _relation_vers_user("reponses")


# Verdict DNS d'un domaine (D252) : MX, ou A/AAAA, présents (valide) ; NXDOMAIN,
# MX nul ou rien (invalide). Commun à tous les utilisateurs ; gardé 30 jours.
# Une panne DNS n'est jamais notée.
class DomaineMx(Base):
    __tablename__ = "domaines_mx"

    id          = Column(Integer, primary_key=True)
    domaine     = Column(String(255), nullable=False, unique=True)
    etat        = Column(String(20), nullable=False)                                   # valide | invalide
    raison      = Column(String(30), nullable=False, default="", server_default="")    # domaine_inexistant...
    detail      = Column(String(100), nullable=False, default="", server_default="")
    verifie_le  = Column(DateTime(timezone=True), nullable=False, default=maintenant_utc)


# Temps de trajet en transports (D256), par couple départ et arrivée
# (coordonnées arrondies à 4 décimales, « lat,lon ») : cache du calculateur
# PRIM. Une erreur ou un quota atteint n'y est jamais écrit.
class Trajet(Base):
    __tablename__ = "trajets"
    __table_args__ = (UniqueConstraint("user_id", "depart", "arrivee"),)

    id              = Column(Integer, primary_key=True)
    user_id         = _user_id()
    depart          = Column(String(30), nullable=False)
    arrivee         = Column(String(30), nullable=False)
    minutes         = Column(Integer, nullable=True)        # None : aucun trajet trouvé
    correspondances = Column(Integer, nullable=True)
    a_pied          = Column(Boolean, nullable=False, default=False, server_default=false())
    jour            = Column(Date, nullable=False)          # mardi de référence, arrivée à 9 h
    calcule_le      = Column(DateTime(timezone=True), nullable=False, default=maintenant_utc)


# Rangement Gmail d'un mail rattaché (D250) : libellé Chasseur/<Mode>/<Catégorie>
# posé, archivé ou non. Sert au relevé horaire (ne refait que ce qui a
# changé) et à l'annulation (ne remet dans la boîte de réception que les
# mails que le rangement en a sortis).
class LibelleGmail(Base):
    __tablename__ = "libelles_gmail"
    __table_args__ = (UniqueConstraint("user_id", "message_id"),)

    id            = Column(Integer, primary_key=True)
    user_id       = _user_id()
    message_id    = Column(String(255), nullable=False)
    libelle       = Column(String(120), nullable=False)       # nom décodé : Chasseur/Stage/À répondre
    # range | introuvable (pas dans « Tous les messages ») | plusieurs (même Message-ID)
    etat          = Column(String(20), nullable=False, default="range", server_default="range")
    archive       = Column(Boolean, nullable=False, default=False, server_default=text("0"))   # \Inbox retiré par nous
    range_le      = Column(DateTime(timezone=True), nullable=False, default=maintenant_utc)


# Tout changement de statut d'une candidature spontanée, à la main ou par la
# boîte : sert à protéger les statuts posés à la main et à annuler (D229).
class HistoriqueStatut(Base):
    __tablename__ = "historique_statuts"
    __table_args__ = (Index("ix_historique_statuts_user_id_entreprise_id", "user_id", "entreprise_id"),)

    id            = Column(Integer, primary_key=True)
    user_id       = _user_id()
    entreprise_id = Column(Integer, ForeignKey("entreprises.id", ondelete="CASCADE"), nullable=False)
    mode          = Column(String(20), nullable=False)
    ancien        = Column(String(30), nullable=False, default="", server_default="")
    nouveau       = Column(String(30), nullable=False)
    source        = Column(String(20), nullable=False)   # manuel | boite | annulation
    reponse_id    = Column(Integer, ForeignKey("reponses.id", ondelete="SET NULL"), nullable=True)
    le            = Column(DateTime(timezone=True), nullable=False, default=maintenant_utc)
    annule_le     = Column(DateTime(timezone=True), nullable=True)

    user = _relation_vers_user("historique_statuts")


# État connu d'une adresse, pour tous les modes : invalide (bounce définitif
# 5.x.x, jamais réutilisée) ou valide_confirmee (réponse humaine reçue, D228).
class EtatAdresse(Base):
    __tablename__ = "etats_adresses"
    __table_args__ = (UniqueConstraint("user_id", "email"),)

    id         = Column(Integer, primary_key=True)
    user_id    = _user_id()
    email      = Column(String(255), nullable=False)
    etat       = Column(String(20), nullable=False)    # invalide | valide_confirmee
    code       = Column(String(10), nullable=False, default="", server_default="")
    raison     = Column(String(30), nullable=False, default="", server_default="")
    reponse_id = Column(Integer, ForeignKey("reponses.id", ondelete="SET NULL"), nullable=True)
    note_le    = Column(DateTime(timezone=True), nullable=False, default=maintenant_utc)

    user = _relation_vers_user("etats_adresses")


# Relance proposée d'une candidature spontanée restée sans réponse humaine
# (D238) : une seule par entreprise, tous modes confondus ; jamais envoyée
# sans un clic.
class Relance(Base):
    __tablename__ = "relances"
    __table_args__ = (UniqueConstraint("user_id", "entreprise_id"),)

    id            = Column(Integer, primary_key=True)
    user_id       = _user_id()
    entreprise_id = Column(Integer, ForeignKey("entreprises.id", ondelete="CASCADE"), nullable=False)
    mode          = Column(String(20), nullable=False)
    destinataire  = Column(String(255), nullable=False, default="", server_default="")
    objet         = Column(String(300), nullable=False, default="", server_default="")
    brouillon     = Column(Text, nullable=False, default="", server_default="")
    brouillon_note = Column(Text, nullable=False, default="", server_default="")
    etat          = Column(String(20), nullable=False, default="proposee", server_default="proposee")  # proposee | envoyee | ignoree
    message_id    = Column(String(255), nullable=False, default="", server_default="")
    propose_le    = Column(DateTime(timezone=True), nullable=False, default=maintenant_utc)
    notifiee_le   = Column(DateTime(timezone=True), nullable=True)
    envoyee_le    = Column(DateTime(timezone=True), nullable=True)

    user = _relation_vers_user("relances")


# Candidature externe proposée (D269) : accusé de réception repéré par l'objet,
# ou mail portant le libellé « Chasseur/À rattacher ». Rien n'est créé avant
# confirmation ; une seule proposition par Message-ID, jamais reproposée.
class PropositionExterne(Base):
    __tablename__ = "propositions_externes"
    __table_args__ = (UniqueConstraint("user_id", "message_id"),)

    id             = Column(Integer, primary_key=True)
    user_id        = _user_id()
    message_id     = Column(String(255), nullable=False)
    origine        = Column(String(20), nullable=False)    # accuse | a_rattacher
    recu_le        = Column(DateTime(timezone=True), nullable=False)
    expediteur     = Column(String(255), nullable=False, default="", server_default="")
    nom_expediteur = Column(String(200), nullable=False, default="", server_default="")
    destinataires  = Column(JSON, nullable=False, default=list, server_default=text("'[]'"))   # mail écrit par moi
    objet          = Column(String(300), nullable=False, default="", server_default="")
    type_mail      = Column(String(20), nullable=False, default="", server_default="")   # automatique | humaine | envoye
    texte          = Column(Text, nullable=False, default="", server_default="")
    # Pré-remplissage, modifiable à la confirmation
    plateforme     = Column(String(60), nullable=False, default="", server_default="")
    entreprise     = Column(String(300), nullable=False, default="", server_default="")
    poste          = Column(String(300), nullable=False, default="", server_default="")
    mode           = Column(String(20), nullable=False, default="", server_default="")
    # Tri du relevé (D231) : catégorie, phrase recopiée du mail, statut proposé
    categorie      = Column(String(20), nullable=False, default="", server_default="")
    justification  = Column(Text, nullable=False, default="", server_default="")
    raison_a_trier = Column(Text, nullable=False, default="", server_default="")
    statut_propose = Column(String(30), nullable=False, default="envoye", server_default="envoye")
    etat           = Column(String(20), nullable=False, default="a_traiter", server_default="a_traiter")  # a_traiter | confirmee | ignoree
    entreprise_id  = Column(Integer, ForeignKey("entreprises.id", ondelete="SET NULL"), nullable=True)
    cree_le        = Column(DateTime(timezone=True), nullable=False, default=maintenant_utc)
    traitee_le     = Column(DateTime(timezone=True), nullable=True)
    # Libellé « Chasseur/À rattacher » retiré (ou absent) après traitement
    libelle_retire_le = Column(DateTime(timezone=True), nullable=True)

    user = _relation_vers_user("propositions_externes")


class Invitation(Base):
    """Code d'invitation à usage unique (securite), créé par l'administratrice
    dans Paramètres. Seule l'empreinte SHA-256 du code est gardée : le code
    n'est affiché qu'une fois, à sa création. Valable INVITATION_JOURS jours,
    consommé par la première inscription qui le donne."""
    __tablename__ = "invitations"

    id           = Column(Integer, primary_key=True)
    empreinte    = Column(String(64), nullable=False, unique=True)
    cree_par     = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    cree_le      = Column(DateTime(timezone=True), nullable=False, default=maintenant_utc)
    expire_le    = Column(DateTime(timezone=True), nullable=False)
    utilisee_le  = Column(DateTime(timezone=True), nullable=True)
    utilisee_par = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


# ─── Notifications push (automatisation) ──────────────────────────────────────
# Un abonnement par appareil (navigateur ou application installée) : plusieurs
# par compte. Supprimé quand le service de push répond qu'il a expiré (404, 410).
class AbonnementPush(Base):
    __tablename__ = "abonnements_push"
    __table_args__ = (Index("ix_abonnements_push_user_id", "user_id"),)

    id         = Column(Integer, primary_key=True)
    user_id    = _user_id()
    endpoint   = Column(Text, nullable=False, unique=True)   # adresse chez Apple, Google, Mozilla
    p256dh     = Column(String(200), nullable=False)
    auth       = Column(String(100), nullable=False)
    appareil   = Column(String(100), nullable=False, default="", server_default="")   # « iPhone, Safari »
    cree_le    = Column(DateTime(timezone=True), nullable=False, default=maintenant_utc)
    utilise_le = Column(DateTime(timezone=True), nullable=True)   # dernier envoi accepté
    dernier_code = Column(Integer, nullable=True)                  # dernière réponse du service

    user = _relation_vers_user("abonnements_push")


# ─── Envoi programmé (D274) ───────────────────────────────────────────────────
# Une journée d'envoi par compte, mode et jour : liste du jour (validée ou non),
# entreprises déjà traitées, prochain envoi ; tenue par le planificateur.
class JourneeEnvoi(Base):
    __tablename__ = "journees_envoi"
    __table_args__ = (UniqueConstraint("user_id", "mode", "jour"),)

    id         = Column(Integer, primary_key=True)
    user_id    = _user_id()
    mode       = Column(String(20), nullable=False)
    jour       = Column(Date, nullable=False)               # jour d'envoi, heure de FUSEAU_AFFICHAGE
    # recherche | a_valider | validee | terminee | vide | expiree | annulee
    etat       = Column(String(20), nullable=False, default="recherche", server_default="recherche")
    liste      = Column(JSON, nullable=False, default=list, server_default=text("'[]'"))   # [{"id", "adresses"}]
    faits      = Column(JSON, nullable=False, default=list, server_default=text("'[]'"))   # ids déjà traités
    pretes     = Column(Integer, nullable=False, default=0, server_default="0")   # prêtes à la fin de la recherche
    envoyes    = Column(Integer, nullable=False, default=0, server_default="0")
    echecs     = Column(Integer, nullable=False, default=0, server_default="0")
    prochain_le = Column(DateTime(timezone=True), nullable=True)
    valide_le  = Column(DateTime(timezone=True), nullable=True)
    notifiees  = Column(JSON, nullable=False, default=list, server_default=text("'[]'"))   # types déjà envoyés
    note       = Column(Text, nullable=False, default="", server_default="")
    cree_le    = Column(DateTime(timezone=True), nullable=False, default=maintenant_utc)

    user = _relation_vers_user("journees_envoi")

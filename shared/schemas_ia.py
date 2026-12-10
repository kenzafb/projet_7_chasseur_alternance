"""
shared/schemas_ia.py
====================
Réponses attendues de l'IA, en modèles Pydantic. Leur schéma JSON est
imposé au serveur (shared.ia.appeler_structure) et chaque réponse est
validée avec eux : un champ manquant ou du mauvais type, et la réponse est
redemandée une fois puis abandonnée. Rien n'est complété par défaut.

Champs tous obligatoires et types simples : un petit modèle suit mieux un
schéma court, et la grammaire de sortie d'Ollama n'en prend que l'essentiel.
Les longueurs (trois points forts...) sont ramenées après validation.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _Reponse(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class AnalyseOffre(_Reponse):
    """Analyse d'une offre, dans tous les modes."""
    # Ni minimum ni maximum dans le schéma (Ollama les ignore) : bornes en Python
    score: int = Field(description="Note de 0 à 10")
    # Pas de champ d'éligibilité : le modèle ne décide jamais qu'une offre
    # est inéligible (D99), seules les règles de shared/eligibilite.py le font
    points_forts: list[str] = Field(description="3 au plus")
    points_faibles: list[str] = Field(description="2 au plus")
    domaine: str = Field(description="Catégorie métier en 2 à 4 mots")
    resume: str = Field(description="12 mots au plus")
    # Extraits de l'offre, sans jugement : l'éligibilité qui en dépend est
    # décidée en Python (shared/eligibilite.py, D94)
    niveau_requis: Literal["bac", "bac+2", "bac+3", "bac+4", "bac+5", "non_precise"] = Field(
        description="Niveau d'études exigé ou demandé par l'offre")
    duree_mois: float | None = Field(description="Durée du contrat ou du stage en mois, ou null")
    date_debut_offre: str | None = Field(description="Début écrit dans l'offre, ou null")
    alternance_seulement: bool = Field(description="Vrai si l'offre n'existe qu'en alternance ou apprentissage")
    niveau_exigence: Literal["exige", "souhaite", "non_precise"] = Field(
        description="Le niveau est-il exigé, seulement souhaité, ou non précisé")

    @field_validator("duree_mois")
    @classmethod
    def _duree(cls, duree):
        """Durée nulle ou négative : non précisée."""
        return duree if duree and duree > 0 else None

    @field_validator("score")
    @classmethod
    def _borne(cls, score):
        """Score ramené à 0..10 en Python, quoi que le modèle ait écrit."""
        return max(0, min(10, score))

    @field_validator("points_forts", "points_faibles")
    @classmethod
    def _sans_vides(cls, valeurs):
        return [v.strip() for v in valeurs if isinstance(v, str) and v.strip()]


class ExtractionOffre(_Reponse):
    """Prompt v2, premier appel (D170) : ce que dit le texte de l'offre, sans
    le profil. Contrôlé contre le texte en Python avant de servir."""
    niveau_requis: Literal["bac", "bac+2", "bac+3", "bac+4", "bac+5", "non_precise"] = Field(
        description="Niveau d'études demandé par l'offre")
    niveau_exigence: Literal["exige", "souhaite", "non_precise"] = Field(description="Exigé, souhaité ou non précisé")
    duree_mois: float | None = Field(description="Durée du contrat ou du stage en mois, ou null")
    date_debut_offre: str | None = Field(description="Début écrit dans l'offre, ou null")
    alternance_seulement: bool = Field(description="Vrai si l'offre n'existe qu'en alternance ou apprentissage")
    experience_exigee_annees: float | None = Field(description="Années d'expérience exigées, ou null")
    experience_exigee_domaine: str | None = Field(description="Domaine de l'expérience exigée, recopié du texte, ou null")
    permis_exige: str | None = Field(description="Code du permis exigé (B, C...), ou null")
    certifications_exigees: list[str] = Field(description="Certifications exigées (CACES, SSIAP...)")
    diplome_etat_exige: bool = Field(description="Vrai si un diplôme d'État est exigé")

    @field_validator("duree_mois", "experience_exigee_annees")
    @classmethod
    def _positif(cls, v):
        return v if v and v > 0 else None

    @field_validator("certifications_exigees")
    @classmethod
    def _sans_vides(cls, valeurs):
        return [v.strip() for v in valeurs if isinstance(v, str) and v.strip()]


CATEGORIES_JUGEMENT = ("Très bien", "Bien", "Moyen", "Faible", "Hors sujet")


class JugementOffre(_Reponse):
    """Prompt v2, second appel (D170) : adéquation en un mot, convertie en
    note par Python."""
    categorie: Literal[CATEGORIES_JUGEMENT] = Field(description="Très bien, Bien, Moyen, Faible ou Hors sujet")
    # Hors sujet : phrase du profil qui l'impose, recopiée ; vérifiée en Python (D170)
    hors_sujet_car: str = Field(description="Phrase du profil qui rend l'offre hors sujet, ou « aucune »")
    points_forts: list[str] = Field(description="3 au plus")
    points_faibles: list[str] = Field(description="2 au plus")
    domaine: str = Field(description="Catégorie métier en 2 à 4 mots")
    resume: str = Field(description="12 mots au plus")

    @field_validator("points_forts", "points_faibles")
    @classmethod
    def _sans_vides(cls, valeurs):
        return [v.strip() for v in valeurs if isinstance(v, str) and v.strip()]


class ParagrapheIA(_Reponse):
    """Le seul paragraphe personnalisé de la lettre, rédigé par l'IA (D106)."""
    paragraphe: str = Field(min_length=1, description="3 à 5 phrases à la première personne")


def modele_avis_emails(douteuses: list[str], trouvees: list[str]) -> type[_Reponse]:
    """Avis de l'IA sur les adresses douteuses d'une entreprise, en un appel.
    valides : sous-ensemble des douteuses ; meilleur_contact : une des adresses
    trouvées dans la page, ou null. Les deux sont des énumérations construites
    à partir des adresses réelles : le modèle ne peut pas en écrire d'autre,
    et la validation Python le vérifie encore."""
    Douteuse = Literal[tuple(douteuses)]
    Trouvee = Literal[tuple(trouvees)]

    class AvisEmails(_Reponse):
        valides: list[Douteuse] = Field(description="Adresses douteuses retenues")
        meilleur_contact: Trouvee | None = Field(description="Meilleure adresse pour candidater, ou null")

        @classmethod
        def schema_ia(cls) -> dict:
            return {"type": "object",
                    "properties": {"valides": {"type": "array", "items": {"type": "string", "enum": list(douteuses)}},
                                   "meilleur_contact": {"enum": [*trouvees, None]}},
                    "required": ["valides", "meilleur_contact"]}

    return AvisEmails


CATEGORIES_REPONSE = ("positive", "refus", "demande_infos", "redirection", "accuse", "autre")   # accuse : D270


class TriReponse(_Reponse):
    """Catégorie d'une réponse humaine à une candidature (D229) et la phrase
    du mail qui la justifie, recopiée ; vérifiée en Python (présente telle
    quelle dans le mail, sinon « à trier à la main »)."""
    categorie: Literal[CATEGORIES_REPONSE] = Field(
        description="positive, refus, demande_infos, redirection, accuse ou autre")
    phrase: str = Field(description="Phrase du mail, recopiée mot pour mot, qui justifie la catégorie")


class AdresseNonDestinee(_Reponse):
    """Une réponse « autre » dit-elle que l'adresse écrite n'est pas faite
    pour une candidature (D237) ? Phrase recopiée, vérifiée en Python."""
    non_destinee: bool = Field(description="true si le mail dit que cette adresse ou ce service ne traite pas les candidatures")
    phrase: str = Field(default="", description="Phrase du mail, recopiée mot pour mot, qui le dit (vide si false)")


class RelanceMail(_Reponse):
    """Brouillon de relance d'une candidature spontanée (D238), jamais envoyé seul."""
    texte: str = Field(min_length=1, description="Corps du mail de relance, sans objet")


class BrouillonReponse(_Reponse):
    """Brouillon de réponse au mail reçu (D229), jamais envoyé seul."""
    texte: str = Field(min_length=1, description="Corps du mail de réponse, sans objet")

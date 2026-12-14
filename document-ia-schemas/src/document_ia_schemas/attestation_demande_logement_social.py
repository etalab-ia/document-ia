from datetime import date
from enum import Enum
from typing import Optional, Type

from pydantic import BaseModel, Field

from document_ia_schemas import BaseDocumentTypeSchema
from document_ia_schemas.base_document_type_schema import FuzzyDate
from document_ia_schemas.field_metrics import Metric
from document_ia_schemas.identity import Identity


class NatureAttestationDemandeLogementSocial(str, Enum):
    ENREGISTREMENT = "enregistrement"
    RENOUVELLEMENT = "renouvellement"
    AUTRE = "autre"


class AttestationDemandeLogementSocialModel(BaseModel):
    nature_attestation: Optional[NatureAttestationDemandeLogementSocial] = Field(
        default=None,
        description=(
            "Nature de l'attestation : `enregistrement` pour une première demande"
            " (attestation d'enregistrement) ; `renouvellement` si le document atteste"
            " du renouvellement d'une demande existante ; `autre` sinon."
        ),
        examples=[NatureAttestationDemandeLogementSocial.ENREGISTREMENT.value],
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    numero_unique: Optional[str] = Field(
        default=None,
        description=(
            "Numéro unique d'enregistrement de la demande, présent après les mentions"
            " « Numéro unique », « Numéro unique d'enregistrement », « N° unique » ou"
            " « Numéro de demande ». Recopier tous les caractères, zéros de tête"
            " compris, sans espaces."
        ),
        examples=["000000000000000001"],
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    demandeur: Identity = Field(
        default=None,
        description=(
            "Nom et prénom du demandeur, sans civilité, au format NOM en majuscules"
            " suivi du ou des prénom(s)."
        ),
        examples=["DUPONT Camille"],
        json_schema_extra={
            "metrics": [
                Metric.TOKEN_SET_EQUALITY,
                Metric.LEVENSHTEIN_DISTANCE,
            ]
        },
    )
    co_demandeur: Identity = Field(
        default=None,
        description=(
            "Nom et prénom du conjoint ou du co-demandeur, s'il est mentionné. Si"
            " absent, renseigner `null`."
        ),
        examples=["DUPONT Alex"],
        json_schema_extra={
            "metrics": [
                Metric.TOKEN_SET_EQUALITY,
                Metric.LEVENSHTEIN_DISTANCE,
            ]
        },
    )
    adresse_demandeur: Optional[str] = Field(
        default=None,
        description=(
            "Adresse postale complète du demandeur, telle qu'elle figure dans le bloc"
            " destinataire, et non celle du service d'enregistrement. Si absente,"
            " renseigner `null`."
        ),
        examples=["12 RUE DES LILAS 44000 NANTES"],
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    date_depot: FuzzyDate = Field(
        default=None,
        description=(
            "Date de dépôt de la demande initiale (format JJ/MM/AAAA), souvent après"
            " « date de dépôt », « demande déposée le » ou « date de la demande"
            " initiale ». Pour un renouvellement, conserver la date initiale et non"
            " celle du renouvellement. Si absente, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_dernier_renouvellement: FuzzyDate = Field(
        default=None,
        description=(
            "Date du dernier renouvellement de la demande (format JJ/MM/AAAA), souvent"
            " après « renouvelée le ». Si absente, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_limite_validite: FuzzyDate = Field(
        default=None,
        description=(
            "Date jusqu'à laquelle la demande est valable ou avant laquelle elle doit"
            " être renouvelée (format JJ/MM/AAAA), si elle est écrite sur le document."
            " Ne pas la calculer à partir de la date de dépôt. Si absente, renseigner"
            " `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_edition: FuzzyDate = Field(
        default=None,
        description=(
            "Date d'édition de l'attestation (format JJ/MM/AAAA), souvent en haut du"
            " document ou après « Fait à …, le … » ou « Le ». Ne pas confondre avec la"
            " date de dépôt de la demande."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    service_enregistreur: Optional[str] = Field(
        default=None,
        description=(
            "Nom du service, du bailleur ou de la collectivité qui a enregistré la"
            " demande, tel qu'écrit sur le document. Si absent, renseigner `null`."
        ),
        examples=["Mairie de Nantes"],
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )


class AttestationDemandeLogementSocialExtractSchema(
    BaseDocumentTypeSchema[AttestationDemandeLogementSocialModel]
):
    type: str = "attestation_demande_logement_social"
    name: str = "Attestation de demande de logement social"
    description: list[str] = [
        "Attestation d'enregistrement ou de renouvellement d'une demande de logement"
        " social (logement locatif social, HLM)",
        "Titre du type \"Attestation d'enregistrement d'une demande de logement"
        ' social" ou "Attestation de renouvellement d\'une demande de logement social"',
        'Contient la mention "Numéro unique" ou "Numéro unique d\'enregistrement"',
        "Indique la date de dépôt de la demande, et parfois la date de renouvellement"
        " ou de fin de validité",
        "Indique le nom et l'adresse du demandeur, et parfois un co-demandeur",
        "Émise par un service d'enregistrement (mairie, bailleur social, préfecture) ou"
        " par le portail national de la demande de logement social",
        "Ne pas confondre avec le formulaire de demande lui-même, ni avec une décision"
        " d'attribution ou de refus de logement",
    ]
    examples: list[AttestationDemandeLogementSocialModel] = [
        AttestationDemandeLogementSocialModel(
            nature_attestation=NatureAttestationDemandeLogementSocial.ENREGISTREMENT,
            numero_unique="000000000000000001",
            demandeur="DUPONT Camille",
            co_demandeur=None,
            adresse_demandeur="12 RUE DES LILAS 44000 NANTES",
            date_depot=date(2026, 2, 16),
            date_dernier_renouvellement=None,
            date_limite_validite=None,
            date_edition=date(2026, 2, 18),
            service_enregistreur="Mairie de Nantes",
        ),
        AttestationDemandeLogementSocialModel(
            nature_attestation=NatureAttestationDemandeLogementSocial.RENOUVELLEMENT,
            numero_unique="000000000000000002",
            demandeur="MARTIN Sacha",
            co_demandeur="MARTIN Jules",
            adresse_demandeur="4 CHEMIN DU MOULIN 34000 MONTPELLIER",
            date_depot=date(2021, 9, 6),
            date_dernier_renouvellement=date(2026, 8, 24),
            date_limite_validite=date(2027, 9, 6),
            date_edition=date(2026, 8, 25),
            service_enregistreur=None,
        ),
    ]

    document_model: Type[AttestationDemandeLogementSocialModel] = (
        AttestationDemandeLogementSocialModel
    )

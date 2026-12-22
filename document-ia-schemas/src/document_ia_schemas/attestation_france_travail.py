from datetime import date
from enum import Enum
from typing import Optional, Type

from pydantic import BaseModel, Field

from document_ia_schemas import BaseDocumentTypeSchema
from document_ia_schemas.base_document_type_schema import FuzzyDate
from document_ia_schemas.field_metrics import Metric
from document_ia_schemas.identity import Identity


class NatureDocumentFranceTravail(str, Enum):
    AVIS_SITUATION = "avis_situation"
    ATTESTATION_PAIEMENT = "attestation_paiement"
    NOTIFICATION_DROITS = "notification_droits"
    AUTRE = "autre"


class TypeAllocationFranceTravail(str, Enum):
    ARE = "are"
    AREF = "aref"
    ASS = "ass"
    ASP = "asp"
    AUTRE = "autre"


class PaiementFranceTravailModel(BaseModel):
    libelle: Optional[str] = Field(
        default=None,
        description=(
            "Libellé de l'allocation tel qu'écrit sur la ligne de paiement, sans le"
            " reformuler (ex : « Allocation d'aide au retour à l'emploi »)."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    type_allocation: Optional[TypeAllocationFranceTravail] = Field(
        default=None,
        description=(
            "Catégorie normalisée de l'allocation, déduite du libellé :"
            " `are` (« ARE », allocation d'aide au retour à l'emploi) ;"
            " `aref` (« AREF », allocation d'aide au retour à l'emploi formation) ;"
            " `ass` (« ASS », allocation de solidarité spécifique) ;"
            " `asp` (« ASP », allocation de sécurisation professionnelle) ;"
            " `autre` pour toute autre allocation ou aide."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    periode_debut: FuzzyDate = Field(
        default=None,
        description=(
            "Premier jour de la période indemnisée par la ligne (format JJ/MM/AAAA)."
            " Si la ligne porte sur un mois (ex : « septembre 2026 » ou"
            " « 09/2026 »), renseigner le premier jour de ce mois. Ne pas confondre"
            " avec la date de paiement. Si absente, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    periode_fin: FuzzyDate = Field(
        default=None,
        description=(
            "Dernier jour de la période indemnisée par la ligne (format JJ/MM/AAAA)."
            " Si la ligne porte sur un mois, renseigner le dernier jour de ce mois."
            " Si absente, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_paiement: FuzzyDate = Field(
        default=None,
        description=(
            "Date à laquelle le paiement a été effectué (format JJ/MM/AAAA). Si"
            " absente, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    nombre_jours: Optional[int] = Field(
        default=None,
        description=(
            "Nombre de jours indemnisés sur la période, tel qu'écrit sur la ligne. Ne"
            " pas le calculer à partir des dates. Si absent, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.COMPARE_NUMBER},
    )
    montant_net: Optional[float] = Field(
        default=None,
        description=(
            "Montant net versé en euros pour la période, tel qu'écrit sur la ligne"
            " (mentions « net », « net à payer », « montant versé »). Ne pas renseigner"
            " ici un montant journalier. Si absent, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.COMPARE_NUMBER},
    )


class AttestationFranceTravailModel(BaseModel):
    nature_document: Optional[NatureDocumentFranceTravail] = Field(
        default=None,
        description=(
            "Nature du document : `avis_situation` s'il atteste de l'inscription ou de"
            " la situation du demandeur d'emploi ; `attestation_paiement` s'il liste"
            " des paiements ou atteste de montants versés ; `notification_droits`"
            " s'il notifie l'ouverture, la reprise ou le rechargement de droits ;"
            " `autre` sinon."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    demandeur_emploi: Identity = Field(
        default=None,
        description=(
            "Nom et prénom du demandeur d'emploi, sans civilité, au format NOM en"
            " majuscules suivi du ou des prénom(s)."
        ),
        json_schema_extra={
            "metrics": [
                Metric.TOKEN_SET_EQUALITY,
                Metric.LEVENSHTEIN_DISTANCE,
            ]
        },
    )
    adresse_demandeur_emploi: Optional[str] = Field(
        default=None,
        description=(
            "Adresse postale complète du demandeur d'emploi, telle qu'elle figure dans"
            " le bloc destinataire, et non celle de l'agence. Si absente, renseigner"
            " `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    identifiant_france_travail: Optional[str] = Field(
        default=None,
        description=(
            "Identifiant du demandeur d'emploi, présent après les mentions"
            " « Identifiant », « N° identifiant » ou « Identifiant France Travail »."
            " Recopier les caractères sans espaces. Ne jamais renseigner le numéro de"
            " sécurité sociale."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    date_edition: FuzzyDate = Field(
        default=None,
        description=(
            "Date d'édition du document (format JJ/MM/AAAA), souvent en haut du"
            " document ou après « Fait à …, le … » ou « Le ». Ne pas confondre avec"
            " les dates d'inscription ou de paiement."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_inscription: FuzzyDate = Field(
        default=None,
        description=(
            "Date d'inscription sur la liste des demandeurs d'emploi (format"
            " JJ/MM/AAAA), souvent après « inscrit(e) depuis le ». Si absente,"
            " renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_fin_inscription: FuzzyDate = Field(
        default=None,
        description=(
            "Date de fin ou de cessation d'inscription (format JJ/MM/AAAA), si le"
            " document en mentionne une. Si absente, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    categorie_inscription: Optional[str] = Field(
        default=None,
        description=(
            "Catégorie d'inscription telle qu'écrite sur le document, sans le mot"
            " « catégorie » (ex : « A » ou « 1 »). Si absente, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    allocation_journaliere_brute: Optional[float] = Field(
        default=None,
        description=(
            "Montant journalier brut de l'allocation, en euros, tel qu'écrit sur le"
            " document (mentions « brut », « montant brut journalier »). Ne pas le"
            " calculer à partir du net. Si absent, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.COMPARE_NUMBER},
    )
    allocation_journaliere_nette: Optional[float] = Field(
        default=None,
        description=(
            "Montant journalier net de l'allocation, en euros, tel qu'écrit sur le"
            " document (ex : « 31,00 € net par jour »). Ne pas le calculer à partir du"
            " brut. Si le document indique un montant journalier sans préciser brut ou"
            " net, le renseigner ici. Si absent, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.COMPARE_NUMBER},
    )
    paiements: list[PaiementFranceTravailModel] = Field(
        default_factory=list,
        description=(
            "Paiements listés sur le document : une entrée par ligne de paiement. Ne"
            " pas inclure les lignes de total, ni les retenues et trop-perçus. Liste"
            " vide si le document n'indique aucun paiement."
        ),
        json_schema_extra={"metrics": Metric.DEEP_EQUALITY},
    )


class AttestationFranceTravailExtractSchema(
    BaseDocumentTypeSchema[AttestationFranceTravailModel]
):
    type: str = "attestation_france_travail"
    name: str = "Attestation France Travail"
    description: list[str] = [
        "Document remis par France Travail (anciennement Pôle emploi) à un demandeur"
        " d'emploi : avis de situation, attestation ou relevé de paiement, notification"
        " de droits",
        'Contient le logo ou les mentions "France Travail", "francetravail.fr" ou "Pôle'
        ' emploi"',
        'Titre du type "Avis de situation", "Attestation de paiement", "Relevé de'
        ' situation" ou "Notification de droits"',
        "Indique le nom, l'adresse et l'identifiant du demandeur d'emploi",
        "Peut indiquer la date et la catégorie d'inscription sur la liste des"
        " demandeurs d'emploi",
        "Peut lister des paiements d'allocations (ARE, AREF, ASS, ASP) avec leur"
        " période et leur montant",
        "Ne pas confondre avec l'attestation remplie par l'employeur à la fin d'un"
        " contrat de travail, qui détaille les salaires versés",
    ]
    examples: list[AttestationFranceTravailModel] = [
        AttestationFranceTravailModel(
            nature_document=NatureDocumentFranceTravail.ATTESTATION_PAIEMENT,
            demandeur_emploi="DUPONT Camille",
            adresse_demandeur_emploi="12 RUE DES LILAS 59000 LILLE",
            identifiant_france_travail="1234567A",
            date_edition=date(2026, 11, 5),
            date_inscription=None,
            date_fin_inscription=None,
            categorie_inscription=None,
            allocation_journaliere_brute=None,
            allocation_journaliere_nette=31.00,
            paiements=[
                PaiementFranceTravailModel(
                    libelle="Allocation d'aide au retour à l'emploi",
                    type_allocation=TypeAllocationFranceTravail.ARE,
                    periode_debut=date(2026, 9, 1),
                    periode_fin=date(2026, 9, 30),
                    date_paiement=date(2026, 10, 2),
                    nombre_jours=30,
                    montant_net=930.00,
                ),
                PaiementFranceTravailModel(
                    libelle="Allocation d'aide au retour à l'emploi",
                    type_allocation=TypeAllocationFranceTravail.ARE,
                    periode_debut=date(2026, 10, 1),
                    periode_fin=date(2026, 10, 31),
                    date_paiement=date(2026, 11, 3),
                    nombre_jours=31,
                    montant_net=961.00,
                ),
            ],
        ),
        AttestationFranceTravailModel(
            nature_document=NatureDocumentFranceTravail.AVIS_SITUATION,
            demandeur_emploi="MARTIN Sacha",
            adresse_demandeur_emploi="4 CHEMIN DU MOULIN 34000 MONTPELLIER",
            identifiant_france_travail="7654321B",
            date_edition=date(2026, 10, 14),
            date_inscription=date(2026, 3, 9),
            date_fin_inscription=None,
            categorie_inscription="1",
            allocation_journaliere_brute=None,
            allocation_journaliere_nette=None,
            paiements=[],
        ),
        AttestationFranceTravailModel(
            nature_document=NatureDocumentFranceTravail.NOTIFICATION_DROITS,
            demandeur_emploi="BERNARD Dominique",
            adresse_demandeur_emploi="7 AVENUE DES PINS 44000 NANTES",
            identifiant_france_travail="2468135C",
            date_edition=date(2026, 7, 8),
            date_inscription=date(2026, 6, 15),
            date_fin_inscription=None,
            categorie_inscription="A",
            allocation_journaliere_brute=42.50,
            allocation_journaliere_nette=None,
            paiements=[],
        ),
    ]

    document_model: Type[AttestationFranceTravailModel] = AttestationFranceTravailModel

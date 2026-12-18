from datetime import date
from enum import Enum
from typing import Optional, Type

from pydantic import BaseModel, Field

from document_ia_schemas import BaseDocumentTypeSchema
from document_ia_schemas.base_document_type_schema import FuzzyDate
from document_ia_schemas.field_metrics import Metric
from document_ia_schemas.identity import Identity


class NatureDocumentPension(str, Enum):
    ATTESTATION_PAIEMENT = "attestation_paiement"
    NOTIFICATION_ATTRIBUTION = "notification_attribution"
    AUTRE = "autre"


class TypePension(str, Enum):
    RETRAITE_BASE = "retraite_base"
    RETRAITE_COMPLEMENTAIRE = "retraite_complementaire"
    REVERSION = "reversion"
    INVALIDITE = "invalidite"
    ASPA = "aspa"
    ASI = "asi"
    AUTRE = "autre"


class PeriodiciteVersement(str, Enum):
    MENSUELLE = "mensuelle"
    TRIMESTRIELLE = "trimestrielle"
    ANNUELLE = "annuelle"
    UNIQUE = "unique"


class VersementPensionModel(BaseModel):
    libelle: Optional[str] = Field(
        default=None,
        description=(
            "Libellé de la pension ou de l'allocation tel qu'écrit sur le document,"
            " sans le reformuler (ex : « Retraite personnelle », « Pension"
            " d'invalidité », « Allocation de solidarité aux personnes âgées »)."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    type_pension: Optional[TypePension] = Field(
        default=None,
        description=(
            "Catégorie normalisée, déduite du libellé et de l'organisme :"
            " `retraite_base` (retraite personnelle d'un régime de base) ;"
            " `retraite_complementaire` (ex : Agirc-Arrco, Ircantec) ;"
            " `reversion` (pension ou retraite de réversion, quel que soit le"
            " régime) ;"
            " `invalidite` (pension d'invalidité de l'assurance invalidité) ;"
            " `aspa` (« ASPA », allocation de solidarité aux personnes âgées,"
            " « minimum vieillesse ») ;"
            " `asi` (« ASI », allocation supplémentaire d'invalidité) ;"
            " `autre` pour toute autre pension ou allocation. Une rente d'accident du"
            " travail ou de maladie professionnelle (« rente AT/MP », « rente"
            " d'incapacité permanente », versée par la CPAM ou la MSA) est classée"
            " `autre` : ce n'est pas une pension d'invalidité."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    periode_debut: FuzzyDate = Field(
        default=None,
        description=(
            "Premier jour de la période concernée par la ligne (format JJ/MM/AAAA)."
            " Si la ligne porte sur un mois (ex : « septembre 2026 » ou"
            " « 09/2026 »), renseigner le premier jour de ce mois. Si absente,"
            " renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    periode_fin: FuzzyDate = Field(
        default=None,
        description=(
            "Dernier jour de la période concernée par la ligne (format JJ/MM/AAAA)."
            " Si la ligne porte sur un mois, renseigner le dernier jour de ce mois."
            " Si absente, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    periodicite: Optional[PeriodiciteVersement] = Field(
        default=None,
        description=(
            "Périodicité à laquelle se rapportent les montants de la ligne :"
            " `mensuelle`, `trimestrielle`, `annuelle`, ou `unique` pour un versement"
            " en une seule fois. Si elle n'est pas indiquée, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    montant_brut: Optional[float] = Field(
        default=None,
        description=(
            "Montant brut en euros, avant prélèvements, tel qu'écrit sur la ligne."
            " Ne pas convertir le montant dans une autre périodicité. Si absent,"
            " renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.COMPARE_NUMBER},
    )
    montant_net: Optional[float] = Field(
        default=None,
        description=(
            "Montant net versé en euros, tel qu'écrit sur la ligne (mentions « net »,"
            " « net à payer », « montant versé »). Ne pas confondre avec le montant"
            " imposable. Ne pas calculer ce montant à partir du brut. Si absent,"
            " renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.COMPARE_NUMBER},
    )


class AttestationPensionModel(BaseModel):
    nature_document: Optional[NatureDocumentPension] = Field(
        default=None,
        description=(
            "Nature du document : `attestation_paiement` s'il atteste des montants"
            " versés sur une période ; `notification_attribution` s'il notifie"
            " l'attribution, la révision ou le titre d'une pension ; `autre` sinon."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    organisme_payeur: Optional[str] = Field(
        default=None,
        description=(
            "Nom de l'organisme qui verse la pension, tel qu'écrit en en-tête (ex :"
            " « Assurance retraite », « Carsat Bretagne », « Agirc-Arrco », « CPAM du"
            " Rhône », « MSA »)."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    beneficiaire: Identity = Field(
        default=None,
        description=(
            "Nom et prénom du bénéficiaire de la pension, sans civilité, au format"
            " NOM en majuscules suivi du ou des prénom(s). Pour une pension de"
            " réversion, renseigner la personne qui perçoit la pension et non le"
            " conjoint décédé."
        ),
        json_schema_extra={
            "metrics": [
                Metric.TOKEN_SET_EQUALITY,
                Metric.LEVENSHTEIN_DISTANCE,
            ]
        },
    )
    adresse_beneficiaire: Optional[str] = Field(
        default=None,
        description=(
            "Adresse postale complète du bénéficiaire, telle qu'elle figure dans le"
            " bloc destinataire. Si absente, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    date_edition: FuzzyDate = Field(
        default=None,
        description=(
            "Date d'édition du document (format JJ/MM/AAAA), souvent en haut du"
            " document ou après « Fait à …, le … » ou « Le ». Ne pas confondre avec"
            " les dates des périodes de versement."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_effet: FuzzyDate = Field(
        default=None,
        description=(
            "Date à partir de laquelle la pension est attribuée (format JJ/MM/AAAA),"
            " souvent après « à compter du », « point de départ » ou « date"
            " d'effet ». Si absente, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    versements: list[VersementPensionModel] = Field(
        default_factory=list,
        description=(
            "Pensions et allocations listées sur le document : une entrée par ligne"
            " de montant telle qu'imprimée sur le document. Une entrée par mois si le"
            " document détaille les montants mois par mois ; conserver la période"
            " globale si le document indique un montant trimestriel ou annuel, sans"
            " le découper. Ne pas inclure les lignes de total ni les lignes de"
            " prélèvements (CSG, CRDS, impôt à la source)."
        ),
        json_schema_extra={"metrics": Metric.DEEP_EQUALITY},
    )


class AttestationPensionExtractSchema(BaseDocumentTypeSchema[AttestationPensionModel]):
    type: str = "attestation_pension"
    name: str = "Attestation de pension ou de retraite"
    description: list[str] = [
        "Attestation de paiement ou notification d'attribution d'une pension de"
        " retraite, de réversion ou d'invalidité, ou de l'allocation de solidarité aux"
        " personnes âgées (ASPA)",
        "Émise par une caisse de retraite ou d'assurance maladie : Assurance retraite,"
        " Cnav, Carsat, Agirc-Arrco, CPAM, MSA, Service des retraites de l'État, CNRACL"
        " ou Ircantec",
        'Titre du type "Attestation de paiement", "Notification de retraite", "Titre'
        " de pension\" ou \"Notification d'attribution d'une pension d'invalidité\"",
        "Indique le nom et l'adresse du bénéficiaire",
        "Liste un ou plusieurs montants, bruts ou nets, avec leur période",
        "Peut indiquer une date d'effet (« à compter du »)",
        "Ne concerne pas les pensions alimentaires",
    ]
    examples: list[AttestationPensionModel] = [
        AttestationPensionModel(
            nature_document=NatureDocumentPension.ATTESTATION_PAIEMENT,
            organisme_payeur="Carsat Bretagne",
            beneficiaire="DUPONT Camille",
            adresse_beneficiaire="12 RUE DES LILAS 35000 RENNES",
            date_edition=date(2026, 10, 12),
            date_effet=None,
            versements=[
                VersementPensionModel(
                    libelle="Retraite personnelle",
                    type_pension=TypePension.RETRAITE_BASE,
                    periode_debut=date(2026, 8, 1),
                    periode_fin=date(2026, 8, 31),
                    periodicite=PeriodiciteVersement.MENSUELLE,
                    montant_brut=740.00,
                    montant_net=712.40,
                ),
                VersementPensionModel(
                    libelle="Allocation de solidarité aux personnes âgées",
                    type_pension=TypePension.ASPA,
                    periode_debut=date(2026, 8, 1),
                    periode_fin=date(2026, 8, 31),
                    periodicite=PeriodiciteVersement.MENSUELLE,
                    montant_brut=None,
                    montant_net=250.00,
                ),
                VersementPensionModel(
                    libelle="Retraite personnelle",
                    type_pension=TypePension.RETRAITE_BASE,
                    periode_debut=date(2026, 9, 1),
                    periode_fin=date(2026, 9, 30),
                    periodicite=PeriodiciteVersement.MENSUELLE,
                    montant_brut=740.00,
                    montant_net=712.40,
                ),
            ],
        ),
        AttestationPensionModel(
            nature_document=NatureDocumentPension.NOTIFICATION_ATTRIBUTION,
            organisme_payeur="CPAM du Rhône",
            beneficiaire="MARTIN Sacha",
            adresse_beneficiaire="4 CHEMIN DU MOULIN 69003 LYON",
            date_edition=date(2026, 5, 20),
            date_effet=date(2026, 6, 1),
            versements=[
                VersementPensionModel(
                    libelle="Pension d'invalidité",
                    type_pension=TypePension.INVALIDITE,
                    periode_debut=date(2026, 6, 1),
                    periode_fin=None,
                    periodicite=PeriodiciteVersement.ANNUELLE,
                    montant_brut=10200.00,
                    montant_net=None,
                ),
            ],
        ),
        AttestationPensionModel(
            nature_document=NatureDocumentPension.ATTESTATION_PAIEMENT,
            organisme_payeur="Agirc-Arrco",
            beneficiaire="BERNARD Dominique",
            adresse_beneficiaire="7 AVENUE DES PINS 33000 BORDEAUX",
            date_edition=date(2026, 2, 3),
            date_effet=None,
            versements=[
                VersementPensionModel(
                    libelle="Retraite complémentaire",
                    type_pension=TypePension.RETRAITE_COMPLEMENTAIRE,
                    periode_debut=date(2025, 1, 1),
                    periode_fin=date(2025, 12, 31),
                    periodicite=PeriodiciteVersement.ANNUELLE,
                    montant_brut=4320.00,
                    montant_net=3950.40,
                ),
                VersementPensionModel(
                    libelle="Retraite complémentaire de réversion",
                    type_pension=TypePension.REVERSION,
                    periode_debut=date(2025, 1, 1),
                    periode_fin=date(2025, 12, 31),
                    periodicite=PeriodiciteVersement.ANNUELLE,
                    montant_brut=1860.00,
                    montant_net=1700.88,
                ),
            ],
        ),
    ]

    document_model: Type[AttestationPensionModel] = AttestationPensionModel

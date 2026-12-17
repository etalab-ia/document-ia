from datetime import date
from enum import Enum
from typing import Optional, Type

from pydantic import BaseModel, Field

from document_ia_schemas import BaseDocumentTypeSchema
from document_ia_schemas.base_document_type_schema import FuzzyDate
from document_ia_schemas.field_metrics import Metric
from document_ia_schemas.identity import Identity


class NatureAttestationCafMsa(str, Enum):
    ATTESTATION_PAIEMENT = "attestation_paiement"
    ATTESTATION_DROITS = "attestation_droits"
    ATTESTATION_QUOTIENT_FAMILIAL = "attestation_quotient_familial"
    AUTRE = "autre"


class OrganismePrestations(str, Enum):
    CAF = "caf"
    MSA = "msa"


class TypePrestationCafMsa(str, Enum):
    ALLOCATIONS_FAMILIALES = "allocations_familiales"
    COMPLEMENT_FAMILIAL = "complement_familial"
    ALLOCATION_SOUTIEN_FAMILIAL = "allocation_soutien_familial"
    ALLOCATION_RENTREE_SCOLAIRE = "allocation_rentree_scolaire"
    PAJE = "paje"
    AAH = "aah"
    AEEH = "aeeh"
    AJPP = "ajpp"
    RSA = "rsa"
    PRIME_ACTIVITE = "prime_activite"
    AIDE_LOGEMENT = "aide_logement"
    AUTRE = "autre"


class PrestationCafMsaModel(BaseModel):
    libelle: Optional[str] = Field(
        default=None,
        description=(
            "Libellé de la prestation tel qu'écrit sur l'attestation, sans le"
            " reformuler (ex : « Allocations familiales », « RSA socle »,"
            " « Prime d'activité », « AAH », « Prestation d'accueil du jeune enfant"
            " allocation de base »)."
        ),
        examples=["Allocations familiales"],
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    type_prestation: Optional[TypePrestationCafMsa] = Field(
        default=None,
        description=(
            "Catégorie normalisée de la prestation, déduite du libellé :"
            " `allocations_familiales` (« AF », « allocations familiales »,"
            " majoration pour âge, allocation forfaitaire) ;"
            " `complement_familial` (« CF ») ;"
            " `allocation_soutien_familial` (« ASF ») ;"
            " `allocation_rentree_scolaire` (« ARS ») ;"
            " `paje` (« PAJE », allocation de base, prime à la naissance ou à"
            " l'adoption, PreParE, complément de libre choix du mode de garde"
            " « CMG ») ;"
            " `aah` (« AAH », allocation aux adultes handicapés et ses compléments) ;"
            " `aeeh` (« AEEH », allocation d'éducation de l'enfant handicapé et ses"
            " compléments) ;"
            " `ajpp` (« AJPP », allocation journalière de présence parentale) ;"
            " `rsa` (« RSA », revenu de solidarité active, socle ou majoré) ;"
            " `prime_activite` (« PPA », prime d'activité) ;"
            " `aide_logement` (« APL », « ALF », « ALS », aide personnalisée au"
            " logement ou allocation de logement, y compris lorsqu'elle est versée"
            " au bailleur) ;"
            " `autre` pour toute autre prestation."
        ),
        examples=[TypePrestationCafMsa.ALLOCATIONS_FAMILIALES.value],
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    periode_debut: FuzzyDate = Field(
        default=None,
        description=(
            "Premier jour de la période de droit concernée par la ligne (format"
            " JJ/MM/AAAA). Si la ligne porte sur un mois (ex : « septembre 2026 »"
            " ou « 09/2026 »), renseigner le premier jour de ce mois. Si absente,"
            " renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    periode_fin: FuzzyDate = Field(
        default=None,
        description=(
            "Dernier jour de la période de droit concernée par la ligne (format"
            " JJ/MM/AAAA). Si la ligne porte sur un mois, renseigner le dernier jour"
            " de ce mois. Si absente, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    montant: Optional[float] = Field(
        default=None,
        description=(
            "Montant en euros tel qu'indiqué sur la ligne (colonne « montant »,"
            " « montant net » ou « montant versé »), qu'il s'agisse d'un montant"
            " mensuel ou d'un versement ponctuel (ex : allocation de rentrée"
            " scolaire, prime à la naissance). Si absent, renseigner `null`."
        ),
        examples=[148.52],
        json_schema_extra={"metrics": Metric.COMPARE_NUMBER},
    )


class PersonneFoyerCafMsaModel(BaseModel):
    identite: Identity = Field(
        default=None,
        description=(
            "Nom et prénom d'une personne listée dans la composition du foyer ou"
            " parmi les enfants à charge, autre que l'allocataire et son conjoint,"
            " sans civilité, au format NOM en majuscules suivi du ou des prénom(s)."
        ),
        examples=["DUPONT Léa"],
        json_schema_extra={
            "metrics": [
                Metric.TOKEN_SET_EQUALITY,
                Metric.LEVENSHTEIN_DISTANCE,
            ]
        },
    )
    date_naissance: FuzzyDate = Field(
        default=None,
        description=(
            "Date de naissance de la personne (format JJ/MM/AAAA). Si absente,"
            " renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )


class AttestationCafMsaModel(BaseModel):
    nature_document: Optional[NatureAttestationCafMsa] = Field(
        default=None,
        description=(
            "Nature de l'attestation telle qu'indiquée dans le titre du document :"
            " `attestation_paiement` (« Attestation de paiement » ou « Attestation"
            " de paiements ») ; `attestation_droits` (« Attestation de droits »,"
            " « Attestation de droits et paiements » ou « Attestation de"
            " prestations ») ; `attestation_quotient_familial` (« Attestation de"
            " quotient familial ») ; `autre` pour toute autre attestation CAF/MSA."
        ),
        examples=[NatureAttestationCafMsa.ATTESTATION_PAIEMENT.value],
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    organisme: Optional[OrganismePrestations] = Field(
        default=None,
        description=(
            "Organisme qui verse les prestations : `caf` si le document porte le logo"
            " ou les mentions « Caf », « Caisse d'allocations familiales »,"
            " « caf.fr » ; `msa` si le document porte le logo ou les mentions"
            " « MSA », « Mutualité sociale agricole », « msa.fr »."
        ),
        examples=[OrganismePrestations.CAF.value],
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    caisse: Optional[str] = Field(
        default=None,
        description=(
            "Nom de la caisse émettrice tel qu'écrit en en-tête, avec son"
            " département ou sa région (ex : « Caf de la Gironde », « MSA Auvergne »)."
        ),
        examples=["Caf de la Gironde"],
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    numero_allocataire: Optional[str] = Field(
        default=None,
        description=(
            "Numéro d'allocataire ou numéro de dossier, présent après les mentions"
            " « N° allocataire », « Numéro d'allocataire », « Matricule » ou"
            " « N° de dossier ». Recopier les chiffres sans espaces sans supprimer"
            " les zéros en tête."
        ),
        examples=["1234567"],
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    allocataire: Identity = Field(
        default=None,
        description=(
            "Nom et prénom de l'allocataire, sans civilité, au format NOM en"
            " majuscules suivi du ou des prénom(s). Il figure dans le bloc"
            " destinataire et après « certifie que » ou « Allocataire »."
        ),
        examples=["DUPONT Camille"],
        json_schema_extra={
            "metrics": [
                Metric.TOKEN_SET_EQUALITY,
                Metric.LEVENSHTEIN_DISTANCE,
            ]
        },
    )
    conjoint: Identity = Field(
        default=None,
        description=(
            "Nom et prénom du conjoint, concubin ou partenaire de PACS, sans civilité,"
            " au format NOM en majuscules suivi du ou des prénom(s), s'il est"
            " mentionné (mentions « Conjoint », « et Madame », « et Monsieur »). Si"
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
    adresse_allocataire: Optional[str] = Field(
        default=None,
        description=(
            "Adresse postale complète de l'allocataire, telle qu'elle figure dans le"
            " bloc destinataire. Si absente, renseigner `null`."
        ),
        examples=["12 RUE DES LILAS 33000 BORDEAUX"],
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    date_edition: FuzzyDate = Field(
        default=None,
        description=(
            "Date d'édition ou de délivrance de l'attestation (format JJ/MM/AAAA),"
            " souvent en haut du document ou après « Fait à …, le … », « Édité le »"
            " ou « Le ». Ne pas confondre avec les dates des périodes de droit."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    periode_debut: FuzzyDate = Field(
        default=None,
        description=(
            "Début de la période couverte par l'attestation (format JJ/MM/AAAA),"
            " souvent après « pour la période du » ou « depuis le ». Si la période"
            " est exprimée en mois, renseigner le premier jour du premier mois. Si"
            " absente, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    periode_fin: FuzzyDate = Field(
        default=None,
        description=(
            "Fin de la période couverte par l'attestation (format JJ/MM/AAAA),"
            " souvent après « au ». Si la période est exprimée en mois, renseigner le"
            " dernier jour du dernier mois. Si absente, renseigner `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    prestations: list[PrestationCafMsaModel] = Field(
        default_factory=list,
        description=(
            "Prestations listées sur l'attestation : une entrée par ligne du tableau"
            " des paiements ou des droits tel qu'imprimé sur le document (si le"
            " document détaille mois par mois, créer une entrée par mois ; si le"
            " document indique une période globale pour une prestation, conserver"
            " cette période). Inclure les aides au logement. Ne pas inclure les"
            " lignes de total ni les retenues ou indus."
        ),
        json_schema_extra={"metrics": Metric.DEEP_EQUALITY},
    )
    quotient_familial: Optional[int] = Field(
        default=None,
        description=(
            "Quotient familial indiqué sur l'attestation (mention « quotient"
            " familial » ou « QF »), en euros. Si absent, renseigner `null`."
        ),
        examples=[612],
        json_schema_extra={"metrics": Metric.COMPARE_NUMBER},
    )
    nombre_enfants_a_charge: Optional[int] = Field(
        default=None,
        description=(
            "Nombre d'enfants à charge indiqué sur l'attestation (mentions"
            " « enfants à charge » ou « nombre d'enfants à charge »). Ne pas"
            " confondre avec le nombre total de personnes du foyer (adultes compris)"
            " et ne pas déduire ce nombre des prestations. Si absent, renseigner"
            " `null`."
        ),
        examples=[2],
        json_schema_extra={"metrics": Metric.COMPARE_NUMBER},
    )
    personnes_a_charge: list[PersonneFoyerCafMsaModel] = Field(
        default_factory=list,
        description=(
            "Enfants ou personnes à charge nommément listés dans la composition du"
            " foyer, avec leur date de naissance si elle figure. Liste vide si"
            " l'attestation ne les nomme pas."
        ),
        json_schema_extra={"metrics": Metric.DEEP_EQUALITY},
    )


class AttestationCafMsaExtractSchema(BaseDocumentTypeSchema[AttestationCafMsaModel]):
    type: str = "attestation_caf_msa"
    name: str = "Attestation CAF ou MSA"
    description: list[str] = [
        "Attestation de paiement, attestation de droits ou attestation de quotient"
        " familial émise par une Caisse d'allocations familiales (CAF) ou par la"
        " Mutualité sociale agricole (MSA)",
        'Contient le logo ou les mentions "Caf", "caf.fr", "Caisse d\'allocations'
        ' familiales", "MSA", "msa.fr" ou "Mutualité sociale agricole"',
        'Titre du type "Attestation de paiement", "Attestation de droits",'
        ' "Attestation de quotient familial" ou "Attestation de prestations"',
        'Indique un "N° allocataire" ou un numéro de dossier, le nom de'
        " l'allocataire et son adresse",
        "Liste une ou plusieurs prestations avec leur montant et leur période :"
        " allocations familiales, AAH, AEEH, AJPP, RSA, PAJE, prime d'activité,"
        " aides au logement (APL, ALF, ALS)",
        "Peut indiquer le quotient familial et la composition du foyer (conjoint,"
        " enfants à charge)",
        "Mentionne une date d'édition et souvent une formule du type « certifie que »",
        "Peut contenir un 2D-DOC ou un code de vérification",
    ]
    examples: list[AttestationCafMsaModel] = [
        AttestationCafMsaModel(
            nature_document=NatureAttestationCafMsa.ATTESTATION_PAIEMENT,
            organisme=OrganismePrestations.CAF,
            caisse="Caf de la Gironde",
            numero_allocataire="1234567",
            allocataire="DUPONT Camille",
            conjoint=None,
            adresse_allocataire="12 RUE DES LILAS 33000 BORDEAUX",
            date_edition=date(2026, 10, 5),
            periode_debut=date(2026, 8, 1),
            periode_fin=date(2026, 9, 30),
            prestations=[
                PrestationCafMsaModel(
                    libelle="Allocations familiales",
                    type_prestation=TypePrestationCafMsa.ALLOCATIONS_FAMILIALES,
                    periode_debut=date(2026, 8, 1),
                    periode_fin=date(2026, 8, 31),
                    montant=148.52,
                ),
                PrestationCafMsaModel(
                    libelle="RSA",
                    type_prestation=TypePrestationCafMsa.RSA,
                    periode_debut=date(2026, 8, 1),
                    periode_fin=date(2026, 8, 31),
                    montant=412.30,
                ),
                PrestationCafMsaModel(
                    libelle="Allocations familiales",
                    type_prestation=TypePrestationCafMsa.ALLOCATIONS_FAMILIALES,
                    periode_debut=date(2026, 9, 1),
                    periode_fin=date(2026, 9, 30),
                    montant=148.52,
                ),
                PrestationCafMsaModel(
                    libelle="RSA",
                    type_prestation=TypePrestationCafMsa.RSA,
                    periode_debut=date(2026, 9, 1),
                    periode_fin=date(2026, 9, 30),
                    montant=412.30,
                ),
                PrestationCafMsaModel(
                    libelle="Aide personnalisée au logement",
                    type_prestation=TypePrestationCafMsa.AIDE_LOGEMENT,
                    periode_debut=date(2026, 9, 1),
                    periode_fin=date(2026, 9, 30),
                    montant=286.00,
                ),
            ],
            quotient_familial=None,
            nombre_enfants_a_charge=2,
            personnes_a_charge=[
                PersonneFoyerCafMsaModel(
                    identite="DUPONT Léa",
                    date_naissance=date(2015, 4, 12),
                ),
                PersonneFoyerCafMsaModel(
                    identite="DUPONT Hugo",
                    date_naissance=date(2018, 11, 3),
                ),
            ],
        ),
        AttestationCafMsaModel(
            nature_document=NatureAttestationCafMsa.ATTESTATION_DROITS,
            organisme=OrganismePrestations.MSA,
            caisse="MSA Auvergne",
            numero_allocataire="9876543",
            allocataire="MARTIN Sacha",
            conjoint="MARTIN Jules",
            adresse_allocataire="4 CHEMIN DU MOULIN 63000 CLERMONT-FERRAND",
            date_edition=date(2026, 11, 18),
            periode_debut=date(2026, 7, 1),
            periode_fin=date(2026, 10, 31),
            prestations=[
                PrestationCafMsaModel(
                    libelle="Allocation aux adultes handicapés",
                    type_prestation=TypePrestationCafMsa.AAH,
                    periode_debut=date(2026, 7, 1),
                    periode_fin=date(2026, 10, 31),
                    montant=1033.32,
                ),
                PrestationCafMsaModel(
                    libelle="Prime d'activité",
                    type_prestation=TypePrestationCafMsa.PRIME_ACTIVITE,
                    periode_debut=date(2026, 7, 1),
                    periode_fin=date(2026, 10, 31),
                    montant=95.40,
                ),
                PrestationCafMsaModel(
                    libelle="PAJE allocation de base",
                    type_prestation=TypePrestationCafMsa.PAJE,
                    periode_debut=date(2026, 7, 1),
                    periode_fin=date(2026, 10, 31),
                    montant=184.81,
                ),
            ],
            quotient_familial=540,
            nombre_enfants_a_charge=1,
            personnes_a_charge=[
                PersonneFoyerCafMsaModel(
                    identite="MARTIN Noé",
                    date_naissance=date(2025, 6, 2),
                ),
            ],
        ),
        AttestationCafMsaModel(
            nature_document=NatureAttestationCafMsa.ATTESTATION_QUOTIENT_FAMILIAL,
            organisme=OrganismePrestations.CAF,
            caisse="Caf de Paris",
            numero_allocataire="0456789",
            allocataire="BERNARD Claire",
            conjoint=None,
            adresse_allocataire="25 AVENUE DE LA REPUBLIQUE 75011 PARIS",
            date_edition=date(2026, 9, 10),
            periode_debut=date(2026, 9, 1),
            periode_fin=date(2026, 9, 30),
            prestations=[],
            quotient_familial=612,
            nombre_enfants_a_charge=1,
            personnes_a_charge=[
                PersonneFoyerCafMsaModel(
                    identite="BERNARD Lina",
                    date_naissance=date(2020, 3, 14),
                ),
            ],
        ),
    ]

    document_model: Type[AttestationCafMsaModel] = AttestationCafMsaModel

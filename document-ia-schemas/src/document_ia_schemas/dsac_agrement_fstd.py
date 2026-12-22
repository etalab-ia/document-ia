from typing import Type, Optional, List
from datetime import date

from pydantic import BaseModel, Field

from document_ia_schemas import BaseDocumentTypeSchema
from document_ia_schemas.base_document_type_schema import FuzzyDate
from document_ia_schemas.field_metrics import Metric


class CaracteristiqueFCSModel(BaseModel):
    """Ligne du tableau 'FSTD CAPABILITY SIGNATURE (FCS)' du Form 145 applicable à
    partir du 30 avril 2028 (1 ligne = 1 caractéristique).
    """

    code: Optional[str] = Field(
        default=None,
        description=(
            "Code de la caractéristique, entre parenthèses après son libellé : "
            "FDK, CLH, CLO, SYS, GND, IGE, OGE, SND, VIB, MTN, VIS, NAV, ATM ou "
            "OST."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    niveau_fidelite: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Fidelity level' : 'N', 'G', 'R' ou 'S', avec l'astérisque "
            "ou la mention 'interim' s'ils sont imprimés (ex. 'R*')."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    aeronef_simule: Optional[str] = Field(
        default=None,
        description="Colonne 'Simulated aircraft', telle qu'imprimée. Si vide, `null`.",
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )


class AgrementFSTDModel(BaseModel):
    """Certificat de qualification d'un simulateur d'entraînement au vol (FSTD),
    EASA Form 145. Modèle fixé par l'Appendix IV to Annex VI (Part-ARA) du
    règlement (UE) 1178/2011 : une page de certificat, puis la spécification.
    """

    # --- Autorité et certificat ---
    autorite_emission: Optional[str] = Field(
        default=None,
        description=(
            "Autorité qui délivre le certificat (ex. 'Direction générale de "
            "l'aviation civile', 'Austro Control GmbH', 'European Union Aviation "
            "Safety Agency'). Nom seul, sans adresse."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    pays_autorite: Optional[str] = Field(
        default=None,
        description=(
            "État de l'autorité, en code ISO 3166-1 alpha-2 (ex. 'FR', 'AT'), ou "
            "'EU' si le certificat est délivré par l'EASA. Se déduit de l'autorité "
            "ou du préfixe du code FSTD."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    code_fstd: Optional[str] = Field(
        default=None,
        description=(
            "Code du simulateur, qui sert aussi de numéro de certificat : un "
            "préfixe en lettres propre à l'autorité suivi d'un numéro, tel "
            "qu'imprimé (ex. 'FR-117', 'AT-FFS-1154', 'EU-A0407'). Figure sous le "
            "titre ou après 'FSTD No.', 'Reference'."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    version_formulaire: Optional[str] = Field(
        default=None,
        description=(
            "Version du formulaire en pied de page, sous la forme 'Issue N' (ex. "
            "'EASA Form 145 Issue 1' donne 'Issue 1'). Si le numéro d'issue n'est "
            "pas imprimé, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    revision: Optional[str] = Field(
        default=None,
        description=(
            "Numéro de révision du certificat, s'il est imprimé (ex. après "
            "'Revision'). Sinon `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )

    # --- Simulateur ---
    type_fstd: Optional[str] = Field(
        default=None,
        description=(
            "Type de simulateur, d'après le niveau de qualification : 'FFS' (Full "
            "Flight Simulator), 'FTD' (Flight Training Device), 'FNPT' (Flight and "
            "Navigation Procedures Trainer) ou 'BITD' (Basic Instrument Training "
            "Device)."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    niveau_qualification: Optional[str] = Field(
        default=None,
        description=(
            "Rubrique 'FSTD qualification level' ou 'FSTD type and level', telle "
            "qu'imprimée (ex. 'FFS Level D', 'FNPT II MCC', 'FTD Level 2')."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    categorie_aeronef: Optional[str] = Field(
        default=None,
        description=(
            "Catégorie d'aéronef simulée : 'A' (avion) ou 'H' (hélicoptère). Se "
            "déduit de 'CS-FSTD(A)' / 'CS-FSTD(H)', de 'AEROPLANE' / 'HELICOPTER' "
            "ou du type d'aéronef."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    type_aeronef: Optional[str] = Field(
        default=None,
        description=(
            "Aéronef simulé : rubrique 'Type or variant of aircraft', ou type "
            "imprimé sur la première page, tel qu'imprimé (ex. 'A320-200', 'ATR "
            "72-600')."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    constructeur_fstd: Optional[str] = Field(
        default=None,
        description=(
            "Constructeur du simulateur ('FSTD manufacturer', ou nom placé devant "
            "le numéro de série). À ne pas confondre avec le constructeur de "
            "l'aéronef. Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    numero_serie: Optional[str] = Field(
        default=None,
        description=(
            "Numéro de série du simulateur ('Serial number', 'S/N'), sans le nom "
            "du constructeur. S'il y en a plusieurs (poste de pilotage, "
            "plateforme), les séparer par ' ; '."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    lieu: Optional[str] = Field(
        default=None,
        description=(
            "Lieu d'implantation du simulateur, imprimé après 'located at' / "
            "'situé à' (organisme, site, ville, pays), sur une seule ligne."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    exploitant: Optional[str] = Field(
        default=None,
        description=(
            "Titulaire du certificat, imprimé après 'operated by'. Ne pas le "
            "déduire du lieu : si la mention 'operated by' est absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )

    # --- Spécification ---
    document_reference: Optional[str] = Field(
        default=None,
        description=(
            "Rubrique 'Primary reference document' (PRD), telle qu'imprimée (ex. "
            "'CS-FSTD(A) Issue 2')."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    motorisation: Optional[str] = Field(
        default=None,
        description="Rubrique 'Engine fit', telle qu'imprimée. Si absente, `null`.",
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    capacites_additionnelles: Optional[str] = Field(
        default=None,
        description=(
            "Rubrique 'Additional capabilities' (ex. MCC, UPRT, 'full stall'), "
            "telle qu'imprimée, sur une seule ligne. 'None' ou 'N/A' : `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    restrictions_limitations: Optional[str] = Field(
        default=None,
        description=(
            "Rubrique 'Restrictions or limitations' ou 'Limitations', telle "
            "qu'imprimée. 'None' ou 'N/A' : `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    remarques: Optional[str] = Field(
        default=None,
        description=(
            "Rubrique 'Remarks', ou ligne 'Other' de la rubrique 'Guidance "
            "information for training, testing and checking', telle qu'imprimée. "
            "Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    capacite_fcs: List[CaracteristiqueFCSModel] = Field(
        default_factory=list,
        description=(
            "Tableau 'FSTD CAPABILITY SIGNATURE (FCS)', une ligne par "
            "caractéristique. Les certificats antérieurs à ce tableau n'en ont "
            "pas : liste vide."
        ),
        json_schema_extra={"metrics": Metric.SKIP},
    )

    # --- Dates ---
    date_delivrance_initiale: FuzzyDate = Field(
        default=None,
        description=(
            "'Date of initial issue', lorsqu'elle est imprimée à côté d'une date "
            "de révision. Si le certificat ne porte qu'une seule date, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_delivrance: FuzzyDate = Field(
        default=None,
        description=(
            "Date de délivrance de la présente version du certificat : 'Date of "
            "issue', 'Date de délivrance', 'Date of revision'. Le certificat n'a "
            "pas de date d'expiration."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )


class AgrementFSTDExtractSchema(BaseDocumentTypeSchema[AgrementFSTDModel]):
    type: str = "dsac_agrement_fstd"
    name: str = "Certificat de qualification de simulateur de vol (FSTD, EASA Form 145)"
    description: list[str] = [
        "Certificat de qualification d'un simulateur d'entraînement au vol (FFS, "
        "FTD, FNPT, BITD) au format européen EASA Form 145, délivré par une "
        "autorité nationale ou par l'EASA",
        "Titre 'FLIGHT SIMULATION TRAINING DEVICE (FSTD) QUALIFICATION "
        "CERTIFICATE', souvent doublé dans la langue nationale, mentions 'European "
        "Union', 'Pursuant to Commission Regulation (EU) No 1178/2011', 'has "
        "satisfied the qualification requirements', 'located at'",
        "Pages 'FSTD SPECIFICATION(S)' à rubriques lettrées : type d'aéronef, "
        "niveau de qualification, document de référence, système visuel, "
        "mouvement, motorisation, capacités additionnelles, restrictions. Le "
        "formulaire applicable à partir du 30 avril 2028 y ajoute le tableau 'FSTD "
        "CAPABILITY SIGNATURE (FCS)'",
        "Code FSTD préfixé par des lettres propres à l'autorité (ex. 'FR-117', "
        "'AT-FFS-1154', 'EU-A0407') ; pied de page 'EASA Form 145'",
        "L'EASA délivre aussi une 'FSTD DATA SHEET' d'une page, qui reprend les "
        "mêmes rubriques : en extraire les mêmes champs",
        "Un fichier peut contenir plusieurs certificats pour le même appareil, ou "
        "un rapport d'évaluation à la suite : n'extraire que le premier certificat",
        "À distinguer du certificat d'un organisme de formation (ATO, EASA Form "
        "143), qui cite des codes FSTD dans son tableau de cours",
    ]
    examples: list[AgrementFSTDModel] = [
        AgrementFSTDModel(
            autorite_emission="Direction générale de l'aviation civile",
            pays_autorite="FR",
            code_fstd="FR-1250",
            version_formulaire=None,
            revision=None,
            type_fstd="FFS",
            niveau_qualification="FFS level D",
            categorie_aeronef="A",
            type_aeronef="A320-200",
            constructeur_fstd=None,
            numero_serie="FFS-24-07",
            lieu="Air Formation Garonne - Aéroport de Toulouse Blagnac - France",
            exploitant=None,
            document_reference="CS-FSTD (A) issue 2",
            motorisation="CFM56-5B4",
            capacites_additionnelles="Full/Post stall",
            restrictions_limitations=None,
            remarques="Smoke",
            capacite_fcs=[],
            date_delivrance_initiale=None,
            date_delivrance=date(2025, 4, 14),
        ),
        AgrementFSTDModel(
            autorite_emission="Austro Control GmbH",
            pays_autorite="AT",
            code_fstd="AT-FNPT-1210",
            version_formulaire="Issue 1",
            revision=None,
            type_fstd="FNPT",
            niveau_qualification="FNPT Level II MCC",
            categorie_aeronef="H",
            type_aeronef="Generic twin-engine helicopter",
            constructeur_fstd="Alpen Simulation GmbH",
            numero_serie="FNPT-H-03",
            lieu="Heli Akademie Steinfeld, Wiener Neustadt",
            exploitant=None,
            document_reference="CS-FSTD(H) initial issue",
            motorisation=None,
            capacites_additionnelles="MCC",
            restrictions_limitations="Not qualified for NVIS training",
            remarques=None,
            capacite_fcs=[],
            date_delivrance_initiale=None,
            date_delivrance=date(2024, 9, 3),
        ),
        AgrementFSTDModel(
            autorite_emission="European Union Aviation Safety Agency",
            pays_autorite="EU",
            code_fstd="EU-A0512",
            version_formulaire="Issue 1",
            revision="2",
            type_fstd="FFS",
            niveau_qualification="AEROPLANE FFS LEVEL D",
            categorie_aeronef="A",
            type_aeronef="Embraer ERJ 190-100",
            constructeur_fstd="CAE",
            numero_serie="5B12-0042",
            lieu="Meseta Training Centre, Madrid, Spain",
            exploitant=None,
            document_reference="CS-FSTD(A) issue 2",
            motorisation="GE CF34-10E",
            capacites_additionnelles="UPRT, approach-to-stall",
            restrictions_limitations=None,
            remarques="RNP APCH: LNAV, LNAV/VNAV, LPV",
            capacite_fcs=[],
            date_delivrance_initiale=date(2019, 2, 1),
            date_delivrance=date(2025, 10, 20),
        ),
    ]
    document_model: Type[AgrementFSTDModel] = AgrementFSTDModel

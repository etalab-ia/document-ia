from typing import Type, Optional, List
from datetime import date

from pydantic import BaseModel, Field

from document_ia_schemas import BaseDocumentTypeSchema
from document_ia_schemas.base_document_type_schema import FuzzyDate
from document_ia_schemas.field_metrics import Metric


class AttestationFormationFCLModel(BaseModel):
    """Attestation de formation remise à un pilote, un instructeur ou un examinateur
    par l'organisme qui l'a formé (ATO, DTO) ou par l'autorité.
    Le règlement (UE) 1178/2011 prévoit ce document (training completion
    certificate) sans en fixer le modèle.
    """

    # --- Organisme ---
    organisme_formation: Optional[str] = Field(
        default=None,
        description=(
            "Organisme qui a dispensé la formation et délivre l'attestation : "
            "organisme de formation (ATO, DTO, aéroclub, centre d'un constructeur) "
            "ou, pour un stage qu'elle organise, l'autorité elle-même. Nom seul, "
            "sans adresse."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    numero_organisme: Optional[str] = Field(
        default=None,
        description=(
            "Numéro du certificat d'agrément (ATO) ou de la déclaration (DTO) de "
            "l'organisme, tel qu'imprimé (ex. 'FR.ATO.0123', 'FR.DTO.0456', "
            "'NL-ATO-20'). Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    reference_document: Optional[str] = Field(
        default=None,
        description=(
            "Numéro ou référence de l'attestation, si elle en porte un (ex. après "
            "'Référence', 'Attestation N°'). À ne pas confondre avec la référence "
            "du modèle de formulaire. Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )

    # --- Stagiaire ---
    nom: Optional[str] = Field(
        default=None,
        description="Nom de famille du stagiaire.",
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    prenom: Optional[str] = Field(
        default=None,
        description="Prénom(s) du stagiaire.",
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    date_naissance: FuzzyDate = Field(
        default=None,
        description="Date de naissance du stagiaire. Si absente, `null`.",
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    numero_licence: Optional[str] = Field(
        default=None,
        description=(
            "Numéro de licence du stagiaire, s'il est indiqué (ex. "
            "'FRA.FCL.CA12345678'). Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )

    # --- Formation ---
    intitule_formation: Optional[str] = Field(
        default=None,
        description=(
            "Intitulé de la formation, tel qu'il figure dans le titre, dans la "
            "phrase d'attestation ou en regard de la case cochée (ex. "
            "'Qualification de type AIRBUS A320', 'Type Rating Instructor (H)', "
            "'Séminaire de recyclage examinateur')."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    titres_vises: List[str] = Field(
        default_factory=list,
        description=(
            "Licence, qualification ou certificat auquel la formation prépare, "
            "sous forme de sigle, un élément par titre : licence (LAPL, PPL, SPL, "
            "BPL, CPL, MPL, ATPL), qualification de classe ('QC') ou de type "
            "('QT'), IR, certificat d'instructeur (FI, TRI, CRI, IRI, SFI, MCCI, "
            "STI) ou d'examinateur (FE, TRE, CRE, IRE, SFE, FIE). Pour une autre "
            "formation, reprendre son nom court (ex. 'vol de nuit', 'MCC', "
            "'UPRT')."
        ),
        json_schema_extra={"metrics": Metric.TOKEN_SET_EQUALITY},
    )
    type_acte: Optional[str] = Field(
        default=None,
        description=(
            "Objet de la formation, s'il est indiqué : 'délivrance', "
            "'prorogation', 'renouvellement' ou 'extension de privilèges'. Sinon "
            "`null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    categorie_aeronef: Optional[str] = Field(
        default=None,
        description=(
            "Catégorie d'aéronef de la formation : 'A' (avion), 'H' "
            "(hélicoptère), 'S' (planeur) ou 'B' (ballon). Se déduit du titre "
            "visé ('PPL(A)', 'FI(H)') ou du type d'aéronef. Si elle ne peut pas "
            "être établie, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    type_aeronef: Optional[str] = Field(
        default=None,
        description=(
            "Classe ou type d'aéronef sur lequel porte la formation, tel qu'écrit "
            "(ex. 'SEP', 'MEP', 'A320', 'EC175'). Si la formation ne porte pas sur "
            "une classe ou un type précis, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )

    # --- Déroulement ---
    date_debut_formation: FuzzyDate = Field(
        default=None,
        description=(
            "Date de début de la formation. Si l'attestation ne donne qu'une "
            "seule date de stage, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_fin_formation: FuzzyDate = Field(
        default=None,
        description=(
            "Date de fin de la formation, ou date du stage s'il s'est tenu sur "
            "une journée. Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    heures_theoriques: Optional[str] = Field(
        default=None,
        description=(
            "Durée de la formation théorique ou au sol, au format hh:mm (ex. "
            "'7 h' donne '07:00'). Si elle n'est pas chiffrée en heures, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    heures_vol_double_commande: Optional[str] = Field(
        default=None,
        description=(
            "Heures de vol en double commande effectuées pendant la formation, "
            "au format hh:mm (ex. '31:20'). Si absentes, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    heures_vol_solo: Optional[str] = Field(
        default=None,
        description=(
            "Heures de vol en solo effectuées pendant la formation, au format "
            "hh:mm. Si absentes, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    heures_vol_total: Optional[str] = Field(
        default=None,
        description=(
            "Total des heures de vol de la formation, au format hh:mm. Ne pas y "
            "reporter la durée globale d'un stage qui mêle cours au sol et vol. "
            "Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    heures_simulateur: Optional[str] = Field(
        default=None,
        description=(
            "Heures effectuées sur simulateur (FSTD : FNPT, FTD, FFS), au format "
            "hh:mm. Si absentes, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )

    # --- Renouvellement d'une qualification ---
    date_evaluation: FuzzyDate = Field(
        default=None,
        description=(
            "Sur une attestation en vue d'un renouvellement : date à laquelle "
            "l'organisme a évalué le niveau du candidat ('Date de l'évaluation'). "
            "Sinon `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    reentrainement_necessaire: Optional[bool] = Field(
        default=None,
        description=(
            "Sur une attestation en vue d'un renouvellement : `true` si "
            "l'organisme atteste qu'un réentraînement était nécessaire ('a "
            "training is necessary'), `false` s'il atteste qu'il ne l'était pas. "
            "Dans les autres cas, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )

    # --- Signature ---
    nom_signataire: Optional[str] = Field(
        default=None,
        description=(
            "Nom et prénom de la personne qui atteste la formation (responsable "
            "pédagogique, instructeur), tels qu'écrits. Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    qualite_signataire: Optional[str] = Field(
        default=None,
        description=(
            "Fonction du signataire, telle qu'écrite (ex. 'Responsable "
            "pédagogique', 'Head of Training', 'Instructeur'). Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    date_document: FuzzyDate = Field(
        default=None,
        description=(
            "Date de l'attestation : date de signature ('Fait à ..., le', 'Date') "
            "ou, sur un export de téléservice, date de la démarche. Si absente, "
            "`null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )


class AttestationFormationFCLExtractSchema(
    BaseDocumentTypeSchema[AttestationFormationFCLModel]
):
    type: str = "dsac_attestation_formation_fcl"
    name: str = "Attestation de formation de pilote, d'instructeur ou d'examinateur"
    description: list[str] = [
        "Attestation par laquelle un organisme de formation (ATO, DTO, aéroclub, "
        "centre d'un constructeur) ou l'autorité certifie qu'un pilote, un "
        "instructeur ou un examinateur a suivi une formation : formation pratique "
        "à une licence, qualification de classe, de type ou de vol aux "
        "instruments, formation d'instructeur ou d'examinateur, séminaire de "
        "recyclage, réentraînement avant un renouvellement",
        "Pas de modèle unique : formulaire d'une autorité à cases et sections "
        "lettrées, export d'un téléservice, attestation libre sur papier à "
        "en-tête, certificat en anglais. Titres courants : 'Attestation de "
        "formation', 'Attestation de fin de formation', 'Training certificate', "
        "'Certificate of completion', 'Course completion form'",
        "On y trouve l'organisme et son numéro d'agrément ou de déclaration (ex. "
        "'FR.ATO.0123', 'FR.DTO.0456'), l'identité du stagiaire, la formation "
        "suivie et ses dates, parfois le détail des heures, et le nom du "
        "responsable pédagogique (Head of Training) qui atteste",
        "Sur un formulaire à cases, seules les cases cochées comptent. Les durées "
        "minimales rappelées dans les libellés (ex. 'Min. 25h') ne sont pas des "
        "heures effectuées",
        "Un export de téléservice commence par un en-tête (date de la démarche, "
        "demandeur, bénéficiaire, référence, provenance) : le stagiaire et "
        "l'organisme sont décrits dans les sections qui suivent",
        "Une attestation en vue d'un renouvellement peut conclure qu'aucun "
        "réentraînement n'est nécessaire : elle ne porte alors ni dates ni heures "
        "de formation",
        "À distinguer du compte rendu d'épreuve pratique rempli par un "
        "examinateur, de l'attestation d'examen théorique et du certificat "
        "d'agrément de l'organisme (EASA Form 143)",
    ]
    examples: list[AttestationFormationFCLModel] = [
        AttestationFormationFCLModel(
            organisme_formation="Aéroclub des Trois Vallées",
            numero_organisme="FR.DTO.0456",
            reference_document="2026-01234",
            nom="DUPONT",
            prenom="Jean",
            date_naissance=date(2005, 3, 14),
            numero_licence=None,
            intitule_formation="Attestation de formation pratique",
            titres_vises=["PPL"],
            type_acte=None,
            categorie_aeronef="A",
            type_aeronef=None,
            date_debut_formation=date(2025, 4, 12),
            date_fin_formation=date(2026, 9, 20),
            heures_theoriques=None,
            heures_vol_double_commande="33:40",
            heures_vol_solo="12:10",
            heures_vol_total="45:50",
            heures_simulateur=None,
            date_evaluation=None,
            reentrainement_necessaire=None,
            nom_signataire="Claire MARTIN",
            qualite_signataire="Responsable pédagogique",
            date_document=date(2026, 9, 22),
        ),
        AttestationFormationFCLModel(
            organisme_formation="Noordzee Heli Training B.V.",
            numero_organisme="NL-ATO-21",
            reference_document=None,
            nom="JANSEN",
            prenom="Pieter",
            date_naissance=date(1988, 11, 2),
            numero_licence="NL.FCL.123456",
            intitule_formation="Type Rating (H) SP VFR on EC135",
            titres_vises=["QT"],
            type_acte=None,
            categorie_aeronef="H",
            type_aeronef="EC135",
            date_debut_formation=date(2026, 2, 3),
            date_fin_formation=date(2026, 2, 21),
            heures_theoriques=None,
            heures_vol_double_commande=None,
            heures_vol_solo=None,
            heures_vol_total=None,
            heures_simulateur=None,
            date_evaluation=None,
            reentrainement_necessaire=None,
            nom_signataire="Hendrik DE VRIES",
            qualite_signataire="Head of Training",
            date_document=date(2026, 2, 21),
        ),
        AttestationFormationFCLModel(
            organisme_formation="AIR FORMATION GARONNE",
            numero_organisme="FR.ATO.0123",
            reference_document=None,
            nom="BERNARD",
            prenom="Lucie",
            date_naissance=None,
            numero_licence="FRA.FCL.PA12345678",
            intitule_formation=(
                "Attestation de formation en vue d'un renouvellement - IR (avion) "
                "- Qualification de classe multimoteur (avion)"
            ),
            titres_vises=["QC", "IR"],
            type_acte="renouvellement",
            categorie_aeronef="A",
            type_aeronef="MEP",
            date_debut_formation=None,
            date_fin_formation=None,
            heures_theoriques=None,
            heures_vol_double_commande=None,
            heures_vol_solo=None,
            heures_vol_total=None,
            heures_simulateur=None,
            date_evaluation=date(2026, 5, 6),
            reentrainement_necessaire=False,
            nom_signataire="Marc LEROY",
            qualite_signataire="Responsable pédagogique",
            date_document=date(2026, 5, 6),
        ),
    ]
    document_model: Type[AttestationFormationFCLModel] = AttestationFormationFCLModel

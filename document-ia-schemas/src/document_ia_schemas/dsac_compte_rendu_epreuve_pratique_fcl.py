from typing import Type, Optional, List
from datetime import date

from pydantic import BaseModel, Field

from document_ia_schemas import BaseDocumentTypeSchema
from document_ia_schemas.base_document_type_schema import FuzzyDate
from document_ia_schemas.field_metrics import Metric


class TitreEvalueModel(BaseModel):
    """Licence, qualification ou certificat sur lequel porte l'épreuve, avec son
    résultat. Un même compte rendu peut en couvrir plusieurs (ex. qualification de
    type et IR).
    """

    titre: Optional[str] = Field(
        default=None,
        description=(
            "Sigle du titre évalué : licence (LAPL, PPL, SPL, BPL, CPL, MPL, "
            "ATPL), qualification de classe ('QC') ou de type ('QT'), IR, BIR, "
            "certificat d'instructeur (FI, TRI, CRI, IRI, SFI) ou d'examinateur "
            "(FE, TRE, CRE, IRE, SFE, FIE). 'Type rating' / 'TR' donne 'QT', "
            "'Class rating' / 'CR' donne 'QC'."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    acte: Optional[str] = Field(
        default=None,
        description=(
            "Objet de l'épreuve pour ce titre, d'après la case cochée ou la "
            "mention imprimée : 'délivrance' (skill test, initial), 'prorogation' "
            "(revalidation), 'renouvellement' (renewal) ou 'extension de "
            "privilèges'. Si ce n'est pas indiqué, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    resultat: Optional[str] = Field(
        default=None,
        description=(
            "Résultat pour ce titre, d'après la case cochée ou la mention "
            "imprimée : 'réussite' (Pass, Réussite, Admis), 'réussite partielle' "
            "(Partial pass) ou 'échec' (Fail, Echec, Ajourné). Si le formulaire "
            "porte deux "
            "tentatives, résultat de la dernière tentative remplie. Si aucun "
            "résultat n'est indiqué, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )


class CompteRenduEpreuvePratiqueFCLModel(BaseModel):
    """Compte rendu établi par un examinateur après un test d'aptitude (skill
    test), un contrôle de compétences (proficiency check) ou une évaluation de
    compétences (assessment of competence).
    Contenu fixé par FCL.1030(b)(3) du règlement (UE) 1178/2011. Les formulaires
    de la DGAC (FormExa, téléservice) s'appuient sur les formulaires types des
    AMC1 to Appendix 7, AMC1 to Appendix 9 et AMC5 FCL.935.
    """

    reference_document: Optional[str] = Field(
        default=None,
        description=(
            "Numéro ou référence du compte rendu, s'il en porte un (ex. ligne "
            "'Référence' d'un export de téléservice). À ne pas confondre avec la "
            "référence du modèle de formulaire. Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )

    # --- Candidat ---
    nom: Optional[str] = Field(
        default=None,
        description="Nom de famille du candidat (Applicant's last name).",
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    prenom: Optional[str] = Field(
        default=None,
        description="Prénom(s) du candidat (Applicant's first name).",
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    date_naissance: FuzzyDate = Field(
        default=None,
        description="Date de naissance du candidat / Date of birth. Si absente, `null`.",
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    type_licence_detenue: Optional[str] = Field(
        default=None,
        description=(
            "Licence déjà détenue par le candidat / Type of licence held, telle "
            "qu'écrite (ex. 'PPL(A)', 'CPL(H)'). Si la case est vide, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    numero_licence: Optional[str] = Field(
        default=None,
        description=(
            "Numéro de licence du candidat / Licence number (ex. "
            "'FRA.FCL.PA12345678'). Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    etat_delivrance_licence: Optional[str] = Field(
        default=None,
        description=(
            "État qui a délivré la licence du candidat / State of licence issue, "
            "tel qu'écrit. Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    organisme_formation: Optional[str] = Field(
        default=None,
        description=(
            "Organisme de formation du candidat (ATO, DTO), s'il est nommé ('ATO "
            "name', 'Training organisation'). Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )

    # --- Épreuve ---
    titres_evalues: List[TitreEvalueModel] = Field(
        default_factory=list,
        description=(
            "Titres sur lesquels porte l'épreuve, un élément par titre coché ou "
            "cité, chacun avec son objet et son résultat. Si le compte rendu ne "
            "donne qu'un résultat d'ensemble, le reporter sur chaque titre. Ne "
            "pas reprendre les options imprimées mais non cochées."
        ),
        json_schema_extra={"metrics": Metric.SKIP},
    )
    categorie_aeronef: Optional[str] = Field(
        default=None,
        description=(
            "Catégorie d'aéronef de l'épreuve : 'A' (avion), 'H' (hélicoptère), "
            "'S' (planeur) ou 'B' (ballon). Se déduit du titre du formulaire, du "
            "titre évalué ('PPL(A)', 'TR(H)') ou du type d'aéronef."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    type_aeronef: Optional[str] = Field(
        default=None,
        description=(
            "Classe ou type d'aéronef de l'épreuve, tel qu'écrit ('Class, type of "
            "aircraft', 'Type rating', 'Type d'avion' ; ex. 'SEP', 'DR400', "
            "'A320', 'EC175'). Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    immatriculation: Optional[str] = Field(
        default=None,
        description=(
            "Immatriculation de l'aéronef utilisé ou, pour une épreuve sur "
            "simulateur, code du simulateur ('SIM or aircraft registration' ; ex. "
            "'F-ABCD', 'FR-117'). Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    sur_simulateur: Optional[bool] = Field(
        default=None,
        description=(
            "`true` si l'épreuve s'est déroulée sur simulateur (FSTD, FFS), "
            "`false` si elle s'est déroulée sur aéronef. Si le document ne permet "
            "pas de le dire, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    tentative: Optional[int] = Field(
        default=None,
        description=(
            "Rang de la tentative décrite : 1 ou 2 ('First attempt', 'Second "
            "attempt'). Sur un formulaire à deux colonnes de tentatives, rang de "
            "la dernière colonne remplie. Si ce n'est pas indiqué, `null`."
        ),
        json_schema_extra={"metrics": Metric.COMPARE_NUMBER},
    )
    date_epreuve: FuzzyDate = Field(
        default=None,
        description=(
            "Date de l'épreuve ('Date of exam', 'Date of flight', 'Date du vol'). "
            "Si le formulaire porte deux tentatives, date de la dernière. À ne "
            "pas confondre avec les dates de la formation qui précède."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    lieu_epreuve: Optional[str] = Field(
        default=None,
        description=(
            "Lieu de l'épreuve, tel qu'écrit ('Aerodrome or site', 'Site of "
            "exam', 'Commune où s'est déroulé l'épreuve') : code OACI, ville ou "
            "centre de simulation. Si seul un itinéraire est donné, l'aérodrome "
            "de départ. Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    temps_vol: Optional[str] = Field(
        default=None,
        description=(
            "Durée totale du vol ou de la séance de simulateur ('Total flight "
            "time', 'Temps de vol total', 'Session duration'), au format hh:mm "
            "(ex. '1h17' donne '01:17'). Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    sections_echouees: List[str] = Field(
        default_factory=list,
        description=(
            "Sections ou exercices notés en échec, tels que désignés sur le "
            "formulaire (ex. 'Section 3'). Si tout est réussi, liste vide."
        ),
        json_schema_extra={"metrics": Metric.TOKEN_SET_EQUALITY},
    )
    remarques: Optional[str] = Field(
        default=None,
        description=(
            "Remarques de l'examinateur ('Remarks', 'Commentaire'), telles "
            "qu'écrites : motifs d'un échec, entraînement complémentaire demandé. "
            "Case vide ou 'No remarks' : `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )

    # --- Examinateur ---
    nom_examinateur: Optional[str] = Field(
        default=None,
        description=(
            "Nom et prénom de l'examinateur qui a conduit l'épreuve, tels "
            "qu'écrits ('Examiner's name'). Pour l'évaluation d'un examinateur, "
            "c'est l'inspecteur ou l'examinateur qui l'a supervisé."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    numero_examinateur: Optional[str] = Field(
        default=None,
        description=(
            "Numéro d'autorisation de l'examinateur ('Examiner's certificate "
            "number', 'Examiner authorisation', 'Numéro d'examinateur'). Si "
            "absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    numero_licence_examinateur: Optional[str] = Field(
        default=None,
        description=(
            "Numéro de licence de l'examinateur, s'il est indiqué ('Type and "
            "number of licence'). Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    date_fin_validite_examinateur: FuzzyDate = Field(
        default=None,
        description=(
            "Date de fin de validité de l'autorisation de l'examinateur, "
            "lorsqu'elle figure à côté de son numéro ('Valid until'). Ce n'est "
            "pas la validité de la qualification du candidat. Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_document: FuzzyDate = Field(
        default=None,
        description=(
            "Date à laquelle le compte rendu a été signé ou déposé ('Location and "
            "date', 'Date de la démarche'). Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )


class CompteRenduEpreuvePratiqueFCLExtractSchema(
    BaseDocumentTypeSchema[CompteRenduEpreuvePratiqueFCLModel]
):
    type: str = "dsac_compte_rendu_epreuve_pratique_fcl"
    name: str = "Compte rendu d'épreuve pratique de pilote (Part-FCL)"
    description: list[str] = [
        "Compte rendu rempli par un examinateur après l'épreuve pratique d'un "
        "pilote, d'un instructeur ou d'un examinateur : test d'aptitude (skill "
        "test), contrôle de compétences (proficiency check) ou évaluation de "
        "compétences (assessment of competence)",
        "Formulaire de la DGAC, sous deux formes. Formulaire 'FormExa' (référence "
        "du type '11FormExa' en marge, pied de page 'DGAC/EASA'), le plus "
        "souvent en anglais : 'Training and report form - Skill test and "
        "proficiency check', 'Assessment of Competence', 'Compte rendu "
        "d'évaluation de compétences examinateur'. Ou export du téléservice, "
        "intitulé 'Compte rendu d'épreuve', qui commence par les lignes 'Date de "
        "la démarche', 'Demandeur', 'Bénéficiaire', 'Référence', 'Provenance'",
        "Structure habituelle : candidat (nom, licence détenue, État de "
        "délivrance), détail du vol ou de la séance de simulateur (date, lieu, "
        "aéronef, durée), grille d'exercices par section avec les initiales de "
        "l'examinateur, résultat (Pass / Partial pass / Fail), remarques, numéro "
        "et signature de l'examinateur",
        "Sur le formulaire papier, souvent manuscrit, toutes les options sont "
        "imprimées et seules les cases cochées comptent ; une colonne 'second "
        "attempt' est prévue et reste vide dans la plupart des cas. Sur l'export "
        "du téléservice, seule l'option retenue est imprimée, sans case ni "
        "signature",
        "Certains formulaires commencent par une partie remplie par l'organisme "
        "de formation (formation théorique, simulateur, vols d'entraînement, "
        "signature du responsable pédagogique) : ses dates et ses durées ne sont "
        "pas celles de l'épreuve",
        "Les dernières pages reproduisent parfois des instructions ou un extrait "
        "du règlement, et le fichier peut être suivi d'une copie de la licence ou "
        "du certificat médical : ne rien en extraire",
        "À distinguer de l'attestation de formation délivrée par un organisme, de "
        "la licence (EASA Form 141) et du carnet de vol",
    ]
    examples: list[CompteRenduEpreuvePratiqueFCLModel] = [
        CompteRenduEpreuvePratiqueFCLModel(
            reference_document="2026-04512",
            nom="DUPONT",
            prenom="Jean",
            date_naissance=date(2005, 3, 14),
            type_licence_detenue=None,
            numero_licence=None,
            etat_delivrance_licence=None,
            organisme_formation="Aéroclub des Trois Vallées",
            titres_evalues=[
                TitreEvalueModel(titre="PPL", acte="délivrance", resultat="réussite"),
            ],
            categorie_aeronef="A",
            type_aeronef="DR400",
            immatriculation="F-ABCD",
            sur_simulateur=False,
            tentative=1,
            date_epreuve=date(2026, 9, 26),
            lieu_epreuve="LFLY",
            temps_vol="01:35",
            sections_echouees=[],
            remarques=None,
            nom_examinateur=None,
            numero_examinateur="12345",
            numero_licence_examinateur=None,
            date_fin_validite_examinateur=None,
            date_document=date(2026, 9, 27),
        ),
        CompteRenduEpreuvePratiqueFCLModel(
            reference_document=None,
            nom="MARTIN",
            prenom="Claire",
            date_naissance=date(1987, 6, 2),
            type_licence_detenue="ATPL(A)",
            numero_licence="FRA.FCL.TA12345678",
            etat_delivrance_licence="France",
            organisme_formation=None,
            titres_evalues=[
                TitreEvalueModel(titre="QT", acte="prorogation", resultat="réussite"),
                TitreEvalueModel(titre="IR", acte="prorogation", resultat="réussite"),
            ],
            categorie_aeronef="A",
            type_aeronef="A320",
            immatriculation="FR-301",
            sur_simulateur=True,
            tentative=1,
            date_epreuve=date(2026, 10, 19),
            lieu_epreuve="Toulouse Blagnac",
            temps_vol="04:00",
            sections_echouees=[],
            remarques=None,
            nom_examinateur="LEROY Marc",
            numero_examinateur="23456",
            numero_licence_examinateur="FRA.FCL.TA23456789",
            date_fin_validite_examinateur=None,
            date_document=None,
        ),
        CompteRenduEpreuvePratiqueFCLModel(
            reference_document=None,
            nom="BERNARD",
            prenom="Lucie",
            date_naissance=date(1996, 1, 23),
            type_licence_detenue="CPL(A)",
            numero_licence="FRA.FCL.CA34567890",
            etat_delivrance_licence="FRANCE",
            organisme_formation="AIR FORMATION GARONNE",
            titres_evalues=[
                TitreEvalueModel(
                    titre="QC", acte="délivrance", resultat="réussite partielle"
                ),
            ],
            categorie_aeronef="A",
            type_aeronef="MEP (land)",
            immatriculation="F-EFGH",
            sur_simulateur=False,
            tentative=1,
            date_epreuve=date(2026, 4, 8),
            lieu_epreuve="LFBO",
            temps_vol="01:20",
            sections_echouees=["Section 6"],
            remarques=(
                "Section 6 failed: asymmetric approach and go-around. Further "
                "training required before retest."
            ),
            nom_examinateur="PETIT Anne",
            numero_examinateur="34567",
            numero_licence_examinateur="FRA.FCL.TA45678901",
            date_fin_validite_examinateur=date(2027, 11, 30),
            date_document=date(2026, 4, 8),
        ),
    ]
    document_model: Type[CompteRenduEpreuvePratiqueFCLModel] = (
        CompteRenduEpreuvePratiqueFCLModel
    )

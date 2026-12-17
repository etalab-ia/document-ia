from typing import Type, Optional, List
from datetime import date

from pydantic import BaseModel, Field

from document_ia_schemas import BaseDocumentTypeSchema
from document_ia_schemas.base_document_type_schema import FuzzyDate
from document_ia_schemas.field_metrics import Metric


class EpreuveTheoriqueModel(BaseModel):
    """Une épreuve théorique : une matière passée à une date.
    Une matière repassée apparaît autant de fois qu'elle a été présentée.
    """

    code_matiere: Optional[str] = Field(
        default=None,
        description=(
            "Code de la matière s'il est imprimé devant l'intitulé (ex. '010', "
            "'033'). Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    matiere: Optional[str] = Field(
        default=None,
        description=(
            "Intitulé de la matière tel qu'imprimé, dans la langue du document, "
            "abréviations comprises (ex. 'Météorologie', 'Air Law', 'METEO-C')."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    date_epreuve: FuzzyDate = Field(
        default=None,
        description="Date à laquelle l'épreuve a été passée. Si absente, `null`.",
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    session: Optional[str] = Field(
        default=None,
        description=(
            "Session ou convocation à laquelle l'épreuve a été passée, si le "
            "document l'indique (numéro ou libellé, ex. '2', '1/2'). Si absente, "
            "`null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    nombre_questions: Optional[int] = Field(
        default=None,
        description="Nombre de questions de l'épreuve, s'il est imprimé. Sinon `null`.",
        json_schema_extra={"metrics": Metric.COMPARE_NUMBER},
    )
    reponses_correctes: Optional[int] = Field(
        default=None,
        description="Nombre de réponses correctes, s'il est imprimé. Sinon `null`.",
        json_schema_extra={"metrics": Metric.COMPARE_NUMBER},
    )
    pourcentage: Optional[float] = Field(
        default=None,
        description=(
            "Note en pourcentage, sans le signe % (ex. 75, 83.33). Si la note n'est "
            "pas donnée en pourcentage, `null`."
        ),
        json_schema_extra={"metrics": Metric.COMPARE_NUMBER},
    )
    resultat: Optional[str] = Field(
        default=None,
        description=(
            "Mention de résultat telle qu'imprimée (ex. 'Admis', 'Ajourné', 'Pass', "
            "'Fail', 'APR', 'SUS'). Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    reussie: Optional[bool] = Field(
        default=None,
        description=(
            "`true` si l'épreuve est réussie, `false` si elle est échouée, d'après "
            "la mention de résultat. Si le document ne donne pas de résultat pour "
            "cette épreuve, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )


class CertificatTheoriqueFCLModel(BaseModel):
    """Attestation de réussite ou relevé de résultats de l'examen théorique d'une
    licence ou qualification de pilote (Part-FCL, Part-SFCL, Part-BFCL).
    Le règlement (UE) 1178/2011 n'impose pas de modèle pour ce document.
    """

    # --- Émetteur ---
    organisme_emetteur: Optional[str] = Field(
        default=None,
        description=(
            "Organisme qui délivre le document, d'après l'en-tête ou le logo : "
            "autorité de l'aviation civile ou organisme agissant pour elle "
            "(fédération, centre d'examen). Nom seul, sans adresse."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    pays_autorite: Optional[str] = Field(
        default=None,
        description=(
            "État dont l'autorité est responsable de l'examen, en code ISO 3166-1 "
            "alpha-2 (ex. 'FR', 'ES', 'DE'). Se déduit de l'autorité ou du ministère "
            "cité sur le document."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    organisme_formation: Optional[str] = Field(
        default=None,
        description=(
            "Organisme de formation (ATO, DTO, école, aéroclub) qui a présenté le "
            "candidat, s'il est nommé sur le document. Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    reference_document: Optional[str] = Field(
        default=None,
        description=(
            "Numéro ou référence du document, tel qu'imprimé (ex. après 'N°', "
            "'Réf.', 'Certificate No'). Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )

    # --- Candidat ---
    nom: Optional[str] = Field(
        default=None,
        description="Nom de famille du candidat.",
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    prenom: Optional[str] = Field(
        default=None,
        description="Prénom(s) du candidat.",
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    date_naissance: FuzzyDate = Field(
        default=None,
        description="Date de naissance du candidat. Si absente, `null`.",
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )

    # --- Examen ---
    intitule_examen: Optional[str] = Field(
        default=None,
        description=(
            "Intitulé de l'examen tel qu'imprimé, dans la première langue du "
            "document (ex. 'Pilote privé avion LAPL(A) et PPL(A)', 'ATPL(A) "
            "theoretical knowledge examination'). Sur un document bilingue, ne pas "
            "reprendre la traduction."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    licences_visees: List[str] = Field(
        default_factory=list,
        description=(
            "Sigle de la ou des licences ou qualifications visées, sans la "
            "catégorie d'aéronef. Valeurs possibles : LAPL, PPL, GPL, SPL, BPL, "
            "CPL, MPL, ATPL, IR, CB-IR, BIR. Ex. 'LAPL(A) et PPL(A)' donne "
            "['LAPL', 'PPL']."
        ),
        json_schema_extra={"metrics": Metric.TOKEN_SET_EQUALITY},
    )
    categorie_aeronef: Optional[str] = Field(
        default=None,
        description=(
            "Catégorie d'aéronef de l'examen : 'A' (avion), 'H' (hélicoptère), "
            "'As' (dirigeable), 'S' (planeur) ou 'B' (ballon). Ex. 'PPL(A)' donne "
            "'A'. Si elle n'est pas indiquée, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    reglementation: Optional[str] = Field(
        default=None,
        description=(
            "Référentiel de l'examen : 'Part-FCL', 'Part-SFCL' (planeur) ou "
            "'Part-BFCL' (ballon). Reprendre la mention imprimée ; à défaut, le "
            "déduire de la licence visée."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    evaluation_100ksa: Optional[bool] = Field(
        default=None,
        description=(
            "`true` si le document mentionne l'évaluation du domaine 100 KSA "
            "('Area 100 KSA'), propre aux licences professionnelles. Sinon `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )

    # --- Dates et résultat ---
    date_reussite: FuzzyDate = Field(
        default=None,
        description=(
            "Date de réussite de l'examen, lorsqu'elle est imprimée comme telle "
            "(ex. 'Date de réussite', 'Session du', 'Date of successful "
            "completion'). Ne pas la déduire d'un tableau d'épreuves : si elle "
            "n'est pas imprimée, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_document: FuzzyDate = Field(
        default=None,
        description=(
            "Date d'établissement du document (ex. 'Fait à ..., le', 'Date', "
            "'Fecha'). Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_fin_validite: FuzzyDate = Field(
        default=None,
        description=(
            "Date de fin de validité de l'examen, lorsqu'elle est imprimée (ex. "
            "'Valide jusqu'au', 'Accepted until'). Ne pas la calculer : si le "
            "document ne donne qu'une durée ou une règle de validité, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    resultat_global: Optional[str] = Field(
        default=None,
        description=(
            "Résultat d'ensemble de l'examen, tel qu'imprimé (ex. 'Admis', "
            "'Pass'). Si le document n'en porte pas, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )

    # --- Détail par matière (relevés) ---
    epreuves: List[EpreuveTheoriqueModel] = Field(
        default_factory=list,
        description=(
            "Détail des épreuves par matière, quand le document comporte un "
            "tableau de résultats : un élément par épreuve passée, y compris les "
            "épreuves échouées puis repassées. Ignorer les lignes de total. Si le "
            "document atteste la réussite sans tableau de résultats, liste vide : "
            "ne pas reconstituer les matières à partir de l'intitulé de l'examen."
        ),
        json_schema_extra={"metrics": Metric.SKIP},
    )


class CertificatTheoriqueFCLExtractSchema(
    BaseDocumentTypeSchema[CertificatTheoriqueFCLModel]
):
    type: str = "dsac_certificat_theorique_fcl"
    name: str = "Attestation de réussite à l'examen théorique de pilote (Part-FCL)"
    description: list[str] = [
        "Attestation de réussite ou relevé de résultats de l'examen théorique d'une "
        "licence ou qualification de pilote (LAPL, PPL, SPL, BPL, CPL, MPL, ATPL, "
        "IR, BIR), délivré par une autorité de l'aviation civile ou par un "
        "organisme agissant pour elle (fédération, centre d'examen)",
        "Pas de modèle européen : le titre, la langue et la présentation dépendent "
        "du pays et de l'émetteur (ex. 'Certificat d'aptitude', 'Theoretical "
        "knowledge examination', 'Convocatorias de examen realizadas')",
        "Deux formes : un certificat qui atteste la réussite sans détail par "
        "matière, ou un relevé avec un tableau de matières (notes en pourcentage, "
        "dates, mentions Admis / Ajourné ou Pass / Fail), parfois avec plusieurs "
        "passages d'une même matière",
        "Matières habituelles : droit aérien, performance humaine, météorologie, "
        "communications, principes du vol, procédures opérationnelles, "
        "performances et préparation du vol, connaissance générale de l'aéronef, "
        "navigation",
        "Le document peut porter un tampon ou des annotations manuscrites de "
        "l'école, qui ne sont pas à extraire",
        "À distinguer de la licence (EASA Form 141), de l'attestation de fin de "
        "formation d'un organisme et du compte rendu d'épreuve pratique en vol",
    ]
    examples: list[CertificatTheoriqueFCLModel] = [
        CertificatTheoriqueFCLModel(
            organisme_emetteur="DGAC - DSAC - Pôle Examens",
            pays_autorite="FR",
            organisme_formation=None,
            reference_document="12345678",
            nom="DUPONT",
            prenom="Jean",
            date_naissance=date(1999, 3, 14),
            intitule_examen="Pilote de ligne avion PART-FCL (ATPLA)",
            licences_visees=["ATPL"],
            categorie_aeronef="A",
            reglementation="Part-FCL",
            evaluation_100ksa=True,
            date_reussite=date(2025, 11, 20),
            date_document=date(2025, 12, 8),
            date_fin_validite=None,
            resultat_global=None,
            epreuves=[],
        ),
        CertificatTheoriqueFCLModel(
            organisme_emetteur="Agencia Estatal de Seguridad Aérea",
            pays_autorite="ES",
            organisme_formation="AEROCLUB DE LA SIERRA",
            reference_document=None,
            nom="GARCÍA LÓPEZ",
            prenom="Lucía",
            date_naissance=None,
            intitule_examen="SPL PLANEADOR Y MOTOVELERO",
            licences_visees=["SPL"],
            categorie_aeronef="S",
            reglementation="Part-SFCL",
            evaluation_100ksa=None,
            date_reussite=None,
            date_document=date(2026, 2, 10),
            date_fin_validite=None,
            resultat_global=None,
            epreuves=[
                EpreuveTheoriqueModel(
                    code_matiere="010",
                    matiere="LEGIS-C",
                    date_epreuve=date(2025, 10, 14),
                    session="1/1",
                    pourcentage=85.0,
                    resultat="APR",
                    reussie=True,
                ),
                EpreuveTheoriqueModel(
                    code_matiere="030",
                    matiere="METEO-C",
                    date_epreuve=date(2025, 10, 15),
                    session="1/1",
                    pourcentage=75.0,
                    resultat="APR",
                    reussie=True,
                ),
                EpreuveTheoriqueModel(
                    code_matiere="090",
                    matiere="NAV-SPL",
                    date_epreuve=date(2025, 10, 15),
                    session="1/1",
                    pourcentage=70.0,
                    resultat="SUS",
                    reussie=False,
                ),
                EpreuveTheoriqueModel(
                    code_matiere="090",
                    matiere="NAV-SPL",
                    date_epreuve=date(2025, 12, 2),
                    session="1/2",
                    pourcentage=80.0,
                    resultat="APR",
                    reussie=True,
                ),
            ],
        ),
        CertificatTheoriqueFCLModel(
            organisme_emetteur="Fédération Française Aéronautique",
            pays_autorite="FR",
            organisme_formation=None,
            reference_document="1234567 / 5678",
            nom="MARTIN",
            prenom="Claire",
            date_naissance=date(2004, 6, 2),
            intitule_examen="Pilote Privé Avion LAPL(A) et PPL(A)",
            licences_visees=["LAPL", "PPL"],
            categorie_aeronef="A",
            reglementation="Part-FCL",
            evaluation_100ksa=None,
            date_reussite=date(2026, 3, 4),
            date_document=date(2026, 3, 4),
            date_fin_validite=date(2028, 3, 3),
            resultat_global=None,
            epreuves=[],
        ),
    ]
    document_model: Type[CertificatTheoriqueFCLModel] = CertificatTheoriqueFCLModel

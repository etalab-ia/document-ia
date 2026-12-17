from typing import Type, Optional, List
from datetime import date

from pydantic import BaseModel, Field

from document_ia_schemas import BaseDocumentTypeSchema
from document_ia_schemas.base_document_type_schema import FuzzyDate
from document_ia_schemas.field_metrics import Metric


class AgrementLPOModel(BaseModel):
    """Certificat d'agrément d'un organisme d'évaluation des compétences
    linguistiques des pilotes (FCL.055 du règlement (UE) 1178/2011).
    Le règlement n'impose pas de modèle pour ce certificat.
    """

    # --- Autorité et numéro ---
    autorite_emission: Optional[str] = Field(
        default=None,
        description=(
            "Autorité de l'aviation civile qui délivre le certificat, nommée en "
            "en-tête ou en signature (ex. 'Transport Malta - Civil Aviation "
            "Directorate', 'Direction générale de l'aviation civile'). Nom seul, "
            "sans adresse."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    pays_autorite: Optional[str] = Field(
        default=None,
        description=(
            "État de l'autorité, en code ISO 3166-1 alpha-2 (ex. 'FR', 'MT', "
            "'EE'). Se déduit de l'autorité ou du préfixe du numéro de certificat."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    numero_certificat: Optional[str] = Field(
        default=None,
        description=(
            "Numéro ou référence du certificat, tel qu'imprimé avec ses "
            "séparateurs (ex. 'MLT.LTB.005', 'EE/LTAB/003'). Figure sous le titre "
            "ou après 'Certificate no'."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )

    # --- Organisme ---
    nom_organisme: Optional[str] = Field(
        default=None,
        description=(
            "Nom de l'organisme agréé, imprimé après 'hereby certifies', 'This "
            "certificate is issued to' ou une formule équivalente."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    adresse_organisme: Optional[str] = Field(
        default=None,
        description=(
            "Adresse de l'organisme, sur une seule ligne. Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )

    # --- Périmètre de l'agrément ---
    langues: List[str] = Field(
        default_factory=list,
        description=(
            "Langue(s) que l'organisme est autorisé à évaluer, en français et en "
            "minuscules (ex. 'English language assessment' donne ['anglais'])."
        ),
        json_schema_extra={"metrics": Metric.TOKEN_SET_EQUALITY},
    )
    niveau_maximal: Optional[int] = Field(
        default=None,
        description=(
            "Niveau de compétence linguistique le plus élevé que l'organisme peut "
            "attester : 4, 5 ou 6 (ex. 'up to and including Level 6' donne 6). Si "
            "le certificat ne cite pas de niveau, `null`."
        ),
        json_schema_extra={"metrics": Metric.COMPARE_NUMBER},
    )
    privileges: List[str] = Field(
        default_factory=list,
        description=(
            "Périmètre de l'agrément : un élément par ligne de la liste des "
            "évaluations autorisées, tel qu'imprimé (ex. 'For Flight Crew up to "
            "and including Level 6', 'IR English according to FCL.055 (d)'). Y "
            "ajouter les autorisations particulières écrites à part, comme les "
            "évaluations à distance. Si le certificat ne détaille pas de "
            "périmètre, liste vide."
        ),
        json_schema_extra={"metrics": Metric.SKIP},
    )

    # --- Dates ---
    date_delivrance: FuzzyDate = Field(
        default=None,
        description=(
            "Date de délivrance du certificat ('Date of issue', 'Date'). Si "
            "absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_fin_validite: FuzzyDate = Field(
        default=None,
        description=(
            "Date de fin de validité, lorsqu'elle est imprimée. Si le certificat "
            "est délivré pour une durée illimitée ou ne porte pas de date "
            "d'expiration, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )


class AgrementLPOExtractSchema(BaseDocumentTypeSchema[AgrementLPOModel]):
    type: str = "dsac_agrement_lpo"
    name: str = "Certificat d'organisme d'évaluation des compétences linguistiques"
    description: list[str] = [
        "Certificat par lequel une autorité de l'aviation civile agrée un "
        "organisme pour évaluer les compétences linguistiques des pilotes (niveaux "
        "OACI 4 à 6, FCL.055)",
        "Pas de modèle européen : le titre et le nom donné à l'organisme changent "
        "selon le pays (ex. 'CERTIFICATE FOR LANGUAGE TESTING BODY (LTB)', "
        "'ENGLISH LANGUAGE PROFICIENCY TESTING AND ASSESSMENT BODY CERTIFICATE', "
        "'Language Testing Organisation', 'LPO')",
        "Une page, en anglais ou bilingue, avec le nom de l'autorité, un numéro de "
        "certificat, le nom et l'adresse de l'organisme, le périmètre de "
        "l'agrément, la date et la signature",
        "Mentions fréquentes : 'Regulation (EU) No 1178/2011', 'FCL.055', 'ICAO "
        "Doc 9835', 'language assessment', 'Level 4', 'Level 6'",
        "À distinguer de l'attestation de niveau de langue remise à un pilote "
        "après son évaluation et du certificat d'un organisme de formation (ATO, "
        "EASA Form 143)",
    ]
    examples: list[AgrementLPOModel] = [
        AgrementLPOModel(
            autorite_emission="Transport Malta - Civil Aviation Directorate",
            pays_autorite="MT",
            numero_certificat="MLT.LTB.012",
            nom_organisme="Gozo Aviation English Ltd",
            adresse_organisme="14 Triq il-Port, Mgarr, Malta",
            langues=["anglais"],
            niveau_maximal=6,
            privileges=[
                "For Flight Crew up to and including Level 6",
                "IR English according to FCL.055 (d)",
                "The organisation is approved for virtual assessments",
            ],
            date_delivrance=date(2024, 5, 13),
            date_fin_validite=None,
        ),
        AgrementLPOModel(
            autorite_emission="Transpordiamet",
            pays_autorite="EE",
            numero_certificat="EE/LTAB/007",
            nom_organisme="Balti Lennukeel OÜ",
            adresse_organisme="Lennujaama tee 2, 11101 Tallinn",
            langues=["anglais"],
            niveau_maximal=None,
            privileges=[],
            date_delivrance=date(2023, 9, 4),
            date_fin_validite=None,
        ),
    ]
    document_model: Type[AgrementLPOModel] = AgrementLPOModel

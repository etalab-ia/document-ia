from typing import Type, Optional, List
from datetime import date

from pydantic import BaseModel, Field

from document_ia_schemas import BaseDocumentTypeSchema
from document_ia_schemas.base_document_type_schema import FuzzyDate
from document_ia_schemas.field_metrics import Metric


class CoursFormationModel(BaseModel):
    """Ligne du tableau 'Training course approval' (1 ligne = 1 cours approuvé)."""

    intitule: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Training course' = intitulé du cours tel qu'imprimé, dans la "
            "première langue du tableau (ex. 'PPL(A)', 'Type Rating - EC175'). Ne "
            "pas reprendre un titre de regroupement placé devant plusieurs cours "
            "(ex. 'Modular:')."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    reference_reglementaire: Optional[str] = Field(
        default=None,
        description=(
            "Référence Part-FCL imprimée avec l'intitulé, si elle existe (ex. "
            "'FCL.725'). Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    fstd: List[str] = Field(
        default_factory=list,
        description=(
            "Colonne 'FSTD(s) used, including letter code' = codes des simulateurs "
            "utilisés pour ce cours, un élément par code, tels qu'imprimés (ex. "
            "'FR-117', 'EU-A0218'). Ne pas reprendre le type d'aéronef qui précède "
            "parfois les codes. Case vide, 'None' ou 'Nil' : liste vide."
        ),
        json_schema_extra={"metrics": Metric.TOKEN_SET_EQUALITY},
    )


class AgrementATOModel(BaseModel):
    """Certificat d'organisme de formation agréé (ATO), EASA Form 143, avec son
    annexe 'Training course approval'. Modèle fixé par l'Appendix III to Annex VI
    (Part-ARA) du règlement (UE) 1178/2011.
    """

    # --- Autorité et numéro ---
    autorite_emission: Optional[str] = Field(
        default=None,
        description=(
            "Autorité compétente qui délivre le certificat, nommée en en-tête et "
            "en signature (ex. 'Direction générale de l'aviation civile', 'Civil "
            "Aviation Authority The Netherlands'). Nom seul, sans adresse."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    pays_autorite: Optional[str] = Field(
        default=None,
        description=(
            "État de l'autorité, en code ISO 3166-1 alpha-2 (ex. 'FR', 'NL'). Se "
            "déduit de l'autorité ou du préfixe du numéro de certificat."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    numero_certificat: Optional[str] = Field(
        default=None,
        description=(
            "Numéro ou référence du certificat, imprimé sous le titre et repris "
            "dans l'annexe après 'Attachment to ATO Certificate Number'. Reporter "
            "tel quel, avec ses séparateurs (ex. 'FR.ATO.0123', 'NL-ATO-20/35')."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    version_formulaire: Optional[str] = Field(
        default=None,
        description=(
            "Version du formulaire en pied de page, sous la forme 'Issue N' (ex. "
            "'EASA Form 143 Issue 2' donne 'Issue 2'). Si le numéro d'issue n'est "
            "pas imprimé, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    revision: Optional[str] = Field(
        default=None,
        description=(
            "Numéro de révision ou d'édition du certificat lui-même, s'il est "
            "imprimé (ex. après 'Revision', 'Issue No'). À ne pas confondre avec "
            "l'issue du formulaire EASA. Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )

    # --- Organisme ---
    nom_organisme: Optional[str] = Field(
        default=None,
        description=(
            "Nom de l'organisme de formation, imprimé après 'hereby certifies' / "
            "'certifie que'. Si un nom commercial et une raison sociale figurent "
            "tous les deux, reporter celui qui est imprimé en premier."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    adresse_organisme: Optional[str] = Field(
        default=None,
        description=(
            "Adresse de l'organisme, imprimée sous son nom, sur une seule ligne. "
            "Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    sites_formation: List[str] = Field(
        default_factory=list,
        description=(
            "Sites de formation, lorsque le certificat les liste (ex. 'Training "
            "site(s)'). Un élément par site. Sinon liste vide."
        ),
        json_schema_extra={"metrics": Metric.TOKEN_SET_EQUALITY},
    )

    # --- Privilèges ---
    reglementations: List[str] = Field(
        default_factory=list,
        description=(
            "Référentiel des cours que l'organisme peut dispenser, d'après la "
            "phrase 'with the privilege to provide ... training courses'. "
            "Valeurs : 'Part-FCL', 'Part-SFCL', 'Part-BFCL'."
        ),
        json_schema_extra={"metrics": Metric.TOKEN_SET_EQUALITY},
    )
    categories_aeronef: List[str] = Field(
        default_factory=list,
        description=(
            "Catégories d'aéronef couvertes par les cours approuvés : 'A' (avion), "
            "'H' (hélicoptère), 'S' (planeur), 'B' (ballon). Se déduit des "
            "intitulés de cours ('PPL(A)', '(Helicopter)') ou des types d'aéronef "
            "cités."
        ),
        json_schema_extra={"metrics": Metric.TOKEN_SET_EQUALITY},
    )
    cours: List[CoursFormationModel] = Field(
        default_factory=list,
        description=(
            "Tableau de l'annexe 'TRAINING COURSE APPROVAL' : un élément par "
            "ligne, dans l'ordre du tableau. Si l'annexe n'est pas jointe, liste "
            "vide."
        ),
        json_schema_extra={"metrics": Metric.SKIP},
    )

    # --- Dates ---
    date_delivrance: FuzzyDate = Field(
        default=None,
        description=(
            "'Date of issue' / 'Date de délivrance' de la première page. Peut "
            "être manuscrite, tamponnée ou écrite en toutes lettres. Le "
            "certificat n'a pas de date d'expiration."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_delivrance_approbation_cours: FuzzyDate = Field(
        default=None,
        description=(
            "'Date of issue' imprimée à la fin de l'annexe 'Training course "
            "approval'. Souvent la même que celle de la première page. Si "
            "absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )


class AgrementATOExtractSchema(BaseDocumentTypeSchema[AgrementATOModel]):
    type: str = "dsac_agrement_ato"
    name: str = "Certificat d'organisme de formation agréé (ATO, EASA Form 143)"
    description: list[str] = [
        "Certificat d'agrément d'un organisme de formation de pilotes (ATO) au "
        "format européen EASA Form 143, délivré par l'autorité de l'aviation "
        "civile d'un État membre",
        "Titre 'APPROVED TRAINING ORGANISATION CERTIFICATE', parfois doublé dans "
        "la langue nationale ('CERTIFICAT D'ORGANISME DE FORMATION AGRÉÉ'), "
        "mentions 'European Union', 'Pursuant to Commission Regulation (EU) No "
        "1178/2011', 'as a Part-ORA certified training organisation', "
        "'CONDITIONS:'",
        "Annexe 'TRAINING COURSE APPROVAL' / 'Attachment to ATO Certificate "
        "Number' : tableau à deux colonnes, 'Training course' et 'FSTD(s) used, "
        "including letter code'",
        "Pied de page 'EASA Form 143 Issue 1', 'Issue 2' ou 'Issue 3' ; numéro de "
        "certificat composé du code du pays et de 'ATO' (ex. 'FR.ATO.0123', "
        "'NL-ATO-20/35')",
        "Scan parfois pivoté (format paysage) ou PDF signé électroniquement ; "
        "date de délivrance manuscrite, tamponnée ou en toutes lettres",
        "À distinguer du certificat de qualification d'un simulateur (EASA Form "
        "145), de la déclaration d'un DTO et de l'attestation de formation remise "
        "par l'ATO à un stagiaire",
    ]
    examples: list[AgrementATOModel] = [
        AgrementATOModel(
            autorite_emission="Direction générale de l'aviation civile",
            pays_autorite="FR",
            numero_certificat="FR.ATO.0123",
            version_formulaire=None,
            revision=None,
            nom_organisme="AIR FORMATION GARONNE (AFG)",
            adresse_organisme="12 avenue de l'Aéroport, 31700 Blagnac",
            sites_formation=["Toulouse Blagnac (France)"],
            reglementations=["Part-FCL"],
            categories_aeronef=["A"],
            cours=[
                CoursFormationModel(
                    intitule="Qualification de type A320",
                    reference_reglementaire="FCL.725",
                    fstd=["FR-301", "FR-302"],
                ),
                CoursFormationModel(
                    intitule="Instructeur de qualification de type (TRI) A320",
                    reference_reglementaire="FCL.930.TRI",
                    fstd=["FR-301"],
                ),
                CoursFormationModel(
                    intitule="Examinateur de qualification de type (TRE)",
                    reference_reglementaire="FCL.1015",
                    fstd=[],
                ),
            ],
            date_delivrance=date(2025, 3, 18),
            date_delivrance_approbation_cours=date(2025, 3, 18),
        ),
        AgrementATOModel(
            autorite_emission="Civil Aviation Authority The Netherlands",
            pays_autorite="NL",
            numero_certificat="NL-ATO-21/07",
            version_formulaire="Issue 2",
            revision=None,
            nom_organisme="Noordzee Heli Training B.V.",
            adresse_organisme="Luchthavenweg 1, 5657 EA Eindhoven",
            sites_formation=[],
            reglementations=["Part-FCL"],
            categories_aeronef=["H"],
            cours=[
                CoursFormationModel(
                    intitule="Commercial Pilot Licence (Helicopter) - Flying Training",
                    reference_reglementaire=None,
                    fstd=["NL-210", "DE-1H-012"],
                ),
                CoursFormationModel(
                    intitule="Type Rating - EC135",
                    reference_reglementaire=None,
                    fstd=[],
                ),
            ],
            date_delivrance=date(2024, 11, 5),
            date_delivrance_approbation_cours=date(2025, 2, 11),
        ),
        AgrementATOModel(
            autorite_emission="Department of Civil Aviation of Cyprus",
            pays_autorite="CY",
            numero_certificat="CY.ATO.012",
            version_formulaire="Issue 1",
            revision="4",
            nom_organisme="Kition Flight Academy",
            adresse_organisme="5 Airport Road, 6301 Larnaca",
            sites_formation=[],
            reglementations=["Part-FCL"],
            categories_aeronef=["A"],
            cours=[
                CoursFormationModel(
                    intitule="PPL(A)", reference_reglementaire=None, fstd=[]
                ),
                CoursFormationModel(
                    intitule="IR(A) Modular",
                    reference_reglementaire=None,
                    fstd=["CY-FNPT-003"],
                ),
                CoursFormationModel(
                    intitule="B737 300-900 multi-pilot type rating course",
                    reference_reglementaire=None,
                    fstd=["EU-A0150", "GB-112"],
                ),
            ],
            date_delivrance=date(2025, 6, 10),
            date_delivrance_approbation_cours=date(2025, 6, 10),
        ),
    ]
    document_model: Type[AgrementATOModel] = AgrementATOModel

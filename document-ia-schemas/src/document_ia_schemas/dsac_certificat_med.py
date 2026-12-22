from typing import Type, Optional, List
from datetime import date

from pydantic import BaseModel, Field

from document_ia_schemas import BaseDocumentTypeSchema
from document_ia_schemas.base_document_type_schema import FuzzyDate
from document_ia_schemas.field_metrics import Metric


class CertificatMedicalModel(BaseModel):
    """Certificat médical de pilote (Part-MED) : classe 1, classe 2 ou LAPL.
    Contenu fixé par ARA.MED.130 du règlement (UE) 1178/2011, modèle de livret
    donné par l'AMC1 ARA.MED.130.
    """

    # --- Rubriques I, II, III : État, classe, numéro ---
    etat_licence: Optional[str] = Field(
        default=None,
        description=(
            "Rubrique I = État où la licence de pilote a été délivrée ou demandée / "
            "State where the licence has been issued or applied for. Reporter le ou "
            "les États tels qu'écrits (ex. 'France', 'ESPAGNE / FRANCE'), sans le "
            "numéro de référence parfois ajouté dans la case."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    autorite_emission: Optional[str] = Field(
        default=None,
        description=(
            "Autorité compétente dont le nom ou le logo figure sur la couverture "
            "ou en en-tête (ex. 'Direction générale de l'aviation civile', "
            "'Luftfahrt-Bundesamt'). Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    numero_certificat: Optional[str] = Field(
        default=None,
        description=(
            "Rubrique III = Numéro du certificat / Certificate number. Commence "
            "par le code du pays. Si la case est vide, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    classe: Optional[str] = Field(
        default=None,
        description=(
            "Rubrique II = Classe du certificat, d'après le titre ou la "
            "couverture. Valeurs : 'Classe 1', 'Classe 2' ou 'LAPL'. Si le titre "
            "cite plusieurs classes (ex. 'Classe 2 / LAPL'), retenir la plus "
            "élevée."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )

    # --- Rubrique IX : dates d'expiration ---
    date_expiration_classe_1: FuzzyDate = Field(
        default=None,
        description=(
            "Rubrique IX = Date d'expiration pour la classe 1 / Expiry date, "
            "Class 1. Si la ligne est vide, barrée ou marquée 'N/A', `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_expiration_classe_1_monopilote: FuzzyDate = Field(
        default=None,
        description=(
            "Rubrique IX = Date d'expiration pour la classe 1 en exploitation "
            "commerciale monopilote avec passagers / Class 1 single-pilot "
            "commercial operations carrying passengers. Si la ligne est vide, "
            "barrée ou marquée 'N/A', `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_expiration_classe_2: FuzzyDate = Field(
        default=None,
        description=(
            "Rubrique IX = Date d'expiration pour la classe 2 / Expiry date, "
            "Class 2. Si la ligne est vide, barrée ou marquée 'N/A', `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_expiration_lapl: FuzzyDate = Field(
        default=None,
        description=(
            "Rubrique IX = Date d'expiration pour la LAPL / Expiry date, LAPL. Si "
            "la ligne est vide, barrée ou marquée 'N/A', `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )

    # --- Rubriques IV, IVa ou XIV, VI : titulaire ---
    nom: Optional[str] = Field(
        default=None,
        description=(
            "Rubrique IV = Nom de famille du titulaire / Last name of holder. "
            "Souvent manuscrit."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    prenom: Optional[str] = Field(
        default=None,
        description="Rubrique IV = Prénom(s) du titulaire / First name of holder.",
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    date_naissance: FuzzyDate = Field(
        default=None,
        description=(
            "Date de naissance du titulaire / Date of birth, en rubrique IVa ou "
            "XIV selon la version du formulaire."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    lieu_naissance: Optional[str] = Field(
        default=None,
        description=(
            "Lieu de naissance du titulaire / Place of birth, s'il figure sur le "
            "certificat. Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    nationalite: Optional[str] = Field(
        default=None,
        description=(
            "Rubrique VI = Nationalité du titulaire / Nationality, telle qu'écrite "
            "(ex. 'Française', 'DEUTSCH')."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )

    # --- Rubrique XIII : limitations ---
    limitations: List[str] = Field(
        default_factory=list,
        description=(
            "Rubrique XIII = Limitations : codes inscrits, un élément par code "
            "(codes à trois lettres : TML, VDL, VML, VNL, CCL, VCL, RXO, SIC, HAL, "
            "APL, AHL, OML, OCL, OSL, OPL, ORL, OAL, SSL). Case vide, barrée ou "
            "'néant' : liste vide."
        ),
        json_schema_extra={"metrics": Metric.TOKEN_SET_EQUALITY},
    )
    limitations_texte: Optional[str] = Field(
        default=None,
        description=(
            "Rubrique XIII = Texte qui accompagne les codes de limitation, tel "
            "qu'écrit (ex. 'Porter des verres correcteurs'). S'il n'y a que des "
            "codes, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )

    # --- Rubrique X et dates d'examens ---
    date_examen_medical: FuzzyDate = Field(
        default=None,
        description=(
            "Date de l'examen médical / Date of medical examination. Si absente, "
            "`null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_delivrance: FuzzyDate = Field(
        default=None,
        description=(
            "Rubrique X = Date de délivrance du certificat / Date of issue. Si "
            "absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_dernier_ecg: FuzzyDate = Field(
        default=None,
        description=(
            "Date du dernier électrocardiogramme / Date of last electrocardiogram. "
            "Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_prochain_ecg: FuzzyDate = Field(
        default=None,
        description=(
            "Date du prochain électrocardiogramme / Date of next "
            "electrocardiogram. Ne figure pas sur les anciens formulaires. Si "
            "absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_dernier_audiogramme: FuzzyDate = Field(
        default=None,
        description=(
            "Date du dernier audiogramme / Date of last audiogram. Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_prochain_audiogramme: FuzzyDate = Field(
        default=None,
        description=(
            "Date du prochain audiogramme / Date of next audiogram. Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_dernier_examen_ophtalmologique: FuzzyDate = Field(
        default=None,
        description=(
            "Date du dernier examen ophtalmologique / Date of last "
            "ophthalmological examination. Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    date_prochain_examen_ophtalmologique: FuzzyDate = Field(
        default=None,
        description=(
            "Date du prochain examen ophtalmologique / Date of next "
            "ophthalmological examination. Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    autre_information: Optional[str] = Field(
        default=None,
        description=(
            "Case 'Autre information / Other information', telle qu'écrite. Vide, "
            "barrée ou 'N/A' : `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )


class CertificatMedicalExtractSchema(BaseDocumentTypeSchema[CertificatMedicalModel]):
    type: str = "dsac_certificat_med"
    name: str = "Certificat médical de pilote (Part-MED)"
    description: list[str] = [
        "Certificat médical de pilote délivré selon la Part-MED (classe 1, classe 2 "
        "ou LAPL) par un médecin examinateur (AME), un centre aéromédical (AeMC) ou "
        "l'évaluateur médical de l'autorité",
        "Mentions 'MEDICAL CERTIFICATE pertaining to a Part-FCL licence', 'Issued "
        "in accordance with Part-MED', 'EUROPEAN UNION', et titre dans la langue "
        "nationale ('Certificat médical', 'Tauglichkeitszeugnis', 'Certificato "
        "medico')",
        "Rubriques numérotées en chiffres romains : I État, II classe, III numéro, "
        "IV nom, IVa ou XIV date de naissance, VI nationalité, VII signature, IX "
        "dates d'expiration, X date de délivrance, XI cachet, XIII limitations ; "
        "s'y ajoutent les dates d'examen médical, d'électrocardiogramme, "
        "d'audiogramme et d'examen ophtalmologique",
        "Petit livret plié (1/8 de A4), souvent scanné déplié ou pivoté, avec au "
        "verso le texte 'Decrease in medical fitness' ; certaines autorités "
        "délivrent aussi une version imprimée sur une page, sans numéros de "
        "rubrique",
        "Dates manuscrites, tamponnées ou imprimées ; une case sans objet est "
        "laissée vide, barrée ou marquée 'N/A'",
        "À distinguer de la licence (EASA Form 141) et du rapport médical de "
        "membre d'équipage de cabine",
    ]
    examples: list[CertificatMedicalModel] = [
        CertificatMedicalModel(
            etat_licence="France",
            autorite_emission="Direction générale de l'aviation civile",
            numero_certificat=None,
            classe="Classe 2",
            date_expiration_classe_1=None,
            date_expiration_classe_1_monopilote=None,
            date_expiration_classe_2=date(2031, 6, 2),
            date_expiration_lapl=date(2031, 6, 2),
            nom="DUPONT",
            prenom="Jean",
            date_naissance=date(2001, 3, 14),
            lieu_naissance=None,
            nationalite="Française",
            limitations=["VDL"],
            limitations_texte=None,
            date_examen_medical=date(2026, 6, 2),
            date_delivrance=date(2026, 6, 2),
            date_dernier_ecg=date(2026, 6, 2),
            date_prochain_ecg=None,
            date_dernier_audiogramme=None,
            date_prochain_audiogramme=None,
            date_dernier_examen_ophtalmologique=None,
            date_prochain_examen_ophtalmologique=None,
            autre_information=None,
        ),
        CertificatMedicalModel(
            etat_licence="Deutschland",
            autorite_emission="Luftfahrt-Bundesamt",
            numero_certificat="DEU-1234567",
            classe="Classe 1",
            date_expiration_classe_1=date(2026, 12, 12),
            date_expiration_classe_1_monopilote=date(2026, 12, 12),
            date_expiration_classe_2=date(2030, 12, 12),
            date_expiration_lapl=date(2030, 12, 12),
            nom="MÜLLER",
            prenom="Anna",
            date_naissance=date(1992, 7, 21),
            lieu_naissance=None,
            nationalite="DEUTSCH",
            limitations=["VML"],
            limitations_texte=(
                "Valid only with correction for defective distant, intermediate "
                "and near vision"
            ),
            date_examen_medical=date(2025, 12, 12),
            date_delivrance=date(2025, 12, 12),
            date_dernier_ecg=date(2025, 12, 12),
            date_prochain_ecg=date(2027, 12, 12),
            date_dernier_audiogramme=date(2025, 12, 12),
            date_prochain_audiogramme=date(2030, 12, 12),
            date_dernier_examen_ophtalmologique=date(2025, 12, 12),
            date_prochain_examen_ophtalmologique=None,
            autre_information=None,
        ),
        CertificatMedicalModel(
            etat_licence="FRANCE",
            autorite_emission="Direction générale de l'aviation civile",
            numero_certificat=None,
            classe="Classe 2",
            date_expiration_classe_1=None,
            date_expiration_classe_1_monopilote=None,
            date_expiration_classe_2=date(2027, 9, 2),
            date_expiration_lapl=date(2027, 9, 2),
            nom="MARTIN",
            prenom="Claire Sophie",
            date_naissance=date(1980, 11, 5),
            lieu_naissance="LYON",
            nationalite="FRANÇAISE",
            limitations=[],
            limitations_texte=None,
            date_examen_medical=date(2025, 9, 2),
            date_delivrance=date(2025, 10, 21),
            date_dernier_ecg=None,
            date_prochain_ecg=None,
            date_dernier_audiogramme=None,
            date_prochain_audiogramme=None,
            date_dernier_examen_ophtalmologique=None,
            date_prochain_examen_ophtalmologique=None,
            autre_information=None,
        ),
    ]
    document_model: Type[CertificatMedicalModel] = CertificatMedicalModel

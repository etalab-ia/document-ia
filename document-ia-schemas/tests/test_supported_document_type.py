import pytest

from document_ia_schemas import SupportedDocumentType


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        ("autre", SupportedDocumentType.AUTRE),
        ("quittance_loyer", SupportedDocumentType.QUITTANCE_LOYER),
        (
            "attestation_france_travail",
            SupportedDocumentType.ATTESTATION_FRANCE_TRAVAIL,
        ),
        ("attestation_hebergement", SupportedDocumentType.ATTESTATION_HEBERGEMENT),
        ("attestation_pension", SupportedDocumentType.ATTESTATION_PENSION),
        ("taxe_fonciere", SupportedDocumentType.TAXE_FONCIERE),
        ("attestation_caf_msa", SupportedDocumentType.ATTESTATION_CAF_MSA),
        (
            "attestation_demande_logement_social",
            SupportedDocumentType.ATTESTATION_DEMANDE_LOGEMENT_SOCIAL,
        ),
    ],
)
def test_supported_document_type_from_str_accepts_known_values(raw_value, expected):
    assert SupportedDocumentType.from_str(raw_value) == expected

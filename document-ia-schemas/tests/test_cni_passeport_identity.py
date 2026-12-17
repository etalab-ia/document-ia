import pytest

from document_ia_schemas import resolve_extract_schema
from document_ia_schemas.cni import CNIExtractSchema, CNIModel
from document_ia_schemas.field_metrics import Metric
from document_ia_schemas.passeport import PasseportExtractSchema, PasseportModel


@pytest.mark.parametrize(
    ("raw_identity", "expected_identity"),
    [
        ("M. DUPONT, JEAN PATRICK", "DUPONT JEAN PATRICK"),
        ("Mme DUPONT  Jeanne", "DUPONT Jeanne"),
        ("   ", None),
        (None, None),
    ],
)
def test_cni_identite_titulaire_normalization(
    raw_identity: str | None, expected_identity: str | None
):
    model = CNIModel(identite_titulaire=raw_identity)
    assert model.identite_titulaire == expected_identity


@pytest.mark.parametrize(
    ("raw_identity", "expected_identity"),
    [
        ("M. DUPONT, JEAN PATRICK", "DUPONT JEAN PATRICK"),
        ("Mme DUPONT  Jeanne", "DUPONT Jeanne"),
        ("   ", None),
        (None, None),
    ],
)
def test_passeport_identite_titulaire_normalization(
    raw_identity: str | None, expected_identity: str | None
):
    model = PasseportModel(
        numero_document="123456789012",
        nom="DUPONT",
        prenom="JEAN",
        identite_titulaire=raw_identity,
        lieu_naissance="PARIS 15e",
        nationalite="Française",
        bande_mrz="P<FRADUPONT<<JEAN<<<<<<<<<<<<<<<<<<<<<<<<<<<",
    )
    assert model.identite_titulaire == expected_identity


@pytest.mark.parametrize(
    ("doc_type", "expected_cls"),
    [
        ("cni", CNIExtractSchema),
        ("passeport", PasseportExtractSchema),
    ],
)
def test_identity_card_schemas_resolve_and_expose_identite_titulaire(
    doc_type: str, expected_cls: type
):
    schema = resolve_extract_schema(doc_type)
    assert isinstance(schema, expected_cls)
    assert schema.examples[0].identite_titulaire == "DUPONT JEAN PATRICK"

    field_info = schema.document_model.model_fields["identite_titulaire"]
    assert field_info.default is None
    assert field_info.json_schema_extra == {
        "metrics": [
            Metric.TOKEN_SET_EQUALITY,
            Metric.LEVENSHTEIN_DISTANCE,
        ]
    }

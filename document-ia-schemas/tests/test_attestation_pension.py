from typing import Any

from document_ia_schemas import (
    INVALID_DATE_CODE,
    InvalidProperty,
    resolve_extract_schema,
)
from document_ia_schemas.attestation_pension import (
    AttestationPensionExtractSchema,
    AttestationPensionModel,
    NatureDocumentPension,
    PeriodiciteVersement,
    TypePension,
    VersementPensionModel,
)


def _contains_key_recursively(payload: Any, target_key: str) -> bool:
    if isinstance(payload, dict):
        if target_key in payload:
            return True
        return any(
            _contains_key_recursively(value, target_key) for value in payload.values()
        )
    if isinstance(payload, list):
        return any(_contains_key_recursively(item, target_key) for item in payload)
    return False


def test_resolve_attestation_pension_schema():
    schema = resolve_extract_schema("attestation_pension")

    assert isinstance(schema, AttestationPensionExtractSchema)
    assert schema.type == "attestation_pension"
    assert schema.name == "Attestation de pension ou de retraite"

    json_schema = schema.get_json_schema_dict()
    assert "$defs" in json_schema
    assert not _contains_key_recursively(json_schema, "metrics")


def test_attestation_pension_identity_normalization():
    model = AttestationPensionModel(beneficiaire="Mme DUPONT, Camille")

    assert model.beneficiaire == "DUPONT Camille"


def test_attestation_pension_nested_fuzzy_date():
    model = AttestationPensionModel(
        versements=[
            VersementPensionModel(
                libelle="Retraite personnelle",
                periode_debut="2026-02-01",
                periode_fin="2026-02-29",
                montant_net=712.40,
            )
        ],
    )

    expected_anomaly = InvalidProperty(
        code=INVALID_DATE_CODE,
        raw_value="2026-02-29",
    )
    assert model.versements[0].periode_fin == expected_anomaly


def test_attestation_pension_examples_are_valid():
    schema = AttestationPensionExtractSchema()

    assert len(schema.examples) == 3

    for example in schema.examples:
        validated = AttestationPensionModel.model_validate(example.model_dump())
        assert validated == example

    mensuel_example, invalidite_example, annuel_example = schema.examples

    assert mensuel_example.nature_document == NatureDocumentPension.ATTESTATION_PAIEMENT
    assert all(
        versement.periodicite == PeriodiciteVersement.MENSUELLE
        for versement in mensuel_example.versements
    )

    assert invalidite_example.nature_document == (
        NatureDocumentPension.NOTIFICATION_ATTRIBUTION
    )
    assert invalidite_example.versements[0].type_pension == TypePension.INVALIDITE

    assert annuel_example.organisme_payeur == "Agirc-Arrco"
    assert len(annuel_example.versements) == 2
    assert all(
        versement.periodicite == PeriodiciteVersement.ANNUELLE
        for versement in annuel_example.versements
    )
    assert {versement.type_pension for versement in annuel_example.versements} == {
        TypePension.RETRAITE_COMPLEMENTAIRE,
        TypePension.REVERSION,
    }


def test_attestation_pension_fields_have_no_inline_examples():
    for model in (AttestationPensionModel, VersementPensionModel):
        for name, field in model.model_fields.items():
            assert not field.examples, f"{model.__name__}.{name}"

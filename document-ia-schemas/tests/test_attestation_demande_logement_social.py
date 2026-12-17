from typing import Any

from document_ia_schemas import (
    INVALID_DATE_CODE,
    InvalidProperty,
    resolve_extract_schema,
)
from document_ia_schemas.attestation_demande_logement_social import (
    AttestationDemandeLogementSocialExtractSchema,
    AttestationDemandeLogementSocialModel,
    NatureAttestationDemandeLogementSocial,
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


def test_resolve_attestation_demande_logement_social_schema():
    schema = resolve_extract_schema("attestation_demande_logement_social")

    assert isinstance(schema, AttestationDemandeLogementSocialExtractSchema)
    assert schema.type == "attestation_demande_logement_social"
    assert schema.name == "Attestation de demande de logement social"

    json_schema = schema.get_json_schema_dict()
    assert "$defs" in json_schema
    assert not _contains_key_recursively(json_schema, "metrics")


def test_attestation_demande_logement_social_has_no_field_examples():
    schema = AttestationDemandeLogementSocialExtractSchema()

    for (
        field_name,
        field_info,
    ) in AttestationDemandeLogementSocialModel.model_fields.items():
        assert field_info.examples is None, (
            f"Field '{field_name}' must not define examples at Field(...) level"
        )

    json_schema = schema.get_json_schema_dict()
    assert not _contains_key_recursively(json_schema, "examples")
    assert len(schema.examples) == 2


def test_attestation_demande_logement_social_identity_normalization():
    model = AttestationDemandeLogementSocialModel(
        demandeur="Mme DUPONT, Camille",
        co_demandeur="M. DUPONT, Alex",
    )

    assert model.demandeur == "DUPONT Camille"
    assert model.co_demandeur == "DUPONT Alex"


def test_attestation_demande_logement_social_fuzzy_dates():
    model = AttestationDemandeLogementSocialModel(
        date_depot="2026-02-29",
        date_dernier_renouvellement="2026-02-29",
        date_limite_validite="2026-02-29",
        date_edition="2026-02-29",
    )

    expected_anomaly = InvalidProperty(
        code=INVALID_DATE_CODE,
        raw_value="2026-02-29",
    )
    assert model.date_depot == expected_anomaly
    assert model.date_dernier_renouvellement == expected_anomaly
    assert model.date_limite_validite == expected_anomaly
    assert model.date_edition == expected_anomaly


def test_attestation_demande_logement_social_examples_are_valid():
    schema = AttestationDemandeLogementSocialExtractSchema()

    assert len(schema.examples) == 2

    for example in schema.examples:
        validated = AttestationDemandeLogementSocialModel.model_validate(
            example.model_dump()
        )
        assert validated == example

    enregistrement_example, renouvellement_example = schema.examples

    assert (
        enregistrement_example.nature_document
        == NatureAttestationDemandeLogementSocial.ENREGISTREMENT
    )
    assert enregistrement_example.numero_unique == "044022600000012345"
    assert enregistrement_example.numero_unique.startswith("0")
    assert len(enregistrement_example.numero_unique) == 18

    assert (
        renouvellement_example.nature_document
        == NatureAttestationDemandeLogementSocial.RENOUVELLEMENT
    )
    assert renouvellement_example.numero_unique == "0340921000000A1234"
    assert renouvellement_example.numero_unique.startswith("0")
    assert any(ch.isalpha() for ch in renouvellement_example.numero_unique)
    assert len(renouvellement_example.numero_unique) == 18

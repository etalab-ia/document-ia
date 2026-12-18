from typing import Any

from document_ia_schemas import (
    INVALID_DATE_CODE,
    InvalidProperty,
    resolve_extract_schema,
)
from document_ia_schemas.attestation_france_travail import (
    AttestationFranceTravailExtractSchema,
    AttestationFranceTravailModel,
    NatureDocumentFranceTravail,
    PaiementFranceTravailModel,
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


def test_resolve_attestation_france_travail_schema():
    schema = resolve_extract_schema("attestation_france_travail")

    assert isinstance(schema, AttestationFranceTravailExtractSchema)
    assert schema.type == "attestation_france_travail"
    assert schema.name == "Attestation France Travail"

    json_schema = schema.get_json_schema_dict()
    assert "$defs" in json_schema
    assert not _contains_key_recursively(json_schema, "metrics")


def test_attestation_france_travail_identity_normalization():
    model = AttestationFranceTravailModel(demandeur_emploi="M. DUPONT, Camille")

    assert model.demandeur_emploi == "DUPONT Camille"


def test_attestation_france_travail_nested_fuzzy_date():
    model = AttestationFranceTravailModel(
        paiements=[
            PaiementFranceTravailModel(
                libelle="Allocation d'aide au retour à l'emploi",
                periode_debut="2026-02-01",
                periode_fin="2026-02-29",
                date_paiement="2026-03-02",
                montant_net=868.00,
            )
        ],
    )

    expected_anomaly = InvalidProperty(
        code=INVALID_DATE_CODE,
        raw_value="2026-02-29",
    )
    assert model.paiements[0].periode_fin == expected_anomaly


def test_attestation_france_travail_examples_are_valid():
    schema = AttestationFranceTravailExtractSchema()

    assert len(schema.examples) == 3

    for example in schema.examples:
        validated = AttestationFranceTravailModel.model_validate(example.model_dump())
        assert validated == example

    paiement_example, situation_example, droits_example = schema.examples

    assert paiement_example.nature_document == (
        NatureDocumentFranceTravail.ATTESTATION_PAIEMENT
    )
    for paiement in paiement_example.paiements:
        assert paiement.nombre_jours is not None
        assert paiement.montant_net == (
            paiement.nombre_jours * paiement_example.allocation_journaliere_nette
        )

    assert situation_example.nature_document == (
        NatureDocumentFranceTravail.AVIS_SITUATION
    )
    assert situation_example.paiements == []

    assert droits_example.nature_document == (
        NatureDocumentFranceTravail.NOTIFICATION_DROITS
    )
    assert droits_example.allocation_journaliere_brute is not None
    assert droits_example.allocation_journaliere_nette is None
    assert droits_example.paiements == []


def test_attestation_france_travail_fields_have_no_inline_examples():
    for model in (AttestationFranceTravailModel, PaiementFranceTravailModel):
        for name, field in model.model_fields.items():
            assert not field.examples, f"{model.__name__}.{name}"

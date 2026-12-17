from typing import Any

from document_ia_schemas import (
    INVALID_DATE_CODE,
    InvalidProperty,
    resolve_extract_schema,
)
from document_ia_schemas.attestation_caf_msa import (
    AttestationCafMsaExtractSchema,
    AttestationCafMsaModel,
    NatureAttestationCafMsa,
    PersonneFoyerCafMsaModel,
    PrestationCafMsaModel,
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


def test_resolve_attestation_caf_msa_schema():
    schema = resolve_extract_schema("attestation_caf_msa")

    assert isinstance(schema, AttestationCafMsaExtractSchema)
    assert schema.type == "attestation_caf_msa"
    assert schema.name == "Attestation CAF ou MSA"

    json_schema = schema.get_json_schema_dict()
    assert "$defs" in json_schema
    assert not _contains_key_recursively(json_schema, "metrics")


def test_attestation_caf_msa_identity_normalization():
    model = AttestationCafMsaModel(
        allocataire="Mme DUPONT, Camille",
        conjoint="M. DUPONT, Alex",
        personnes_a_charge=[
            PersonneFoyerCafMsaModel(identite="Mlle DUPONT, Léa"),
            PersonneFoyerCafMsaModel(identite="Monsieur DUPONT, Hugo"),
        ],
    )

    assert model.allocataire == "DUPONT Camille"
    assert model.conjoint == "DUPONT Alex"
    assert model.personnes_a_charge[0].identite == "DUPONT Léa"
    assert model.personnes_a_charge[1].identite == "DUPONT Hugo"


def test_attestation_caf_msa_nested_fuzzy_date():
    model = AttestationCafMsaModel(
        prestations=[
            PrestationCafMsaModel(
                libelle="Allocations familiales",
                periode_debut="2026-02-01",
                periode_fin="2026-02-29",
                montant=148.52,
            )
        ],
        personnes_a_charge=[
            PersonneFoyerCafMsaModel(
                identite="DUPONT Léa",
                date_naissance="2026-02-29",
            )
        ],
    )

    expected_anomaly = InvalidProperty(
        code=INVALID_DATE_CODE,
        raw_value="2026-02-29",
    )
    assert model.prestations[0].periode_fin == expected_anomaly
    assert model.personnes_a_charge[0].date_naissance == expected_anomaly


def test_attestation_caf_msa_examples_are_valid():
    schema = AttestationCafMsaExtractSchema()

    assert len(schema.examples) == 3

    for example in schema.examples:
        validated = AttestationCafMsaModel.model_validate(example.model_dump())
        assert validated == example

    paiement_example, droits_example, qf_example = schema.examples

    assert paiement_example.nature_document == (
        NatureAttestationCafMsa.ATTESTATION_PAIEMENT
    )
    assert paiement_example.quotient_familial is None
    assert len(paiement_example.prestations) > 0

    assert droits_example.nature_document == NatureAttestationCafMsa.ATTESTATION_DROITS
    assert isinstance(droits_example.quotient_familial, int)
    assert droits_example.quotient_familial == 540

    assert qf_example.nature_document == (
        NatureAttestationCafMsa.ATTESTATION_QUOTIENT_FAMILIAL
    )
    assert isinstance(qf_example.quotient_familial, int)
    assert qf_example.quotient_familial == 612
    assert qf_example.prestations == []
    assert qf_example.nombre_enfants_a_charge == 1
    assert len(qf_example.personnes_a_charge) == 1

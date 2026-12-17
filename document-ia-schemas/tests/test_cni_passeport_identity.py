from datetime import date
from typing import Any

import pytest

from document_ia_schemas import resolve_extract_schema
from document_ia_schemas.cni import CNIExtractSchema, CNIModel
from document_ia_schemas.field_metrics import Metric
from document_ia_schemas.passeport import PasseportExtractSchema, PasseportModel


def _icao_check_digit(value: str) -> str:
    """Compute ICAO Doc 9303 check digit using 7-3-1 weights mod 10."""
    weights = (7, 3, 1)
    total = 0
    for idx, ch in enumerate(value):
        if ch == "<":
            char_val = 0
        elif "0" <= ch <= "9":
            char_val = ord(ch) - ord("0")
        elif "A" <= ch <= "Z":
            char_val = ord(ch) - ord("A") + 10
        else:
            raise ValueError(f"Invalid MRZ character: {ch!r}")
        total += char_val * weights[idx % 3]
    return str(total % 10)


def _iter_dict_keys(obj: Any) -> set[str]:
    """Recursively collect all dictionary keys inside a JSON-like structure."""
    keys: set[str] = set()
    if isinstance(obj, dict):
        for key, value in obj.items():
            keys.add(str(key))
            keys.update(_iter_dict_keys(value))
    elif isinstance(obj, list):
        for item in obj:
            keys.update(_iter_dict_keys(item))
    return keys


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
) -> None:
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
) -> None:
    model = PasseportModel(
        numero_document="10AB12345",
        nom="DUPONT",
        prenom="JEAN",
        identite_titulaire=raw_identity,
        lieu_naissance="PARIS 15e",
        nationalite="Française",
        bande_mrz=(
            "P<FRADUPONT<<JEAN<PATRICK<<<<<<<<<<<<<<<<<<<"
            "10AB123457FRA9001011M2001012<<<<<<<<<<<<<<04"
        ),
    )
    assert model.identite_titulaire == expected_identity


def test_cni_and_passeport_identite_titulaire_defaults_to_none_when_omitted() -> None:
    cni = CNIModel()
    assert cni.identite_titulaire is None

    passeport = PasseportModel(
        numero_document="10AB12345",
        nom="DUPONT",
        prenom="JEAN",
        lieu_naissance="PARIS 15e",
        nationalite="Française",
        bande_mrz=(
            "P<FRADUPONT<<JEAN<PATRICK<<<<<<<<<<<<<<<<<<<"
            "10AB123457FRA9001011M2001012<<<<<<<<<<<<<<04"
        ),
    )
    assert passeport.identite_titulaire is None


@pytest.mark.parametrize(
    ("doc_type", "expected_cls"),
    [
        ("cni", CNIExtractSchema),
        ("passeport", PasseportExtractSchema),
    ],
)
def test_identity_card_schemas_resolve_and_expose_identite_titulaire(
    doc_type: str, expected_cls: type
) -> None:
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


@pytest.mark.parametrize("doc_type", ["cni", "passeport"])
def test_json_schema_dict_excludes_metrics_and_examples(doc_type: str) -> None:
    schema = resolve_extract_schema(doc_type)
    json_schema = schema.get_json_schema_dict()
    all_keys = _iter_dict_keys(json_schema)

    assert "metrics" not in all_keys
    assert "examples" not in all_keys


def test_cni_example_mrz_is_valid_icao_td1_and_consistent() -> None:
    example = CNIExtractSchema().examples[0]
    assert example.bande_mrz is not None
    assert example.numero_document is not None
    assert isinstance(example.date_naissance, date)
    assert isinstance(example.date_expiration, date)
    assert example.nom is not None
    assert example.identite_titulaire is not None

    mrz = example.bande_mrz
    assert len(mrz) == 90
    line1, line2, line3 = mrz[0:30], mrz[30:60], mrz[60:90]

    # Line 1: document type, issuing state, document number + check digit
    assert line1[0:2] == "ID"
    assert line1[2:5] == "FRA"
    doc_num = line1[5:14]
    doc_num_cd = line1[14]
    assert doc_num.rstrip("<") == example.numero_document
    assert doc_num_cd == _icao_check_digit(doc_num)

    # Line 2: DOB + CD, sex, expiry + CD, nationality, optional data, composite CD
    dob = line2[0:6]
    dob_cd = line2[6]
    assert dob == example.date_naissance.strftime("%y%m%d")
    assert dob_cd == _icao_check_digit(dob)
    assert line2[7] in {"M", "F", "<"}

    expiry = line2[8:14]
    expiry_cd = line2[14]
    assert expiry == example.date_expiration.strftime("%y%m%d")
    assert expiry_cd == _icao_check_digit(expiry)
    assert line2[15:18] == "FRA"

    composite_data = line1[5:30] + line2[0:7] + line2[8:15] + line2[18:29]
    assert line2[29] == _icao_check_digit(composite_data)

    # Line 3: surname<<given<names
    surname, given_names = line3.rstrip("<").split("<<", maxsplit=1)
    assert surname == example.nom
    mrz_identity = f"{surname} {' '.join(given_names.split('<'))}"
    assert mrz_identity == example.identite_titulaire


def test_passeport_example_mrz_is_valid_icao_td3_and_consistent() -> None:
    example = PasseportExtractSchema().examples[0]
    assert isinstance(example.date_naissance, date)
    assert isinstance(example.date_expiration, date)
    assert example.identite_titulaire is not None

    mrz = example.bande_mrz
    assert len(mrz) == 88
    line1, line2 = mrz[0:44], mrz[44:88]

    # Line 1: document type, issuing state, surname<<given<names
    assert line1[0:2] == "P<"
    assert line1[2:5] == "FRA"
    surname, given_names = line1[5:].rstrip("<").split("<<", maxsplit=1)
    assert surname == example.nom
    mrz_identity = f"{surname} {' '.join(given_names.split('<'))}"
    assert mrz_identity == example.identite_titulaire

    # Line 2: doc number + CD, nationality, DOB + CD, sex, expiry + CD, optional + CD, composite CD
    doc_num = line2[0:9]
    doc_num_cd = line2[9]
    assert doc_num.rstrip("<") == example.numero_document
    assert doc_num_cd == _icao_check_digit(doc_num)
    assert line2[10:13] == "FRA"

    dob = line2[13:19]
    dob_cd = line2[19]
    assert dob == example.date_naissance.strftime("%y%m%d")
    assert dob_cd == _icao_check_digit(dob)
    assert line2[20] in {"M", "F", "<"}

    expiry = line2[21:27]
    expiry_cd = line2[27]
    assert expiry == example.date_expiration.strftime("%y%m%d")
    assert expiry_cd == _icao_check_digit(expiry)

    optional_data = line2[28:42]
    optional_cd = line2[42]
    assert optional_cd == _icao_check_digit(optional_data)

    composite_data = line2[0:10] + line2[13:20] + line2[21:43]
    assert line2[43] == _icao_check_digit(composite_data)

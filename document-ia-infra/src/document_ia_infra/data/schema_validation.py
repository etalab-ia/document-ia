import re

_SCHEMA_IDENTIFIER_RE = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]{0,62}\Z")


def validate_schema_identifier(schema: str) -> str:
    """Validate a PostgreSQL schema identifier before interpolating it in SQL."""
    if not _SCHEMA_IDENTIFIER_RE.fullmatch(schema):
        raise ValueError(
            f"Invalid PostgreSQL schema identifier (length={len(schema)}). "
            r"Expected pattern \A[A-Za-z_][A-Za-z0-9_]{0,62}\Z."
        )
    return schema

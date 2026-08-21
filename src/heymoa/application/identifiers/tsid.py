import re

from tsidpy import TSID

__all__ = ["Tsid", "new_tsid", "parse_tsid", "validate_tsid_wire"]

Tsid = TSID

_CANONICAL_TSID = re.compile(r"^[0-9A-F][0-9A-HJKMNP-TV-Z]{12}$")


def validate_tsid_wire(value: object) -> str:
    if not isinstance(value, str) or _CANONICAL_TSID.fullmatch(value) is None:
        raise ValueError("canonical TSID 문자열이 아닙니다")
    return value


def parse_tsid(value: str) -> Tsid:
    canonical = validate_tsid_wire(value)
    try:
        parsed = TSID.from_string(canonical)
    except (TypeError, ValueError) as error:
        raise ValueError("canonical TSID 문자열이 아닙니다") from error
    if parsed.to_string() != canonical:
        raise ValueError("canonical TSID 문자열이 아닙니다")
    return parsed


def new_tsid() -> Tsid:
    return parse_tsid(TSID.create().to_string())

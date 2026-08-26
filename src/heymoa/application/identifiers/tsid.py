import re

from tsidpy import TSID

__all__ = ["CANONICAL_TSID", "Tsid", "new_tsid", "parse_tsid", "validate_tsid_wire"]

Tsid = TSID

CANONICAL_TSID = r"^[0-9A-F][0-9A-HJKMNP-TV-Z]{12}$"
"""**첫 글자가 좁습니다.** TSID는 64비트라 Crockford 13자로 쓰면 첫 글자가 `0-F`까지만
나옵니다. 이 자리를 나머지 열두 글자와 같게 적으면 `Z…` 같은 값이 접수를 통과하고,
모델을 다 부른 뒤 callback 에서 거절됩니다 — 결과도 비용도 잃습니다.

**표현이 여럿이 되지 않게 wire 검증도 이것을 씁니다.**
"""

_CANONICAL_TSID = re.compile(CANONICAL_TSID)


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

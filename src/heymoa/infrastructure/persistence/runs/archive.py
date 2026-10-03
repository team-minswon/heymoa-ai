"""보관 본문의 바이트 형식입니다. 같은 입력이 늘 같은 바이트가 되어야 digest 와 멱등 비교가 맞습니다."""

import json
from datetime import date
from typing import Any

from heymoa.application.identifiers.tsid import Tsid

__all__ = ["to_archive_json"]


def to_archive_json(value: Any) -> bytes:
    return json.dumps(
        value, default=_identifier, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()


def _identifier(value: Any) -> str:
    if isinstance(value, Tsid):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError("보관 형식으로 변환할 수 없는 값입니다")

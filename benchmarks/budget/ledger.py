"""유료 호출을 한 줄씩 남기는 원장입니다.

**거절하지 않습니다.** 넘긴 값도 이미 청구된 사실이라 적습니다. 적기를 거절하면 다음 실행이
남은 값을 실제보다 많다고 봅니다. 넘기지 않게 막는 일은 요청 전에 보는 `Meter` 가 합니다.

**기계 하나에 하나입니다.** 결과 폴더나 worktree 에 두면 `exp/` worktree 를 새로 팔 때마다
누적이 0 이 되어, 같은 실험을 다시 돌리면 상한을 통째로 새로 받습니다.
"""

import json
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any

__all__ = ["Ledger", "LedgerEntry", "Role"]


# 줄의 어휘와 줄과 파일은 원장 형식 하나가 바뀔 때 함께 바뀌어 한 파일에 둡니다.
class Role(StrEnum):
    """누구의 호출인가입니다. 제품 비용과 채점 비용을 섞지 않으려고 가릅니다."""

    PRODUCT = "product"
    JUDGE = "judge"


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    """호출 하나입니다."""

    experiment: str
    sequence: int
    role: Role
    model: str
    input_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    reasoning_tokens: int
    output_tokens: int
    estimated_usd: Decimal | None
    """사용량을 못 읽었으면 해당 없음입니다. 0 으로 적으면 쓴 호출이 공짜로 보입니다."""

    actual_usd: Decimal | None
    """게이트웨이가 응답에 실은 실비입니다. 안 실렸으면 해당 없음입니다."""


class Ledger:
    """추가만 하는 jsonl 파일입니다."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def append(self, entry: LedgerEntry) -> None:
        """한 줄을 더합니다. 줄마다 파일을 닫아 실행이 중간에 끊겨도 앞 줄이 남습니다."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        row = asdict(entry) | {
            "estimated_usd": None if entry.estimated_usd is None else str(entry.estimated_usd),
            "actual_usd": None if entry.actual_usd is None else str(entry.actual_usd),
        }
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

    def require_writable(self) -> None:
        """원장에 쓸 수 있는지 확인합니다. 과금 요청 전에 부릅니다.

        Raises:
            ValueError: 원장 자리를 만들거나 열 수 없습니다. 요청 뒤에야 알면 쓴 값이 원장에 안 남아
                다시 돌릴 때 잔액이 되살아납니다.
        """
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8"):
                pass
        except OSError as error:
            raise ValueError(f"원장에 쓸 수 없습니다: {self._path} ({error})") from error

    def spent_by(self, experiment: str) -> Decimal:
        """그 실험 이름으로 지금까지 쓴 USD 의 합입니다. 줄마다 실비가 있으면 실비, 없으면 추정입니다.

        원장이 없으면 0 입니다. 실비 칸이 생기기 전의 옛 줄은 추정으로 셉니다.

        Raises:
            ValueError: 읽을 수 없는 줄이 있거나 원장 자리가 파일이 아닙니다. 건너뛰면 쓴 값을 덜 세어 상한을 넘기게 됩니다.
        """
        priced = (row.get("actual_usd") or row["estimated_usd"] for row in self._rows(experiment))
        return sum((Decimal(usd) for usd in priced if usd is not None), Decimal(0))

    def has_unpriced(self, experiment: str) -> bool:
        """그 실험 이름으로 값을 못 매긴 호출이 적혀 있나입니다. 있으면 잔액을 셀 수 없습니다.

        Raises:
            ValueError: 읽을 수 없는 줄이 있습니다.
        """
        return any(row["estimated_usd"] is None for row in self._rows(experiment))

    def _rows(self, experiment: str) -> Iterator[dict[str, Any]]:
        if not self._path.exists():
            return
        if not self._path.is_file():
            raise ValueError(
                f"원장 자리가 파일이 아닙니다: {self._path}. 요청을 보내기 전에 막습니다"
            )
        lines = self._path.read_text(encoding="utf-8").splitlines()
        for number, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"{self._path}:{number} 원장 줄을 읽을 수 없습니다") from error
            if row["experiment"] == experiment:
                yield row

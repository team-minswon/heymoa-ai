"""주장 판정을 받을 케이스를 고릅니다. 등급 판정은 늘 모든 케이스를 받습니다.

주장 판정은 단위마다 분해·라벨을 따로 불러 등급보다 몇 배 오래 걸립니다. 실험을 빨리 돌려야 할 때
주장 판정을 건너뛰거나 케이스 표본으로만 하고, 건너뛴 케이스는 결측이 아니라 건너뜀으로 따로 셉니다.
"""

import random
from collections.abc import Iterable
from dataclasses import dataclass

__all__ = ["EVERY_CASE", "ClaimSampling"]


@dataclass(frozen=True, slots=True)
class ClaimSampling:
    """주장 판정을 받을 케이스 수와 표본 시드입니다. 수를 비우면 모든 케이스, 0 이면 등급만입니다."""

    cases: int | None = None
    seed: int = 0

    def __post_init__(self) -> None:
        if self.cases is not None and self.cases < 0:
            raise ValueError(f"주장 판정 표본 케이스 수는 0 이상이어야 합니다: {self.cases}")

    @property
    def is_full(self) -> bool:
        return self.cases is None

    def select(self, case_ids: Iterable[str]) -> frozenset[str]:
        """주장 판정을 받을 케이스입니다. 케이스 id 를 정렬한 뒤 시드로 뽑아 입력 순서와 무관합니다."""
        ordered = sorted(set(case_ids))
        if self.cases is None or self.cases >= len(ordered):
            return frozenset(ordered)
        return frozenset(random.Random(self.seed).sample(ordered, self.cases))  # noqa: S311 — 보안이 아닌 재현용 표본입니다.


EVERY_CASE = ClaimSampling()
"""모든 케이스의 주장을 판정합니다. 채점의 기본값입니다."""

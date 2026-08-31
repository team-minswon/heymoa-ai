from enum import StrEnum

__all__ = ["UnitKind"]


class UnitKind(StrEnum):
    """전사에서 파생한 단위를 무엇이 만들었나입니다.

    끊는 기준이 바뀌어도 이 둘은 그대로입니다 — 기준 교체가 커터 교체로 끝나게 하려고
    행 모양과 갈라 두었습니다.
    """

    BATCH = "BATCH"
    """실시간 cycle 이 명제를 뽑은 구간입니다. sequence 범위가 있습니다."""

    CHUNK = "CHUNK"
    """전체 분석 lane 의 커터가 자른 조각입니다. sequence 범위가 없습니다."""

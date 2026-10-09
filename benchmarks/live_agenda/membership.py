"""요약의 안건 소속을 Sonnet 기준 구간에 맞대는 자입니다. 안건 번호는 자리마다 달라 다수결로 짝지웁니다."""

from collections import Counter
from collections.abc import Mapping, Sequence

from benchmarks.live_agenda.tracker import DRIFT, NONE

__all__ = ["accuracy", "derived_members"]


def derived_members(labels: Sequence[int], items: Mapping[str, int]) -> dict[str, int | None]:
    """구간에서 파생한 소속입니다. 요약의 마지막 근거 줄이 그때 활성인 안건에 속합니다."""
    return {pid: (None if labels[at] in (DRIFT, NONE) else labels[at]) for pid, at in items.items()}


def accuracy(
    pred: Mapping[str, int | None], ref_labels: Sequence[int], items: Mapping[str, int]
) -> tuple[int, int, int, int]:
    """(맞힘, 요약 수, 예측 안건 수, 기준 안건 수). 예측 안건마다 그 요약들이 기준에서 가장 많이 속한
    안건으로 옮긴 뒤 셉니다. 여러 예측 안건이 한 기준 안건으로 갈 수 있어 안건 수를 같이 봅니다."""
    gold = {
        pid: (None if ref_labels[at] in (DRIFT, NONE) else ref_labels[at])
        for pid, at in items.items()
    }
    votes: dict[int, Counter[int | None]] = {}
    for pid, agenda in pred.items():
        if agenda is not None:
            votes.setdefault(agenda, Counter())[gold[pid]] += 1
    mapping = {agenda: c.most_common(1)[0][0] for agenda, c in votes.items()}
    hits = sum(
        1 for pid, agenda in pred.items() if (mapping.get(agenda) if agenda else None) == gold[pid]
    )
    used_gold = {g for g in gold.values() if g is not None}
    return hits, len(pred), len(votes), len(used_gold)

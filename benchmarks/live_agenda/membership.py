"""요약의 안건 소속을 Sonnet 기준 구간에 맞대는 자입니다. 안건 번호는 자리마다 달라 다수결로 짝지웁니다."""

from collections import Counter
from collections.abc import Mapping, Sequence

from benchmarks.live_agenda.tracker import BATCH_LINES, DRIFT, NONE

__all__ = ["CASES", "accuracy", "by_case", "derived_members"]

CASES = ("안건 안", "다시 꺼낸 주제", "벗어나는 주제", "섞인 바퀴")
"""안건 안: 그 안건의 첫 구간에서 나온 요약. 다시 꺼낸 주제: 다른 논의 뒤 그 안건으로 돌아온 구간의 요약 —
새 안건이 아니라 앞 안건에 붙어야 합니다. 벗어나는 주제: 기준이 이탈로 그은 줄(주입 포함)의 요약 — 소속 없음이
정답입니다. 섞인 바퀴: 같은 바퀴에 든 요약들의 정답이 서로 다른 경우 — 일부만 붙거나 서로 다른 안건에 붙어야
합니다(앞 셋과 겹쳐 셉니다)."""


def derived_members(labels: Sequence[int], items: Mapping[str, int]) -> dict[str, int | None]:
    """구간에서 파생한 소속입니다. 요약의 마지막 근거 줄이 그때 활성인 안건에 속합니다."""
    return {pid: (None if labels[at] in (DRIFT, NONE) else labels[at]) for pid, at in items.items()}


def accuracy(
    pred: Mapping[str, int | None], ref_labels: Sequence[int], items: Mapping[str, int]
) -> tuple[int, int, int, int]:
    """(맞힘, 요약 수, 예측 안건 수, 기준 안건 수). 예측 안건마다 그 요약들이 기준에서 가장 많이 속한
    안건으로 옮긴 뒤 셉니다. 여러 예측 안건이 한 기준 안건으로 갈 수 있어 안건 수를 같이 봅니다."""
    correct, votes = _correct(pred, ref_labels, items)
    gold = {_gold(ref_labels, at) for at in items.values()} - {None}
    return sum(correct.values()), len(pred), len(votes), len(gold)


def by_case(
    pred: Mapping[str, int | None], ref_labels: Sequence[int], items: Mapping[str, int]
) -> dict[str, tuple[int, int]]:
    correct, _ = _correct(pred, ref_labels, items)
    occurrence = _occurrence(ref_labels)
    rounds: dict[int, set[int | None]] = {}
    for at in items.values():
        rounds.setdefault(at // BATCH_LINES, set()).add(_gold(ref_labels, at))
    out = {case: [0, 0] for case in CASES}
    for pid, at in items.items():
        gold = _gold(ref_labels, at)
        cases = [
            "벗어나는 주제"
            if gold is None
            else ("안건 안" if occurrence[at] == 1 else "다시 꺼낸 주제")
        ]
        if len(rounds[at // BATCH_LINES]) > 1:
            cases.append("섞인 바퀴")
        for case in cases:
            out[case][0] += correct[pid]
            out[case][1] += 1
    return {case: (k, n) for case, (k, n) in out.items()}


def _gold(ref_labels: Sequence[int], at: int) -> int | None:
    return None if ref_labels[at] in (DRIFT, NONE) else ref_labels[at]


def _correct(
    pred: Mapping[str, int | None], ref_labels: Sequence[int], items: Mapping[str, int]
) -> tuple[dict[str, bool], dict[int, Counter[int | None]]]:
    votes: dict[int, Counter[int | None]] = {}
    for pid, agenda in pred.items():
        if agenda is not None:
            votes.setdefault(agenda, Counter())[_gold(ref_labels, items[pid])] += 1
    mapping = {agenda: c.most_common(1)[0][0] for agenda, c in votes.items()}
    correct = {
        pid: (mapping.get(agenda) if agenda is not None else None) == _gold(ref_labels, items[pid])
        for pid, agenda in pred.items()
    }
    return correct, votes


def _occurrence(labels: Sequence[int]) -> list[int]:
    """줄마다 그 안건의 몇 번째 구간인지입니다. 이탈·구간 밖은 0 입니다."""
    seen: Counter[int] = Counter()
    out = []
    for i, x in enumerate(labels):
        if x > 0 and (i == 0 or labels[i - 1] != x):
            seen[x] += 1
        out.append(seen[x] if x > 0 else 0)
    return out

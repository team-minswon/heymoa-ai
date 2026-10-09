"""요약의 안건 소속을 Sonnet 기준 소속에 맞대는 자입니다. 안건 번호는 자리마다 달라 다수결로 짝지웁니다."""

from collections import Counter
from collections.abc import Mapping, Sequence

from benchmarks.live_agenda.tracker import BATCH_LINES, DRIFT, NONE

__all__ = ["CASES", "accuracy", "by_case", "derived_members"]

CASES = ("안건 안", "다시 꺼낸 주제", "안건 밖", "섞인 바퀴")
"""안건 안: 직전 요약과 같은 안건이거나 그 안건의 첫 요약. 다시 꺼낸 주제: 다른 안건의 요약이 끼었다가 앞 안건으로
돌아온 요약 — 새 안건이 아니라 앞 안건에 붙어야 합니다. 안건 밖: 기준이 어느 안건에도 넣지 않은 요약 — 단발 이슈·메모와 주입 조각의
요약. 섞인 바퀴: 같은 바퀴에 든 요약들의 정답이 서로 다른 경우(앞 셋과 겹쳐 셉니다)."""

Members = Mapping[str, int | None]


def derived_members(labels: Sequence[int], items: Mapping[str, int]) -> dict[str, int | None]:
    """구간에서 파생한 소속입니다. 요약의 마지막 근거 줄이 그때 활성인 안건에 속합니다."""
    return {pid: (None if labels[at] in (DRIFT, NONE) else labels[at]) for pid, at in items.items()}


def accuracy(pred: Members, gold: Members) -> tuple[int, int, int, int]:
    """(맞힘, 요약 수, 예측 안건 수, 기준 안건 수). 예측 안건마다 그 요약들이 기준에서 가장 많이 속한
    안건으로 옮긴 뒤 셉니다. 여러 예측 안건이 한 기준 안건으로 갈 수 있어 안건 수를 같이 봅니다."""
    correct, votes = _correct(pred, gold)
    return sum(correct.values()), len(pred), len(votes), len(set(gold.values()) - {None})


def by_case(pred: Members, gold: Members, at: Mapping[str, int]) -> dict[str, tuple[int, int]]:
    correct, _ = _correct(pred, gold)
    rounds: dict[int, set[int | None]] = {}
    for pid, line in at.items():
        rounds.setdefault(line // BATCH_LINES, set()).add(gold[pid])
    out = {case: [0, 0] for case in CASES}
    seen: set[int] = set()
    last: int | None = None
    for pid in sorted(at, key=lambda p: at[p]):
        g = gold[pid]
        if g is None:
            case = "안건 밖"
        else:
            case = "다시 꺼낸 주제" if g in seen and g != last else "안건 안"
            seen.add(g)
            last = g
        for name in (case, *(["섞인 바퀴"] if len(rounds[at[pid] // BATCH_LINES]) > 1 else [])):
            out[name][0] += correct[pid]
            out[name][1] += 1
    return {case: (k, n) for case, (k, n) in out.items()}


def _correct(
    pred: Members, gold: Members
) -> tuple[dict[str, bool], dict[int, Counter[int | None]]]:
    votes: dict[int, Counter[int | None]] = {}
    for pid, agenda in pred.items():
        if agenda is not None:
            votes.setdefault(agenda, Counter())[gold[pid]] += 1
    mapping = {agenda: _majority(c) for agenda, c in votes.items()}
    correct = {
        pid: (mapping.get(agenda) if agenda is not None else None) == gold[pid]
        for pid, agenda in pred.items()
    }
    return correct, votes


def _majority(votes: Counter[int | None]) -> int | None:
    """예측 안건을 기준 안건 하나로 옮깁니다. 기준이 안건 밖으로 둔 요약끼리 모은 가짜 안건은 어떤 기준 안건에도
    대응하지 않습니다 — 안건 밖에 대응시키면 안건 밖 요약을 붙인 답이 정답으로 셉니다."""
    real = Counter({k: v for k, v in votes.items() if k is not None})
    return real.most_common(1)[0][0] if real else -1

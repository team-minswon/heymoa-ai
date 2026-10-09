"""실시간 안건 기록을 기준 구간·주입 정답에 맞대는 자입니다. 전부 줄 단위 라벨에서 셉니다."""

import random
from collections.abc import Sequence

from benchmarks.live_agenda.tracker import DRIFT

__all__ = [
    "TOLERANCE",
    "alerts",
    "boundaries",
    "drift_rate",
    "injection",
    "max_rolling_drift",
    "off_plan_rate",
    "random_wf1",
    "window_f1",
]

TOLERANCE = 5
"""경계가 이 줄 수 안에서 맞으면 맞힌 것으로 봅니다(배치 15줄의 3분의 1)."""
ROLLING = 60


def boundaries(labels: Sequence[int]) -> list[int]:
    return [i for i in range(1, len(labels)) if labels[i] != labels[i - 1]]


def window_f1(pred: Sequence[int], ref: Sequence[int], k: int = TOLERANCE) -> float | None:
    """예측·기준 경계를 가까운 것부터 하나씩 짝지어 ±k 안이면 맞힘으로 셉니다."""
    if not pred and not ref:
        return None
    pairs = sorted((abs(p - r), p, r) for p in pred for r in ref if abs(p - r) <= k)
    used_p, used_r, hits = set(), set(), 0
    for _, p, r in pairs:
        if p not in used_p and r not in used_r:
            used_p.add(p)
            used_r.add(r)
            hits += 1
    precision = hits / len(pred) if pred else 0.0
    recall = hits / len(ref) if ref else 0.0
    return 0.0 if hits == 0 else 2 * precision * recall / (precision + recall)


def random_wf1(ref: Sequence[int], length: int, seed: str, draws: int = 50) -> float | None:
    """기준과 같은 수의 경계를 무작위로 그었을 때의 평균 W-F1 입니다. 경계 밀도만 맞춘 바닥선입니다."""
    if not ref or length < 2:
        return None
    rng = random.Random(seed)  # noqa: S311 - 재현되는 표본 추출
    scores = [
        window_f1(sorted(rng.sample(range(1, length), min(len(ref), length - 1))), ref) or 0.0
        for _ in range(draws)
    ]
    return sum(scores) / len(scores)


def drift_rate(labels: Sequence[int]) -> float:
    return sum(1 for x in labels if x == DRIFT) / len(labels) if labels else 0.0


def off_plan_rate(labels: Sequence[int], planned: frozenset[int]) -> float:
    """계획 밖 안건에 쓴 줄의 비율입니다. 이탈·구간 밖은 세지 않습니다(분모에는 듭니다)."""
    return sum(1 for x in labels if x > 0 and x not in planned) / len(labels) if labels else 0.0


def alerts(pred: Sequence[int], ref: Sequence[int]) -> tuple[int, int]:
    """(맞은 알림, 보낸 알림). 알림은 이탈이 시작된 줄 하나이고, 그 줄부터 `TOLERANCE` 줄 안에 기준의 이탈이
    있으면 맞은 것입니다. 긴 이탈 하나와 짧은 오탐 여럿을 줄 수로 섞지 않으려고 시작 단위로 셉니다."""
    starts = [i for i, x in enumerate(pred) if x == DRIFT and (i == 0 or pred[i - 1] != DRIFT)]
    right = sum(1 for i in starts if DRIFT in ref[max(0, i - TOLERANCE) : i + TOLERANCE + 1])
    return right, len(starts)


def max_rolling_drift(labels: Sequence[int], window: int = ROLLING) -> float:
    if len(labels) <= window:
        return drift_rate(labels)
    return max(drift_rate(labels[i : i + window]) for i in range(len(labels) - window + 1))


def injection(labels: Sequence[int], spans: Sequence[tuple[int, int]]) -> tuple[int, int, int, int]:
    """(잡은 구간, 구간 수, 돌아온 구간, 돌아올 수 있던 구간). 구간 절반 이상이 이탈이면 잡은 것입니다.
    돌아옴은 잡은 구간만 셉니다(못 잡고 안건을 이어 간 것은 돌아온 것이 아닙니다). 구간 바로 앞이 안건이었다면
    구간 뒤 `TOLERANCE` 줄 안에 같은 안건이 나와야 돌아온 것입니다."""
    caught = returned = returnable = 0
    for start, end in spans:
        span = labels[start:end]
        hit = sum(1 for x in span if x == DRIFT) * 2 >= len(span)
        caught += hit
        before = labels[start - 1] if start > 0 else None
        if hit and before is not None and before > 0 and end < len(labels):
            returnable += 1
            returned += before in labels[end : end + TOLERANCE]
    return caught, len(spans), returned, returnable

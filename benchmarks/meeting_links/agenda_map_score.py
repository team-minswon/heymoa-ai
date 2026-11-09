"""연결 지도 안건 연결을 두 판정 계열의 정답에 견줘 셉니다(`fr-results/links-map/definition.md` 의 지표).

정답은 두 계열이 이번 안건마다 같은 바로 앞 단계(또는 무관)를 고른 경우만 씁니다. 바로 앞 단계는 판정자가
적은 값이 아니라 판정자가 고른 같은 줄기 안건 중 가장 늦은 것으로 코드가 정합니다. 같은 줄기 집합은 엄격하게
두 계열의 교집합으로 보고, 관대 값은 합집합입니다.
"""

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

__all__ = ["JUDGES", "latest", "score", "wilson", "without_failed"]

JUDGES = ("codex", "sonnet")
_Z = 1.96


def wilson(hits: int, total: int) -> tuple[float, float]:
    """Wilson 95% 구간입니다. 표본이 없으면 (0, 1) 입니다."""
    if total == 0:
        return 0.0, 1.0
    p = hits / total
    centre = p + _Z * _Z / (2 * total)
    spread = _Z * math.sqrt(p * (1 - p) / total + _Z * _Z / (4 * total * total))
    scale = 1 + _Z * _Z / total
    return (centre - spread) / scale, (centre + spread) / scale


def latest(keys: Iterable[str], order: Mapping[str, tuple[int, int]]) -> str | None:
    """회의 차수·안건 순서가 가장 늦은 안건입니다. 비었으면 무관(None)입니다."""
    return max(keys, key=order.__getitem__, default=None)


def score(
    judgments: Sequence[Mapping[str, Any]], links: Mapping[str, str], group: str = "source"
) -> dict[str, dict[str, Any]]:
    """전체와 `group` 값마다 지표를 냅니다.

    Args:
        judgments: 이번 안건마다 `key`, `group` 값, 계열별 `{"same": [...], "previous": ...}` 입니다.
            계열 답이 없으면(판정 실패) 애매로 셉니다.
        links: 제품이 낸 연결입니다. 이번 안건 key → 앞 안건 key 입니다.
    """
    buckets: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in judgments:
        buckets["전체"].append(row)
        buckets[str(row[group])].append(row)
    return {name: _metrics(rows, links) for name, rows in buckets.items()}


def _metrics(rows: Sequence[Mapping[str, Any]], links: Mapping[str, str]) -> dict[str, Any]:
    c: dict[str, int] = defaultdict(int)
    for row in rows:
        first, second = (row.get(judge) for judge in JUDGES)
        c["agendas"] += 1
        c["product_links"] += row["key"] in links
        if not first or not second or first["previous"] != second["previous"]:
            c["ambiguous"] += 1
            continue
        strict = set(first["same"]) & set(second["same"])
        lenient = set(first["same"]) | set(second["same"])
        gold = first["previous"]
        target = links.get(row["key"])
        c["gold_linked"] += gold is not None
        if target is not None:
            c["linked"] += 1
            c["stream_ok"] += target in strict
            c["stream_ok_lenient"] += target in lenient
            c["previous_ok"] += target == gold
        if gold is not None:
            c["recovered"] += target is not None and target in strict
    return dict(c) | {
        "ambiguous_rate": _rate(c["ambiguous"], c["agendas"]),
        "stream_accuracy": _rate(c["stream_ok"], c["linked"]),
        "stream_accuracy_lenient": _rate(c["stream_ok_lenient"], c["linked"]),
        "stream_recall": _rate(c["recovered"], c["gold_linked"]),
        "previous_accuracy": _rate(c["previous_ok"], c["linked"]),
    }


def _rate(hits: int, total: int) -> dict[str, Any]:
    low, high = wilson(hits, total)
    return {
        "hits": hits,
        "total": total,
        "value": hits / total if total else None,
        "ci": [low, high],
    }


def without_failed(
    judgments: Sequence[Mapping[str, Any]], errors: Sequence[Mapping[str, Any]]
) -> list[Mapping[str, Any]]:
    """연결 호출이 실패한 회의의 안건을 뺍니다. 실패를 미연결로 세면 회수가 제품 판단 실패처럼 내려갑니다."""
    failed = {e["meeting"] for e in errors}
    return [j for j in judgments if j["key"].rsplit("#", 1)[0] not in failed]

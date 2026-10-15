"""연결 호출에서 새 명제마다 관계 후보를 고릅니다. 운영 `relations/candidates.compose_candidates` 의 규칙을 옮긴 것입니다.

    가까운 범위(이번 확정 창에 함께 들어온 새 명제) 전부 + 그 밖에서 검색 상위 `RETRIEVED` 개,
    종류가 정의상 이어질 수 있는 것만, 새 명제당 `MAX_CANDIDATES` 개까지.

검색은 최근 순위와 표면(글자 두 개 묶음) 겹침 순위의 RRF 입니다. 운영 색인의 의미 축은 실험에 없습니다. 후보마다 들어온
까닭(`near`·`retrieved`)을 남겨, 놓친 관계가 탐색에서 빠졌는지 판단에서 빠졌는지 가릅니다.
"""

from collections.abc import Sequence
from typing import Any

from benchmarks.live_agenda.v2.prompts import RELATIONS

__all__ = ["MAX_CANDIDATES", "RETRIEVED", "coherent", "relation_candidates"]

MAX_CANDIDATES = 30
"""운영 `relations.yml` 의 `max_candidates` 와 같은 값입니다."""
RETRIEVED = 8
"""운영 `relations.yml` 의 `retrieval_candidates` 와 같은 값입니다."""
_RRF_K = 60


def relation_candidates(
    new: Sequence[Any], older: Sequence[Any], agenda_of: dict[str, int | None]
) -> dict[str, list[tuple[str, str]]]:
    """새 명제 id → [(후보 id, 까닭)]. `older` 는 이번 창 전에 생긴 명제, 시간순입니다.

    가까운 범위는 이번 창의 새 명제와, 진행 중 안건(가장 최근 명제가 속한 직전 확정 안건)의 소속 명제입니다.
    """
    running = next((agenda_of.get(o.id) for o in reversed(older) if agenda_of.get(o.id)), None)
    out: dict[str, list[tuple[str, str]]] = {}
    for item in new:
        own = (
            agenda_of.get(item.id) or running
        )  # 확정이 끝난 뒤면 그 요약의 안건, 아니면 진행 중 안건
        section = [o for o in older if own is not None and agenda_of.get(o.id) == own]
        near = [(o.id, "agenda") for o in reversed(section) if _linkable(item, o)]
        near += [(o.id, "near") for o in new if o.id != item.id and _linkable(item, o)]
        taken = {c for c, _ in near}
        pool = [o for o in older if o.id not in taken and _linkable(item, o)]
        recent = {o.id: r for r, o in enumerate(reversed(pool))}
        grams = _grams(item.content)
        surface = {
            o.id: r
            for r, o in enumerate(sorted(pool, key=lambda o: -len(grams & _grams(o.content))))
        }
        ranked = sorted(
            pool, key=lambda o: -(1 / (_RRF_K + recent[o.id]) + 1 / (_RRF_K + surface[o.id]))
        )
        retrieved = [(o.id, "retrieved") for o in ranked[:RETRIEVED]]
        out[item.id] = [*near[: MAX_CANDIDATES - len(retrieved)], *retrieved]
    return out


def coherent(item: Any, lines: Sequence[tuple[str, str]], floor: float) -> bool:
    """요약 본문이 인용한 발화 가운데 하나와 글자 두 개 묶음으로 `floor` 이상 겹치나입니다.

    인용이 틀린 요약(본문과 무관한 발화를 인용)은 관계를 판단할 근거가 없어 관계 후보에서 뺍니다.
    """
    body = _grams(item.content)
    if not body:
        return False
    return (
        max(
            (len(body & _grams(lines[k][1])) / len(body) for k in item.lines if k < len(lines)),
            default=0.0,
        )
        >= floor
    )


def _linkable(a: Any, b: Any) -> bool:
    """두 명제 사이에 어느 방향으로든 정의상 관계가 설 수 있나입니다."""
    for rule in RELATIONS.values():
        if rule.get("same_kind_only") and a.kind != b.kind:
            continue
        if (a.kind in rule["sources"] and b.kind in rule["targets"]) or (
            b.kind in rule["sources"] and a.kind in rule["targets"]
        ):
            return True
    return False


def _grams(text: str) -> set[str]:
    t = "".join(text.split())
    return {t[i : i + 2] for i in range(len(t) - 1)}

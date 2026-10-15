"""설계 v2 6·7절의 자입니다. 정답 합의, 소속·분할·병합, 시점별 띠, 관계, 이탈 알림을 셉니다. 모델은 부르지 않습니다."""

import random
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from benchmarks.live_agenda.assign import Item
from benchmarks.live_agenda.v2.gold import DRIFT, NONE, Ref
from benchmarks.live_agenda.v2.prompts import RELATIONS

__all__ = [
    "agreed_members",
    "agenda_recall",
    "bcubed",
    "bcubed_pr",
    "remention",
    "alert_items",
    "band",
    "band_scores",
    "candidate_pairs",
    "membership_scores",
    "prefix_gold",
]

GAP = 30
"""근거 사이가 이만큼 벌어지면 띠를 끊습니다(설계 6절 띠 표시 규칙)."""
NEAR = 10
NEAR_SAMPLE = 30
FAR_SAMPLE = 20
TOLERANCE = 5
REPEAT = 30
"""이만큼 안에 다시 울린 알림은 같은 이탈의 반복으로 셉니다(묶음 둘)."""


def align(a: Mapping[str, int | None], b: Mapping[str, int | None]) -> dict[int, int]:
    """b 의 안건을 a 의 안건에 일대일로 대응합니다. 겹치는 요약이 많은 쌍부터, 남은 것은 대응 없음."""
    overlap = Counter((b[p], a[p]) for p in a if p in b and a[p] is not None and b[p] is not None)
    out: dict[int, int] = {}
    used: set[int] = set()
    for (x, y), _ in overlap.most_common():
        if x not in out and y not in used:
            out[x] = y
            used.add(y)
    return out


def agreed_members(
    refs: Sequence[Ref | None], items: Sequence[Item]
) -> tuple[dict[str, int | None], set[str]]:
    """(정답 소속, 합의한 요약 id). 정답의 안건 번호는 나머지 표와 가장 많이 일치하는 Sonnet 표 기준입니다 — 첫 표가 튀면 그 표의 안건 전체가 불합의로 빠졌습니다(10-10 ES2008c 27개 중 10개만 남음).

    Sonnet 세 표는 첫 표에 일대일 대응한 뒤 두 표 이상 같으면 다수결, sol 표도 대응해 같으면 합의입니다. 대응이 안
    되는 안건(분할·병합이 갈림)의 요약은 불합의입니다. 주입한 다른 회의 조각의 요약은 정의상 안건 밖이고 합의로 봅니다.
    """
    sonnets = [r for r in refs[:3] if r is not None]
    sol = refs[3] if len(refs) > 3 else None
    if not sonnets or sol is None:
        return {}, set()
    sonnets.sort(key=lambda r: -sum(_agree(r.members, o.members) for o in [*sonnets, sol]))
    base = sonnets[0].members

    def mapped(r: Ref) -> dict[str, int | None]:
        m = align(base, r.members)
        return {p: (None if a is None else m.get(a, -1)) for p, a in r.members.items()}

    votes = [base, *(mapped(r) for r in sonnets[1:])]
    sol_m = mapped(sol)
    counts = Counter(a for r in [*sonnets[1:], sol] for a in _contested(base, r.members))
    contested = {
        a for a, n in counts.items() if n >= 2
    }  # 표 하나만 나누거나 합친 안건은 요약별 다수결에 맡김
    gold: dict[str, int | None] = {}
    agreed: set[str] = set()
    for it in items:
        if it.id.startswith("inj:"):
            gold[it.id] = None
            agreed.add(it.id)
            continue
        top, n = Counter(v.get(it.id) for v in votes).most_common(1)[0]
        if n >= 2 and top != -1 and top not in contested:
            gold[it.id] = top
            if sol_m.get(it.id) == top:
                agreed.add(it.id)
    return gold, agreed


def _agree(a: Mapping[str, int | None], b: Mapping[str, int | None]) -> int:
    """b 를 a 에 대응한 뒤 같은 안건에 둔 요약 수입니다. 기준 표로 가장 많이 동의받는 표를 고를 때 씁니다."""
    m = align(a, b)
    return sum(
        1 for p, x in a.items() if p in b and (None if b[p] is None else m.get(b[p], -1)) == x
    )


def _contested(base: Mapping[str, int | None], other: Mapping[str, int | None]) -> set[int]:
    """첫 표의 안건 중 다른 표가 둘 이상으로 나누거나 다른 안건과 합친 것입니다(각 조각 요약 2개 이상)."""
    split: dict[int, Counter[int]] = {}
    merge: dict[int, Counter[int]] = {}
    for p, a in base.items():
        b = other.get(p)
        if a is not None and b is not None:
            split.setdefault(a, Counter())[b] += 1
            merge.setdefault(b, Counter())[a] += 1
    out = {a for a, c in split.items() if sum(1 for v in c.values() if v >= 2) >= 2}
    for c in merge.values():
        parts = [a for a, v in c.items() if v >= 2]
        if len(parts) >= 2:
            out.update(parts)
    return out


def membership_scores(
    pred: Mapping[str, int | None],
    gold: Mapping[str, int | None],
    agreed: set[str],
    gold_agendas: int,
) -> dict[str, Any]:
    keys = [p for p in agreed if p in pred]
    m = align({p: gold[p] for p in keys}, {p: pred[p] for p in keys})
    hit = sum(1 for p in keys if (None if pred[p] is None else m.get(pred[p], -1)) == gold[p])
    by_gold: dict[int, Counter[int]] = {}
    by_pred: dict[int, Counter[int]] = {}
    for p in keys:
        if gold[p] is not None and pred[p] is not None:
            by_gold.setdefault(gold[p], Counter())[pred[p]] += 1
            by_pred.setdefault(pred[p], Counter())[gold[p]] += 1
    split = sum(1 for c in by_gold.values() if len(c) >= 2)
    merge = sum(1 for c in by_pred.values() if len(c) >= 2)  # 기준 합의와 달리 한 요약 조각도 오류
    used = {a for a in pred.values() if a is not None}
    attached = sum(1 for p in keys if pred[p] is not None)
    gold_attached = sum(1 for p in keys if gold[p] is not None)
    out_both = sum(1 for p in keys if pred[p] is None and gold[p] is None)
    return {
        "hit": hit,
        "n": len(keys),
        "agenda_ratio": len(used) / gold_agendas if gold_agendas else None,
        "split": split,
        "merge": merge,
        "attached": attached,
        "gold_attached": gold_attached,
        "outside_hit": out_both,
        "outside_pred": len(keys) - attached,
        "outside_gold": len(keys) - gold_attached,
    }


def band(members: Mapping[str, int], items: Mapping[str, Item], upto: int) -> list[int]:
    """줄마다 표시되는 안건(없으면 NONE)입니다. 근거 줄이 `upto` 미만인 요약만 씁니다."""
    labels = [NONE] * upto
    spots: dict[int, list[int]] = {}
    for p, a in members.items():
        if p in items:
            spots.setdefault(a, []).extend(x for x in items[p].lines if x < upto)
    for a, xs in spots.items():
        xs = sorted(set(xs))
        for x, y in zip(xs, xs[1:], strict=False):
            if y - x <= GAP:
                for i in range(x, y + 1):
                    labels[i] = a
        for x in xs:
            labels[x] = a
    return labels


def prefix_gold(pair: Sequence[Ref | None], upto: int) -> list[int | None]:
    """그 시점까지의 전사로 만든 두 계열 기준이 같은 줄만 정답(안건 번호는 Sonnet 기준), 갈리면 None."""
    s, o = pair
    if s is None or o is None:
        return [None] * upto
    m = _segment_align(s.labels[:upto], o.labels[:upto])
    out: list[int | None] = []
    for a, b in zip(s.labels[:upto], o.labels[:upto], strict=True):
        bb = m.get(b, -9) if b > 0 else b
        out.append(a if a == bb else None)
    return out


def _segment_align(a: Sequence[int], b: Sequence[int]) -> dict[int, int]:
    overlap = Counter((y, x) for x, y in zip(a, b, strict=True) if x > 0 and y > 0)
    out: dict[int, int] = {}
    used: set[int] = set()
    for (y, x), _ in overlap.most_common():
        if y not in out and x not in used:
            out[y] = x
            used.add(x)
    return out


def band_scores(pred: Sequence[int], gold: Sequence[int | None]) -> dict[str, int]:
    """도착한 줄만 비교합니다. 예측 안건 번호는 겹침으로 정답 번호에 일대일 대응합니다."""
    m = _segment_align([g if g is not None else NONE for g in gold], list(pred))
    should = shown = hit_r = hit_p = empty = 0
    for p, g in zip(pred, gold, strict=True):
        if g is None:
            continue
        pm = m.get(p, -9) if p > 0 else p
        empty += p <= 0
        if g > 0:
            should += 1
            hit_r += pm == g
        if p > 0:
            shown += 1
            hit_p += pm == g
    return {
        "should": should,
        "recall_hit": hit_r,
        "shown": shown,
        "precision_hit": hit_p,
        "empty": empty,
    }


def candidate_pairs(items: Sequence[Item], seed: str) -> list[tuple[str, str, str]]:
    """예측과 독립인 관계 후보 (출발, 종류, 도착). 순서상 가까운 쌍과 먼 쌍에서 고정 씨앗으로 뽑습니다.

    한 쌍에 허용되는 종류가 여럿이면 종류마다 따로 후보입니다(공존하는 관계를 각각 셉니다). 출발은 어느 쪽이든 정의에
    허용되면 됩니다.
    """
    order = sorted((i for i in items if not i.id.startswith("inj:")), key=lambda i: max(i.lines))
    near: list[tuple[str, str, str]] = []
    far: list[tuple[str, str, str]] = []
    for j, x in enumerate(order):
        for k, y in enumerate(order[:j]):
            bucket = near if j - k <= NEAR else far
            for name, r in RELATIONS.items():
                if r.get("same_kind_only") and x.kind != y.kind:
                    continue  # 정책상 설 수 없는 쌍은 재현 분모에 넣지 않습니다
                if x.kind in r["sources"] and y.kind in r["targets"]:
                    bucket.append((x.id, name, y.id))
                if y.kind in r["sources"] and x.kind in r["targets"]:
                    bucket.append((y.id, name, x.id))
    rng = random.Random(seed)  # noqa: S311 - 재현되는 표본
    return rng.sample(near, min(NEAR_SAMPLE, len(near))) + rng.sample(
        far, min(FAR_SAMPLE, len(far))
    )


def alert_items(
    alerts: Sequence[Any],
    batch_spans: Sequence[tuple[int, int]],
    spans: Sequence[Sequence[int]],
    ref_labels: Sequence[int],
) -> tuple[int, int, int, list[int]]:
    """(주입 구간을 잡은 수, 중복 알림 수, 대응 불확실 알림 수, 잡은 주입 구간마다 알림까지 걸린 묶음 수).

    정답 이탈 구간은 심은 주입 구간과 기준(Sonnet 첫 표)이 그은 이탈 구간입니다. 알림은 짚은 시작 줄이 구간 안이고
    **실제로 보낸 묶음이 구간이 끝나기 전에 시작했을 때만** 그 구간을 잡은 것입니다 — 이탈이 끝난 뒤에 확인된 D1
    알림은 재현에 세지 않습니다. 같은 구간에 대응한 두 번째 이후 알림은 중복, 어느 구간에도 대응하지 않는 알림은
    대응 불확실로 따로 셉니다(맞았는지는 판정자가 봄).
    """
    episodes = [tuple(sp) for sp in spans]
    start = None
    for i, x in enumerate([*ref_labels, 0]):
        if x == DRIFT and start is None:
            start = i
        elif x != DRIFT and start is not None:
            episodes.append((start, i))
            start = None
    first_batch: dict[int, int] = {}
    for a in alerts:
        for n, (s, e) in enumerate(spans):
            if s <= a.start < e and batch_spans[a.sent_batch][0] < e:
                opened = next(k for k, (bs, be) in enumerate(batch_spans) if bs <= s < be)
                first_batch[n] = min(first_batch.get(n, 10**9), a.sent_batch - opened)
    seen: set[int] = set()
    dup = loose = 0
    for a in sorted(alerts, key=lambda x: x.start):
        k = next((n for n, (s, e) in enumerate(episodes) if s - TOLERANCE <= a.start < e), None)
        if k is None:
            loose += 1
        elif k in seen:
            dup += 1
        else:
            seen.add(k)
    return len(first_batch), dup, loose, sorted(first_batch.values())


def first_display_delay(
    snapshots: Sequence[tuple[int, Any, float]],
    gold: Mapping[str, int | None],
    agreed: set[str],
    items: Mapping[str, Item],
    batch_index: Sequence[int],
    batch_seconds: float,
) -> list[float]:
    """정답 안건마다 첫 합의 요약이 도착한 때부터 그 요약이 어떤 안건에든 붙어 띠로 보인 때까지의 초입니다.

    토큰 묶음 하나를 `batch_seconds` 로 보고, 띠를 처음 그린 바퀴의 호출 시간을 더합니다. 끝까지 안 붙으면 회의
    끝까지로 셉니다(가장 나쁜 값)."""
    out = []
    first: dict[int, str] = {}
    for p in sorted(
        (p for p in agreed if gold.get(p) is not None and p in items),
        key=lambda p: max(items[p].lines),
    ):
        first.setdefault(gold[p], p)  # type: ignore[arg-type]
    last = batch_index[-1] + 1 if batch_index else 0
    for p in first.values():
        arrived = batch_index[max(items[p].lines)]
        hit = next(
            ((batch_index[upto], sec) for upto, st, sec in snapshots if p in st.members),
            (last, 0.0),
        )
        out.append(max(0, hit[0] - arrived) * batch_seconds + hit[1])
    return out


def remention(
    gold: Mapping[str, int | None],
    agreed: set[str],
    items: Mapping[str, Item],
    members_at: Any,
) -> dict[str, int]:
    """다시 꺼낸 안건을 앞 띠에 다시 이었는지 셉니다.

    재언급은 정답 안건의 합의 요약 p 가 다른 안건 요약 뒤에 나오고, 같은 정답 안건의 앞선 합의 요약 q 와 `GAP` 줄
    넘게 떨어진 경우입니다. `members_at(p)` 는 p 를 처음 판단한 시점의 소속(실시간) 또는 최종 소속(회의 뒤)입니다.
    p 와 q 가 그 시점에 같은 예측 안건이면 이음, p 가 다른 안건에 붙으면 갈라짐, 안 붙으면 놓침입니다.
    """
    order = sorted(
        (x for x in agreed if gold.get(x) is not None and x in items),
        key=lambda x: max(items[x].lines),
    )
    out = {"returns": 0, "joined": 0, "split": 0, "missed": 0}
    last: dict[int, str] = {}
    prev_agenda: int | None = None
    for x in order:
        a = gold[x]
        q = last.get(a)  # type: ignore[arg-type]
        if q is not None and prev_agenda != a and max(items[x].lines) - max(items[q].lines) > GAP:
            m = members_at(x)
            out["returns"] += 1
            px, pq = m.get(x), m.get(q)
            if px is None:
                out["missed"] += 1
            elif px == pq:
                out["joined"] += 1
            else:
                out["split"] += 1
        last[a] = x  # type: ignore[index]
        prev_agenda = a
    return out


def bcubed(pred: Mapping[str, int | None], gold: Mapping[str, int | None]) -> float:
    """B-cubed F1 입니다. 요약마다 같은 안건에 함께 든 요약 집합을 맞대므로 안건 번호를 대응하지 않고, 안건 크기가
    갈려도 망가지지 않습니다. 안건 밖 요약은 저마다 혼자인 묶음으로 봅니다."""
    keys = [p for p in gold if p in pred]
    if not keys:
        return float("nan")

    def groups(m: Mapping[str, int | None]) -> dict[str, frozenset[str]]:
        by: dict[int, set[str]] = {}
        for p in keys:
            if m[p] is not None:
                by.setdefault(m[p], set()).add(p)  # type: ignore[arg-type]
        return {p: frozenset(by[m[p]]) if m[p] is not None else frozenset({p}) for p in keys}  # type: ignore[index]

    prec, rec = bcubed_pr(pred, gold)
    return 2 * prec * rec / (prec + rec) if prec + rec else 0.0


def bcubed_pr(
    pred: Mapping[str, int | None], gold: Mapping[str, int | None]
) -> tuple[float, float]:
    """B-cubed 의 (정밀, 재현)입니다. 재현은 정답에서 함께 묶인 요약을 예측도 함께 묶은 정도입니다."""
    keys = [p for p in gold if p in pred]
    if not keys:
        return float("nan"), float("nan")

    def groups(m: Mapping[str, int | None]) -> dict[str, frozenset[str]]:
        by: dict[int, set[str]] = {}
        for p in keys:
            if m[p] is not None:
                by.setdefault(m[p], set()).add(p)  # type: ignore[arg-type]
        return {p: frozenset(by[m[p]]) if m[p] is not None else frozenset({p}) for p in keys}  # type: ignore[index]

    gp, gg = groups(pred), groups(gold)
    prec = sum(len(gp[p] & gg[p]) / len(gp[p]) for p in keys) / len(keys)
    rec = sum(len(gp[p] & gg[p]) / len(gg[p]) for p in keys) / len(keys)
    return prec, rec


AGENDA_MATCH = 0.5
"""정답 안건을 예측 안건이 찾았다고 보는 소속 겹침(Jaccard)입니다."""


def agenda_recall(
    pred: Mapping[str, int | None], gold: Mapping[str, int | None]
) -> tuple[int, int]:
    """(찾은 정답 안건 수, 정답 안건 수). 정답 안건마다 소속 겹침이 가장 큰 예측 안건이 문턱을 넘으면 찾은 것입니다."""
    keys = [p for p in gold if p in pred]

    def sets(m: Mapping[str, int | None]) -> dict[int, set[str]]:
        return {a: {p for p in keys if m[p] == a} for a in {m[p] for p in keys} if a is not None}

    gs, ps = sets(gold), sets(pred)
    found = sum(
        1
        for g in gs.values()
        if max((len(g & q) / len(g | q) for q in ps.values()), default=0.0) >= AGENDA_MATCH
    )
    return found, len(gs)

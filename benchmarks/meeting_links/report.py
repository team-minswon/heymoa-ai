"""회차 하나의 지표와 teacher·student 가 갈린 사례를 정리합니다.

지표는 루브릭 목표치(10-06 사용자 확정)에 맞춥니다: 충돌·해결·승계 틀림 ≤ 10%, 잡음 ≤ 20%, 회의당 호출 ≤ 15.
"""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from statistics import mean
from typing import Any

__all__ = ["summarize"]

_STRONG = {"대체", "취소", "충돌", "완료", "해결", "승계"}
_CONFLICT = {"대체", "취소", "충돌"}
_INJ = "INJ-"
_USEFUL = {"꼭 봐야 함", "쓸모 있는 맥락"}
_TARGET_WRONG = 0.05
"""10-06 사용자 지시로 10% → 5% 미만입니다."""
_TARGET_NOISE = 0.20
_TARGET_CALLS = 15
_EXAMPLES = 40


def summarize(
    links: Sequence[Mapping[str, Any]],
    calls: Mapping[str, list[int]],
    elapsed: float,
    injected: Sequence[Mapping[str, Any]] = (),
    agenda: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    summary: dict[str, Any] = {"elapsed_min": round(elapsed / 60, 1)}
    for role in ("student", "teacher"):
        mine = [r for r in links if r["role"] == role and not r["proposal"].startswith(_INJ)]
        summary[role] = _metrics(mine, calls.get(role, []))
        summary[role].update(_injection([r for r in links if r["role"] == role], injected))
        summary[role].update(_agenda([a for a in agenda if a["role"] == role]))
        summary[role]["by_link_type"] = _by_link_type(
            mine,
            [r for r in links if r["role"] == role],
            injected,
            [a for a in agenda if a["role"] == role],
        )
        sources = sorted({r.get("source", "?") for r in mine})
        summary[role]["by_source"] = {
            source: {
                **_metrics(
                    [r for r in mine if r.get("source", "?") == source], calls.get(role, [])
                ),
                **_injection(
                    [r for r in links if r["role"] == role and r.get("source", "?") == source],
                    [c for c in injected if c.get("source", source) == source],
                ),
            }
            for source in sources
        }
    md = ["# 회차 요약", "", f"걸린 시간 {summary['elapsed_min']}분", ""]
    md += ["| 지표 | student | teacher | 목표 |", "|---|---|---|---|"]
    for name, goal in (
        ("strong_wrong_rate", f"< {_TARGET_WRONG:.0%}"),
        ("conflict_wrong_rate", f"< {_TARGET_WRONG:.0%}"),
        ("decision_conflict_wrong_rate", f"< {_TARGET_WRONG:.0%}"),
        ("task_fate_wrong_rate", f"< {_TARGET_WRONG:.0%}"),
        ("inject_recall", "≥ 90%"),
        ("inject_recall_any_fate", ""),
        ("inject_false_positive", "0"),
        ("agenda_links", ""),
        ("agenda_wrong_rate", f"< {_TARGET_WRONG:.0%}"),
        ("agenda_noise_rate", f"≤ {_TARGET_NOISE:.0%}"),
        ("noise_rate", f"≤ {_TARGET_NOISE:.0%}"),
        ("kept", ""),
        ("strong_kept", ""),
        ("useful_kept", ""),
        ("false_drop", "낮을수록"),
        ("max_calls", f"≤ {_TARGET_CALLS}"),
        ("ungraded", "0"),
    ):
        md.append(f"| {name} | {summary['student'][name]} | {summary['teacher'][name]} | {goal} |")
    md += ["", "## 관계별 (student kept 등급)", ""]
    for fate, counter in sorted(summary["student"]["by_fate"].items()):
        md.append(f"- {fate}: {dict(counter)}")
    md += ["", "## teacher·student 가 갈린 사례", ""]
    patterns, examples = _disagreements(links)
    md += [f"- {k}: {v}" for k, v in patterns.most_common()]
    md += ["", "### 예시", ""] + examples
    summary["patterns"] = dict(patterns)
    return {"summary": summary, "markdown": "\n".join(md)}


def _metrics(rows: Sequence[Mapping[str, Any]], calls: list[int]) -> dict[str, Any]:
    kept = [r for r in rows if r["kept"]]
    graded = [r for r in kept if "grade" in r]
    strong = [r for r in graded if r["fate"] in _STRONG]
    dropped = [r for r in rows if not r["kept"] and "grade" in r]
    by_fate: dict[str, Counter[str]] = defaultdict(Counter)
    for r in graded:
        by_fate[r["fate"]][r["grade"]] += 1
    return {
        "hypotheses": len(rows),
        "kept": len(kept),
        "strong_kept": len(strong),
        "strong_wrong_rate": _rate(sum(r["grade"] == "틀림" for r in strong), len(strong)),
        "decision_conflict_wrong_rate": _rate(
            sum(
                r["grade"] == "틀림"
                for r in strong
                if r["fate"] in _CONFLICT and r["past_kind"] == "DECISION"
            ),
            sum(r["fate"] in _CONFLICT and r["past_kind"] == "DECISION" for r in strong),
        ),
        "task_fate_wrong_rate": _rate(
            sum(
                r["grade"] == "틀림"
                for r in strong
                if r["fate"] in {"취소", "완료"} and r["past_kind"] == "ACTION_ITEM"
            ),
            sum(r["fate"] in {"취소", "완료"} and r["past_kind"] == "ACTION_ITEM" for r in strong),
        ),
        "conflict_wrong_rate": _rate(
            sum(r["grade"] == "틀림" for r in strong if r["fate"] in _CONFLICT),
            sum(r["fate"] in _CONFLICT for r in strong),
        ),
        "noise_rate": _rate(sum(r["grade"] == "잡음" for r in graded), len(graded)),
        "useful_kept": sum(r["grade"] in _USEFUL for r in graded),
        "false_drop": f"{sum(r['grade'] in _USEFUL for r in dropped)}/{len(dropped)}",
        "max_calls": max(calls) if calls else None,
        "mean_calls": round(mean(calls), 1) if calls else None,
        "ungraded": len(kept) - len(graded),
        "by_fate": {k: dict(v) for k, v in by_fate.items()},
    }


def _rate(numerator: int, denominator: int) -> str:
    return f"{numerator}/{denominator} ({numerator / denominator:.0%})" if denominator else "0/0"


def _disagreements(links: Sequence[Mapping[str, Any]]) -> tuple[Counter[str], list[str]]:
    """명제마다 두 역할이 낸(kept) 연결을 맞대 갈린 모양을 셉니다."""
    by_prop: dict[str, dict[str, list[Mapping[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for r in links:
        if r["kept"]:
            by_prop[f"{r['meeting']}|{r['proposal']}"][r["role"]].append(r)
    patterns: Counter[str] = Counter()
    examples: list[str] = []
    for roles in by_prop.values():
        s = {(r["past"], r["fate"]): r for r in roles.get("student", [])}
        t = {(r["past"], r["fate"]): r for r in roles.get("teacher", [])}
        if s.keys() == t.keys():
            continue
        for key in s.keys() - t.keys():
            r = s[key]
            label = f"student 만 냄 · {r['fate']} · {r.get('grade', '미채점')}"
            patterns[label] += 1
            _example(examples, label, r)
        for key in t.keys() - s.keys():
            r = t[key]
            label = f"teacher 만 냄 · {r['fate']} · {r.get('grade', '미채점')}"
            patterns[label] += 1
            _example(examples, label, r)
    return patterns, examples


def _example(examples: list[str], label: str, r: Mapping[str, Any]) -> None:
    if len(examples) >= _EXAMPLES * 4:
        return
    examples += [
        f"**{label}** — 맞는 관계 `{r.get('correct', '?')}`: {r.get('reason', '')}",
        f"  - 이번: ({r['kind']}) {r['text']}",
        f"  - 지난: ({r['past_kind']}, {r['past_date']}) {r['past_text']}",
        f"  - 검증 답: {r['answers']}",
    ]


def _injection(
    rows: Sequence[Mapping[str, Any]], injected: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """정답이 있는 표본입니다. 심은 관계를 같은 지난 항목·같은 관계로 냈는지(엄격) 셉니다.

    낸 연결의 오류율만 보면 연결을 덜 낼수록 좋아 보입니다. 이 재현율이 그 쏠림을 막습니다.
    """
    kept = {(r["proposal"], r["past"], r["fate"]) for r in rows if r["kept"]}
    kept_any = {(r["proposal"], r["past"]) for r in rows if r["kept"]}
    real = [c for c in injected if c["fate"] != "무관"]
    decoys = [c for c in injected if c["fate"] == "무관"]
    hit = [c for c in real if (c["id"], c["target"], c["fate"]) in kept]
    loose = [c for c in real if (c["id"], c["target"]) in kept_any]
    missed: dict[str, int] = defaultdict(int)
    for c in real:
        if c not in hit:
            missed[c["fate"]] += 1
    return {
        "inject_recall": _rate(len(hit), len(real)),
        "inject_recall_any_fate": _rate(len(loose), len(real)),
        "inject_false_positive": f"{sum((c['id'], c['decoy']) in kept_any for c in decoys)}/{len(decoys)}",
        "inject_missed_by_fate": dict(missed),
    }


def _agenda(pairs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    graded = [p for p in pairs if "grade" in p]
    return {
        "agenda_links": len(pairs),
        "agenda_wrong_rate": _rate(sum(p["grade"] == "틀림" for p in graded), len(graded)),
        "agenda_noise_rate": _rate(sum(p["grade"] == "잡음" for p in graded), len(graded)),
    }


_LINK_TYPES = {
    "decision": ("결정사항 연결", {"DECISION"}),
    "todo": ("할 일 연결", {"ACTION_ITEM"}),
    "all": ("회의 간 연결(전체)", {"DECISION", "ACTION_ITEM", "QUESTION", "ISSUE"}),
}


def _by_link_type(
    rows: Sequence[Mapping[str, Any]],
    with_injected: Sequence[Mapping[str, Any]],
    injected: Sequence[Mapping[str, Any]],
    agenda: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """핵심 넷(결정사항·할 일·회의 간·요약 간 연결)을 따로 셉니다. 비율마다 분모와 95% 상한을 붙입니다."""
    kinds_of = {c["target"]: None for c in injected}
    out: dict[str, Any] = {}
    for key, (label, past_kinds) in _LINK_TYPES.items():
        graded = [r for r in rows if r["kept"] and "grade" in r and r["past_kind"] in past_kinds]
        wrong = sum(r["grade"] == "틀림" for r in graded)
        noise = sum(r["grade"] == "잡음" for r in graded)
        real = [
            c
            for c in injected
            if c["fate"] != "무관" and _past_kind(c, with_injected) in past_kinds
        ]
        kept = {(r["proposal"], r["past"]) for r in with_injected if r["kept"]}
        hit = sum((c["id"], c["target"]) in kept for c in real)
        wrong_pair = sum(r["grade"] == "틀림" and r.get("same_work") == "아니오" for r in graded)
        wrong_label = sum(r["grade"] == "틀림" and r.get("same_work") == "예" for r in graded)
        wrong_c3 = sum(wrong3(r) for r in graded if "correct" in r)
        out[key] = {
            "label": label,
            "wrong": _ci(wrong, len(graded)),
            "wrong_pair": _ci(wrong_pair, len(graded)),
            "wrong_label": _ci(wrong_label, len(graded)),
            "wrong3": _ci(wrong_c3, len(graded)),
            "noise": _ci(noise, len(graded)),
            "useful": sum(r["grade"] in _USEFUL for r in graded),
            "inject_recall": _ci(hit, len(real)),
        }
    graded = [a for a in agenda if "grade" in a]
    out["agenda"] = {
        "label": "요약(안건) 간 연결",
        "wrong": _ci(sum(a["grade"] == "틀림" for a in graded), len(graded)),
        "noise": _ci(sum(a["grade"] == "잡음" for a in graded), len(graded)),
        "useful": sum(a["grade"] in _USEFUL for a in graded),
    }
    del kinds_of
    return out


def _past_kind(case: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> str:
    """주입의 대상 종류입니다. 주입 계획(inject._PLAN)과 같습니다."""
    return {
        "대체": "DECISION",
        "취소": "DECISION",
        "완료": "ACTION_ITEM",
        "해결": "QUESTION",
        "승계": "ISSUE",
    }.get(case["fate"], "")


def _ci(part: int, whole: int) -> str:
    """윌슨 95% 상한을 함께 적습니다. 분모가 작으면 상한이 크게 나와 판정할 수 없음이 드러납니다."""
    if not whole:
        return "0/0"
    z, p = 1.96, part / whole
    upper = (p + z * z / (2 * whole) + z * ((p * (1 - p) + z * z / (4 * whole)) / whole) ** 0.5) / (
        1 + z * z / whole
    )
    return f"{part}/{whole} ({p:.0%}, 상한 {upper:.0%})"


_CLASS3 = {
    "해결": "닫음",
    "완료": "닫음",
    "대체": "바꿈",
    "취소": "바꿈",
    "충돌": "바꿈",
    "승계": "이어짐",
    "의존": "이어짐",
    "보강": "이어짐",
    "재언급": "이어짐",
}
"""사용자에게 보이는 3분류입니다(10-07 사용자 결정). 안쪽은 8종을 두되 목표와 판정은 이 분류로 봅니다."""


def wrong3(row: Mapping[str, Any]) -> bool:
    """3분류로 본 틀림: 같은 일이 아니거나, 맞는 관계의 분류가 낸 관계의 분류와 다릅니다."""
    if row.get("same_work") == "아니오" or row.get("correct") == "연결 없음":
        return True
    correct = row.get("correct")
    if not correct:
        return False
    return _CLASS3.get(correct) != _CLASS3.get(row["fate"])

"""후보 계열을 기준선과 맞대 미리 고정한 판정 기준(reviews/v31-design.md)대로 한 장의 표를 냅니다.

    uv run python -m benchmarks.meeting_links.verdict <기준 태그> <후보 태그> [--holdout]

자는 셋입니다. ① 주입 정답(판정자와 무관) ② 판정자 등급(지금 links.jsonl) ③ 호출 계측(traces.jsonl).
모두 고유 연결 단위로 세고, 대조군 묶음·중복 주입·holdout 은 기본으로 뺍니다. R3(진행 보고의 바꿈 버림)는
코드 관문이라 두 계열 모두에 똑같이 덧씌운 값도 함께 냅니다.
"""

import argparse
import json
import statistics
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from benchmarks.meeting_links.data import EXPERIMENT_HOME

_CLASS = {"완료": "닫음", "해결": "닫음", "대체": "바꿈", "취소": "바꿈", "충돌": "바꿈"}


_SHOWN_WEAK = {"승계", "보강"}
"""항목 화면에 내는 약한 관계입니다(10-10). 의존은 안건 단위 연결로만, 재언급은 화면에 내지 않습니다."""


def _cls(fate: str) -> str:
    return _CLASS.get(fate, "이어짐")


def _r3(row: dict[str, Any]) -> bool:
    return not (_cls(row["fate"]) == "바꿈" and row["kind"] == "STATUS_REPORT")


def _wrong(row: dict[str, Any]) -> bool:
    if row.get("same_work") == "아니오" or row.get("correct") == "연결 없음":
        return True
    return _cls(row.get("correct", "")) != _cls(row["fate"])


def _excluded() -> tuple[set[str], set[str], set[str]]:
    holdout = set(json.loads((EXPERIMENT_HOME / "holdout-ops.json").read_text())["meetings"])
    negative = set(json.loads((EXPERIMENT_HOME / "negative-series.json").read_text())["meetings"])
    dup = set(json.loads((EXPERIMENT_HOME / "injections-v2" / "duplicates.json").read_text()))
    return holdout, negative, dup


def _runs(tag: str) -> list[Path]:
    return [
        r
        for r in sorted(
            [*(EXPERIMENT_HOME / "runs").glob(f"*-{tag}-r*")]
            or [*(EXPERIMENT_HOME / "runs").glob(f"*-{tag}")]
        )
        if (r / "links.jsonl").exists()
    ]


def _meetings(tag: str) -> set[str]:
    """그 계열이 돈 회의입니다. 작은 회차와 맞댈 때 공통 회의만 세려고 씁니다."""
    return {
        json.loads(line)["meeting"]
        for run in _runs(tag)
        for line in (run / "links.jsonl").read_text().splitlines()
    }


def _family(tag: str, holdout_only: bool, only: set[str], role: str = "student") -> dict[str, Any]:
    holdout, negative, dup = _excluded()
    keep: Callable[[str], bool] = (
        (lambda m: m in holdout) if holdout_only else (lambda m: m not in holdout)
    )
    strong: dict[tuple[str, str], dict[str, Any]] = {}
    weak: dict[tuple[str, str], dict[str, Any]] = {}
    inj: Counter[tuple[str, str, str]] = Counter()
    traces: list[dict[str, Any]] = []
    for run in _runs(tag):
        cases = (
            {c["id"]: c for c in map(json.loads, (run / "injected.jsonl").read_text().splitlines())}
            if (run / "injected.jsonl").exists()
            else {}
        )
        best: dict[str, str] = {}
        for row in map(json.loads, (run / "links.jsonl").read_text().splitlines()):
            if (
                row.get("role") != role
                or "error" in row
                or row["meeting"] in negative
                or not keep(row["meeting"])
            ):
                continue
            if row["meeting"] not in only:
                continue
            case = cases.get(row["proposal"])
            if case:
                if row["kept"] and row["past"] == case["target"]:
                    best[case["id"]] = row["fate"]
                continue
            if row["kept"] and "grade" in row:
                (strong if row["fate"] in _CLASS else weak)[(row["source"], row["key"])] = row
        for cid, case in cases.items():
            if (
                cid in dup
                or case["meeting"] in negative
                or not keep(case["meeting"])
                or case["fate"] == "무관"
                or case["meeting"] not in only
            ):
                continue
            got = best.get(cid)
            keys = [(case["source"], "강" if _cls(case["fate"]) != "이어짐" else "약")]
            if _cls(case["fate"]) == "바꿈":
                keys.append((case["source"], "충돌"))
            for key in keys:
                inj[key + ("n",)] += 1
                inj[key + ("miss",)] += got is None
                inj[key + ("cls",)] += got is not None and _cls(got) != _cls(case["fate"])
        if (run / "traces.jsonl").exists():
            traces += [
                t
                for t in map(json.loads, (run / "traces.jsonl").read_text().splitlines())
                if t["role"] == "student"
            ]
    return {"strong": strong, "weak": weak, "inj": inj, "traces": traces, "runs": len(_runs(tag))}


def _rate(part: int, whole: int) -> str:
    return f"{part}/{whole} ({part / whole:.0%})" if whole else "-"


def _costs(traces: list[dict[str, Any]]) -> str:
    if not traces:
        return "계측 없음"
    calls = [len(t["calls"]) for t in traces]
    critical = []
    chars = []
    for t in traces:
        by_step: dict[str, list[float]] = {}
        for c in t["calls"]:
            by_step.setdefault(c["step"], []).append(c["seconds"])
        critical.append(sum(max(v) for v in by_step.values()))
        chars.append(sum(c["input_chars"] + c["output_chars"] for c in t["calls"]))
    q = statistics.quantiles(critical, n=20) if len(critical) > 1 else critical * 19
    return (
        f"회의당 호출 평균 {statistics.mean(calls):.1f}·최대 {max(calls)} · 임계 경로(단계별 병렬 최댓값의 합) "
        f"중앙 {statistics.median(critical):.0f}s·p95 {q[-1]:.0f}s · 입출력 글자 중앙 {statistics.median(chars):,.0f}"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("base")
    parser.add_argument("candidate")
    parser.add_argument("--holdout", action="store_true")
    args = parser.parse_args()
    only = _meetings(args.base) & _meetings(args.candidate)
    fams = {name: _family(name, args.holdout, only) for name in (args.base, args.candidate)}
    fams[f"{args.base} teacher"] = _family(args.base, args.holdout, only, role="teacher")
    print(f"# {args.candidate} vs {args.base}{' · holdout' if args.holdout else ''}\n")
    print("| 자 | 원천 | " + " | ".join(f"{n} ({f['runs']}회차)" for n, f in fams.items()) + " |")
    print("|---|---|" + "---|" * len(fams))
    for src in ("ops", "ami"):
        for label, pick in (
            ("강한 관계 3분류 틀림(고유)", "strong"),
            ("약한 관계 3분류 틀림(고유)", "weak"),
        ):
            cells = []
            for f in fams.values():
                rows = [r for (s, _), r in f[pick].items() if s == src]
                cells.append(_rate(sum(map(_wrong, rows)), len(rows)))
            print(f"| {label} | {src} | " + " | ".join(cells) + " |")
        cells = []
        for f in fams.values():
            rows = [r for (s, _), r in f["weak"].items() if s == src and r["fate"] in _SHOWN_WEAK]
            cells.append(_rate(sum(map(_wrong, rows)), len(rows)))
        print(f"| 항목에 내는 약한 관계(승계·보강) 틀림 | {src} | " + " | ".join(cells) + " |")
        cells = []
        for f in fams.values():
            rows = [
                r for (s, _), r in f["strong"].items() if s == src and _cls(r["fate"]) == "바꿈"
            ]
            cells.append(_rate(sum(map(_wrong, rows)), len(rows)))
        print(f"| 결정·할 일 충돌(바꿈) 틀림 | {src} | " + " | ".join(cells) + " |")
        cells = []
        for f in fams.values():
            rows = [r for (s, _), r in f["strong"].items() if s == src and _r3(r)]
            cells.append(_rate(sum(map(_wrong, rows)), len(rows)))
        print(f"| 강한 관계 틀림 + R3 | {src} | " + " | ".join(cells) + " |")
        for st in ("강", "약", "충돌"):
            cells = []
            for f in fams.values():
                n = f["inj"][(src, st, "n")]
                m, c = f["inj"][(src, st, "miss")], f["inj"][(src, st, "cls")]
                cells.append(f"놓침 {_rate(m, n)} · 갈래 틀림 {_rate(c, n)}")
            print(f"| 주입 정답 {st}한 관계 | {src} | " + " | ".join(cells) + " |")
    print("\n" + "\n".join(f"- {n}: {_costs(f['traces'])}" for n, f in fams.items()))


if __name__ == "__main__":
    main()

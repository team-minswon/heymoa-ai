"""관계 간선 평가기 명령입니다. 유효성 검사를 먼저 통과해야 문턱 표를 냅니다.

    python -m benchmarks.grading.edges validate --trace 회차.jsonl --out 폴더
    python -m benchmarks.grading.edges thresholds --trace 회차.jsonl --out 폴더

회차 파일은 관계 판정 점수를 남긴 재생 흔적입니다(`g8trace.asked[].scores`). 등급은
`폴더/grades.jsonl` 에 쌓여 두 명령과 다시 돌린 실행이 나눠 씁니다.
"""

import argparse
import asyncio
import json
import sys
from collections.abc import Iterable, Mapping
from dataclasses import asdict
from functools import partial
from pathlib import Path

from benchmarks.grading.edges.edges import Edge, adopt, read_candidates
from benchmarks.grading.edges.grading import (
    GradeStore,
    grade_all,
    render_edge_system,
    to_subject,
)
from benchmarks.grading.edges.injections import inject
from benchmarks.grading.edges.summary import tally, validity
from benchmarks.grading.models.codex import CodexJudge, run_codex
from benchmarks.grading.models.judge import Grader
from benchmarks.grading.models.rubric import load_rubric, load_scale
from heymoa.application.policies.relations import RelationPolicy
from heymoa.infrastructure.policies.loading import load_policies

_VALIDITY = "validity.json"


def main(argv: list[str] | None = None) -> int:
    """0 은 통과, 1 은 유효성 검사 실패, 2 는 유효성 검사를 안 거쳤거나 입력이 없습니다."""
    args = _parser().parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    policy = load_policies().relations
    candidates = tuple(
        edge
        for path in args.trace
        for line in path.read_text("utf-8").splitlines()
        for edge in read_candidates(json.loads(line))
    )
    if not candidates:
        print("점수가 남은 관계 후보가 없습니다. 흔적 감싸기가 점수를 남겼는지 보세요.")
        return 2
    grader = CodexJudge(
        partial(run_codex, model=args.model, effort=args.effort, timeout_seconds=args.timeout),
        render_edge_system(load_rubric("live-relation"), load_scale()),
    )
    command = _validate if args.command == "validate" else _thresholds
    return asyncio.run(command(args, policy, candidates, grader))


async def _validate(
    args: argparse.Namespace, policy: RelationPolicy, candidates: tuple[Edge, ...], grader: Grader
) -> int:
    originals = adopt(candidates, policy.judge_threshold, _limits(policy))
    variants = [v for edge in originals for v in inject(edge, candidates, policy.relations)]
    subjects = {e.key: to_subject(e.key, e, policy.relations) for e in originals} | {
        v.key: to_subject(v.key, v.edge, policy.relations) for v in variants
    }
    store = GradeStore(args.out / "grades.jsonl")
    failed = await grade_all(grader, subjects, store, concurrency=args.concurrency)
    grades = store.grades()
    pairs = [
        (v.injection, grades[v.original.key], grades[v.key])
        for v in variants
        if v.original.key in grades and v.key in grades
    ]
    rows = validity(pairs, min_lower_share=args.min_lower_share, min_drop=args.min_drop)
    passed = bool(rows) and all(row.passed for row in rows)
    report = {
        "passed": passed,
        "originals": len(originals),
        "variants": len(variants),
        "failed": failed,
        "rows": [asdict(row) for row in rows],
    }
    (args.out / _VALIDITY).write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if passed else 1


async def _thresholds(
    args: argparse.Namespace, policy: RelationPolicy, candidates: tuple[Edge, ...], grader: Grader
) -> int:
    checked = args.out / _VALIDITY
    if not checked.exists() or not json.loads(checked.read_text("utf-8"))["passed"]:
        print(
            "유효성 검사를 통과하지 않은 판정자로는 문턱 표를 내지 않습니다. validate 를 먼저 돌리세요."
        )
        return 2
    settings = {"yml": _limits(policy)} | {
        str(cap): dict.fromkeys(policy.relations, cap) for cap in args.caps
    }
    widest = {name: max(limits[name] for limits in settings.values()) for name in policy.relations}
    union = adopt(candidates, min(args.thresholds), widest)
    store = GradeStore(args.out / "grades.jsonl")
    subjects = {e.key: to_subject(e.key, e, policy.relations) for e in union}
    failed = await grade_all(grader, subjects, store, concurrency=args.concurrency)
    grades = store.grades()
    print(f"합집합 {len(union)}개 · 판정 실패 {len(failed)}개")
    print("| 문턱 | 채택 수 | 채택 | 맞음(4~5) | 틀림(1~2) | 경계(3) | 결측 | 정밀도 |")
    print("|---|---|---|---|---|---|---|---|")
    for threshold in args.thresholds:
        for name, limits in settings.items():
            counts = tally((e.key for e in adopt(candidates, threshold, limits)), grades)
            precision = "-" if counts.precision is None else f"{counts.precision:.2f}"
            print(
                f"| {threshold} | {name} | {counts.adopted} | {counts.correct} | {counts.wrong} "
                f"| {counts.boundary} | {counts.missing} | {precision} |"
            )
    _write_review(args.out / "review.jsonl", union, store.records())
    return 0


def _write_review(
    path: Path, edges: Iterable[Edge], records: Mapping[str, dict[str, object]]
) -> None:
    """경계 등급(3) 간선을 사람 검토 목록으로 씁니다."""
    with path.open("w", encoding="utf-8") as file:
        for edge in edges:
            record = records.get(edge.key)
            if record is None or record["grade"] != 3:
                continue
            row = {**asdict(edge), "key": edge.key, **record}
            file.write(json.dumps(row, ensure_ascii=False) + "\n")


def _limits(policy: RelationPolicy) -> dict[str, int]:
    return {name: rule.max_targets for name, rule in policy.relations.items()}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m benchmarks.grading.edges", description=__doc__)
    parser.add_argument("command", choices=("validate", "thresholds"))
    parser.add_argument("--trace", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", default="gpt-5.6-luna", help="codex exec 의 모델입니다")
    parser.add_argument("--effort", default="low", help="codex 의 추론 강도입니다")
    parser.add_argument("--timeout", type=float, default=180.0, help="호출 하나의 초 상한입니다")
    parser.add_argument("--concurrency", type=int, default=3, help="동시에 띄우는 codex 수입니다")
    parser.add_argument("--min-lower-share", type=float, default=0.7)
    parser.add_argument("--min-drop", type=float, default=1.0)
    parser.add_argument("--thresholds", type=float, nargs="+", default=[0.2, 0.3, 0.4, 0.5, 0.6])
    parser.add_argument("--caps", type=int, nargs="+", default=[1, 2])
    return parser


if __name__ == "__main__":
    sys.exit(main())

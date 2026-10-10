"""반복 실험의 작업 큐·상태·판정입니다. 루프 한 바퀴가 같은 명령 몇 개로 끝나게 합니다.

    uv run python -m benchmarks.meeting_links.loop status
    uv run python -m benchmarks.meeting_links.loop enqueue -- run --tag base-r2 --split tune --inject
    uv run python -m benchmarks.meeting_links.loop next          # 큐 맨 앞 하나를 돌림(잠금)
    uv run python -m benchmarks.meeting_links.loop compare base cand-a

Codex 작업은 동시에 하나만 돕니다(앱 서버 메모리). 잠금 파일이 그 규칙을 지킵니다.
"""

import argparse
import json
import math
import os
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from benchmarks.meeting_links.data import EXPERIMENT_HOME

_LANES = ("links", "summary", "data")
"""기본 줄입니다. 다른 이름도 쓸 수 있고 status 는 큐 파일이 있는 줄을 모두 보여 줍니다."""
"""동시에 도는 줄입니다. 줄마다 큐·잠금이 따로라 Codex 작업이 줄 수만큼 함께 돕니다."""


def _queue(lane: str) -> Path:
    return EXPERIMENT_HOME / f"queue-{lane}.json"


def _lock(lane: str) -> Path:
    return EXPERIMENT_HOME / f"lock-{lane}.json"


_RUNS = EXPERIMENT_HOME / "runs"
_LOGS = EXPERIMENT_HOME / "logs"
_MODULES = {
    "run": "benchmarks.meeting_links.run",
    "inject": "benchmarks.meeting_links.inject",
    "build_series": "benchmarks.meeting_links.build_series",
    "parlamint_translate": "scripts.migration.parlamint_translate",
    "migrate": "scripts.migrate_datasets",
    "archive": "benchmarks.meeting_links.archive",
    "summary": "benchmarks.meeting_links.summary_lane",
}
_STRONG = {"대체", "취소", "완료", "해결", "승계"}
_USEFUL = {"꼭 봐야 함", "쓸모 있는 맥락"}


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    for name in ("next", "drain"):
        sub.add_parser(name).add_argument("--lane", default="links")
    enqueue = sub.add_parser("enqueue")
    enqueue.add_argument("--lane", default="links")
    enqueue.add_argument("job", nargs=argparse.REMAINDER)
    pool = sub.add_parser("pool")
    pool.add_argument("tags", nargs="+")
    pool.add_argument("--source", default="")
    pool.add_argument(
        "--holdout",
        action="store_true",
        help="확인용 회의(holdout-ops.json)를 이번 회의로 하는 연결만 봅니다",
    )
    pool.add_argument(
        "--agenda-min",
        type=int,
        default=0,
        help="C2: 강한 관계가 없으면 안건 연결에 필요한 명제 연결 수",
    )
    compare = sub.add_parser("compare")
    compare.add_argument("best")
    compare.add_argument("candidate")
    args = parser.parse_args()
    commands = {
        "pool": _pool,
        "status": _status,
        "next": _next,
        "drain": _drain,
        "enqueue": _enqueue,
        "compare": _compare,
    }
    return commands[args.command](args)


def _enqueue(args: argparse.Namespace) -> int:
    job = [a for a in args.job if a != "--"]
    if not job or job[0] not in _MODULES:
        print(f"작업은 {sorted(_MODULES)} 중 하나로 시작합니다", file=sys.stderr)
        return 2
    queue = _read(_queue(args.lane), [])
    queue.append(job)
    _write(_queue(args.lane), queue)
    print(f"큐 {len(queue)}개: {' '.join(job)}")
    return 0


def _next(args: argparse.Namespace) -> int:
    """잠금을 잡고 큐 맨 앞 작업을 끝까지 돌립니다. 이미 돌고 있으면 아무것도 안 합니다."""
    holder = _read(_lock(args.lane), None)
    if holder and _alive(holder["pid"]):
        print(f"돌고 있음: {' '.join(holder['job'])} (시작 {holder['started']})")
        return 0
    queue = _read(_queue(args.lane), [])
    if not queue:
        print("큐가 비었습니다")
        return 0
    job = queue.pop(0)
    _write(_queue(args.lane), queue)
    _LOGS.mkdir(parents=True, exist_ok=True)
    log = _LOGS / f"{time.strftime('%Y%m%d-%H%M%S')}-{job[0]}.log"
    _write(
        _lock(args.lane),
        {"pid": os.getpid(), "job": job, "started": time.strftime("%H:%M:%S"), "log": str(log)},
    )
    try:
        with log.open("w") as out:
            code = subprocess.call(
                [sys.executable, "-m", _MODULES[job[0]], *job[1:]],
                stdout=out,
                stderr=subprocess.STDOUT,
            )
    finally:
        _lock(args.lane).unlink(missing_ok=True)
    history = _read(EXPERIMENT_HOME / "history.json", [])
    history.append(
        {"job": job, "exit": code, "log": str(log), "ended": time.strftime("%Y-%m-%d %H:%M")}
    )
    _write(EXPERIMENT_HOME / "history.json", history)
    print(f"끝: {' '.join(job)} exit={code} log={log}")
    return code


def _drain(args: argparse.Namespace) -> int:
    """큐가 빌 때까지 하나씩 돌립니다. 실패한 작업은 기록하고 다음으로 넘어갑니다. 도는 중에 넣은 작업도 이어 돕니다."""
    while _read(_queue(args.lane), []):
        holder = _read(_lock(args.lane), None)
        if holder and _alive(holder["pid"]):
            time.sleep(60)
            continue
        if _available_gb() < _MIN_FREE_GB:
            # 줄이 여럿 돌 때 Codex 앱 서버가 메모리를 쌓으므로 여유가 생길 때까지 기다립니다
            time.sleep(120)
            continue
        _next(args)
    print("큐가 비어 drain 을 마칩니다")
    return 0


def _status(_: argparse.Namespace) -> int:
    lanes = sorted(
        {*_LANES, *(f.stem.removeprefix("queue-") for f in EXPERIMENT_HOME.glob("queue-*.json"))}
    )
    for lane in lanes:
        holder = _read(_lock(lane), None)
        if holder and _alive(holder["pid"]):
            log = Path(holder["log"])
            tail = log.read_text(errors="ignore").strip().splitlines()[-1:] if log.exists() else []
            print(
                f"[{lane}] 돌고 있음: {' '.join(holder['job'])} (시작 {holder['started']}) {tail}"
            )
        else:
            print(f"[{lane}] 돌고 있는 작업 없음")
        for job in _read(_queue(lane), []):
            print(f"  [{lane}] 대기: {' '.join(job)}")
    print(
        "\n| 회차 | 원천 | 강한 관계 오류율 | 결정 충돌 | 할 일 운명 | 잡음 | 쓸모 있는 연결 | 주입 재현율 | 무관 오검출 | 안건 오류율 | 최대 호출 |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for run in sorted(_RUNS.glob("*/summary.json")):
        summary = json.loads(run.read_text())
        for role in ("student", "teacher"):
            for source, m in (
                summary.get(role, {}).get("by_source", {"전체": summary.get(role, {})}).items()
            ):
                print(
                    f"| {run.parent.name}:{role[0]} | {source} | {m.get('strong_wrong_rate')} | {m.get('decision_conflict_wrong_rate')} | {m.get('task_fate_wrong_rate')} | "
                    f"{m.get('noise_rate')} | {m.get('useful_kept')} | {m.get('inject_recall')} | "
                    f"{m.get('inject_false_positive')} | {m.get('agenda_wrong_rate')} | {m.get('max_calls')} |"
                )
    _summary_status()
    return 0


def _summary_status() -> None:
    """요약 초록 회차입니다. 목표: 흐름 누락 < 5% · what ≥ 95% · 재진술 < 5% · 장황한 나열 < 5%."""
    runs = sorted((EXPERIMENT_HOME / "summary-runs").glob("*/summary.json"))
    if not runs:
        return
    print("\n| 요약 회차 | 원천 | 흐름 누락률 | what | 재진술 | 장황한 나열 | 막연한 제목 |")
    print("|---|---|---|---|---|---|---|")
    for run in runs:
        summary = json.loads(run.read_text())
        for role in ("student", "teacher"):
            for source, m in summary.get(role, {}).get("by_source", {}).items():
                print(
                    f"| {run.parent.name}:{role[0]} | {source} | {m['flow_miss_rate']} | {m['what_rate']} | "
                    f"{m['restating_rate']} | {m['verbose_listing_rate']} | {m['vague_title_rate']} |"
                )


def _pool(args: argparse.Namespace) -> int:
    """태그 접두가 같은 회차들을 합쳐 핵심 넷(결정사항·할 일·회의 간·요약 간 연결)을 student·teacher 로 봅니다."""
    from benchmarks.meeting_links.report import _by_link_type

    strong = {"대체", "취소", "완료", "해결", "승계"}
    holdout = _holdout()
    duplicates = _duplicates()
    for tag in args.tags:
        runs = [r for r in sorted(_RUNS.glob(f"*-{tag}-r*")) if (r / "links.jsonl").exists()]
        rows, agenda, injected, seen = [], [], [], set()
        for run in runs:
            manifest = json.loads((run / "manifest.json").read_text())
            sources = {s["source"] for s in manifest["series"]}
            if args.source and args.source not in sources:
                continue
            for line in (run / "links.jsonl").read_text().splitlines():
                row = json.loads(line)
                if "error" in row or (args.source and row.get("source") != args.source):
                    continue
                if (row["meeting"] in holdout) != args.holdout:
                    continue
                rows.append({**row, "proposal": f"{run.name}|{row['proposal']}"})
            if (run / "agenda.jsonl").exists():
                source_of = {
                    r["meeting"]: r.get("source")
                    for r in map(json.loads, (run / "links.jsonl").read_text().splitlines())
                }
                for line in (run / "agenda.jsonl").read_text().splitlines():
                    pair = json.loads(line)
                    here = pair["here"].split("#")[0]
                    if (args.source and source_of.get(here) != args.source) or (here in holdout) != args.holdout:
                        continue
                    fates = [k.split("|")[-1] for k in pair["links"]]
                    if (
                        args.agenda_min
                        and not (set(fates) & strong)
                        and len(fates) < args.agenda_min
                    ):
                        continue
                    agenda.append(pair)
            has_injection = (run / "links.jsonl").read_text().find('"proposal": "INJ-') >= 0
            if (run / "injected.jsonl").exists():
                # 그 회차가 실제로 넣은 사례입니다. 주입 파일은 뒤에 다시 만들어질 수 있습니다.
                for line in (run / "injected.jsonl").read_text().splitlines():
                    case = json.loads(line)
                    if case["id"] in duplicates or (case["meeting"] in holdout) != args.holdout:
                        continue
                    if not args.source or case.get("source", args.source) == args.source:
                        injected.append({**case, "id": f"{run.name}|{case['id']}"})
                has_injection = False
            for series in manifest["series"] if has_injection else []:
                path = (
                    EXPERIMENT_HOME
                    / (
                        "injections-v2"
                        if "v2" in manifest.get("inject_set", "v1")
                        else "injections"
                    )
                    / f"{series['id'].replace(':', '_')}.json"
                )
                if path.exists() and (not args.source or series["source"] == args.source):
                    for case in json.loads(path.read_text()):
                        if case.get("invalid"):
                            continue
                        injected.append({**case, "id": f"{run.name}|{case['id']}"})
            seen.add(run.name)
        print(f"\n## {tag} — 회차 {len(seen)}개{' · ' + args.source if args.source else ''}")
        for role in ("student", "teacher"):
            mine = [r for r in rows if r["role"] == role]
            table = _by_link_type(
                [r for r in mine if "|INJ-" not in r["proposal"]],
                mine,
                injected,
                [a for a in agenda if a["role"] == role],
            )
            for key, m in table.items():
                split = (
                    f" (다른 일 {m['wrong_pair']} · 관계만 {m['wrong_label']})"
                    if "wrong_pair" in m
                    else ""
                )
                print(
                    f"- {role} {m['label']}: 3분류 틀림 {m.get('wrong3', '-')} · 8종 틀림 {m['wrong']}{split} · 잡음 {m['noise']} · 쓸모 {m['useful']}"
                    + (f" · 주입 재현율 {m['inject_recall']}" if "inject_recall" in m else "")
                )
    return 0


def _compare(args: argparse.Namespace) -> int:
    """회의 단위로 student 결과를 맞댑니다. 태그 접두가 같은 회차들을 평균합니다(각 3회차 권장)."""
    best, cand = _per_meeting(args.best), _per_meeting(args.candidate)
    shared = sorted(best.keys() & cand.keys())
    print(
        f"회차 수: {args.best}={_count(args.best)} {args.candidate}={_count(args.candidate)} · 맞댄 회의 {len(shared)}"
    )
    for metric, better in (
        ("wrong", -1),
        ("wrong3", -1),
        ("weak_wrong3", -1),
        ("kept", 0),
        ("useful", 1),
        ("false_drop", -1),
        ("agenda_wrong", -1),
        ("agenda_noise", -1),
    ):
        if not better:
            print(f"- {metric}: 후보 합 {sum(cand[m][metric] for m in shared):.0f} · 기준 합 {sum(best[m][metric] for m in shared):.0f}")
            continue
        wins = sum((cand[m][metric] - best[m][metric]) * better > 0 for m in shared)
        losses = sum((cand[m][metric] - best[m][metric]) * better < 0 for m in shared)
        print(f"- {metric}: 후보 우세 {wins} · 열세 {losses} · p={_sign_p(wins, losses):.3f}")
    print(
        "채택 조건: wrong 우세(p<0.05) · useful 열세 아님 · false_drop 열세 아님 · wrong3·weak_wrong3·agenda_wrong·agenda_noise 열세 아님 · 주입 재현율 ≥ 90% · ops 원천 악화 없음(status 표)"
    )
    return 0


def _holdout() -> set[str]:
    path = EXPERIMENT_HOME / "holdout-ops.json"
    return set(json.loads(path.read_text())["meetings"]) if path.exists() else set()


def _duplicates() -> set[str]:
    """같은 결론이 묶음 안에 이미 있어 정답 대상이 하나로 정해지지 않는 주입 사례입니다(`inject --mark-duplicates`)."""
    path = EXPERIMENT_HOME / "injections-v2" / "duplicates.json"
    found = set(json.loads(path.read_text())) if path.exists() else set()
    return found | _negative_injections()


def _negative_injections() -> set[str]:
    """대조군 묶음(같은 팀 프로젝트가 아닌 회의)에 심은 주입입니다. 일어날 수 없는 상황이라 정답에서 뺍니다."""
    path = EXPERIMENT_HOME / "negative-series.json"
    if not path.exists():
        return set()
    series = json.loads(path.read_text())["series"]
    return {
        case["id"]
        for name in series
        for case in json.loads(
            (EXPERIMENT_HOME / "injections-v2" / f"{name.replace(':', '_')}.json").read_text()
        )
    }


def _per_meeting(prefix: str) -> dict[str, dict[str, float]]:
    """회의마다 그 회의가 들어 있던 회차 수로 나눈 평균입니다. 원천이 빠진 회차가 평균을 깎지 않게 합니다."""
    from benchmarks.meeting_links.report import wrong3

    totals: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    seen_in: dict[str, int] = defaultdict(int)
    holdout = _holdout()
    runs = [r for r in _RUNS.glob(f"*-{prefix}-r*") if (r / "links.jsonl").exists()]
    for run in runs:
        meetings_here: set[str] = set()
        for line in (run / "links.jsonl").read_text().splitlines():
            row = json.loads(line)
            if row["meeting"] in holdout:
                continue
            # 연결이 0건이 된 회차도 분모에 넣어야 연결을 줄인 후보가 평균에서 유리해지지 않습니다
            meetings_here.add(row["meeting"])
            if row.get("role") != "student" or "error" in row or row["proposal"].startswith("INJ-"):
                continue
            meeting = totals[row["meeting"]]
            if row["kept"] and row.get("grade") == "틀림" and row["fate"] in _STRONG:
                meeting["wrong"] += 1
            if row["kept"] and wrong3(row):
                meeting["wrong3"] += 1
                meeting["weak_wrong3"] += row["fate"] not in _STRONG
            meeting["kept"] += row["kept"]
            if row["kept"] and row.get("grade") in _USEFUL:
                meeting["useful"] += 1
            if not row["kept"] and row.get("grade") in _USEFUL:
                meeting["false_drop"] += 1
        agenda = run / "agenda.jsonl"
        for pair in map(json.loads, agenda.read_text().splitlines() if agenda.exists() else []):
            here = pair["here"].split("#")[0]
            if pair.get("role") != "student" or here in holdout or here not in meetings_here:
                continue
            totals[here]["agenda_wrong"] += pair.get("grade") == "틀림"
            totals[here]["agenda_noise"] += pair.get("grade") == "잡음"
        for m in meetings_here:
            seen_in[m] += 1
    return {
        m: defaultdict(float, {k: v / seen_in[m] for k, v in t.items()}) for m, t in totals.items()
    }


def _count(prefix: str) -> int:
    return len([r for r in _RUNS.glob(f"*-{prefix}-r*") if (r / "links.jsonl").exists()])


def _sign_p(wins: int, losses: int) -> float:
    """양측 부호 검정입니다. 동점은 뺍니다."""
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2**n)


_MIN_FREE_GB = 8.0


def _available_gb() -> float:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) / 1024 / 1024
    return 99.0


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _read(path: Path, default: Any) -> Any:
    return json.loads(path.read_text()) if path.exists() else default


def _write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    raise SystemExit(main())

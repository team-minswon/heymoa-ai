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
    compare = sub.add_parser("compare")
    compare.add_argument("best")
    compare.add_argument("candidate")
    args = parser.parse_args()
    commands = {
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


def _compare(args: argparse.Namespace) -> int:
    """회의 단위로 student 결과를 맞댑니다. 태그 접두가 같은 회차들을 평균합니다(각 3회차 권장)."""
    best, cand = _per_meeting(args.best), _per_meeting(args.candidate)
    shared = sorted(best.keys() & cand.keys())
    print(
        f"회차 수: {args.best}={_count(args.best)} {args.candidate}={_count(args.candidate)} · 맞댄 회의 {len(shared)}"
    )
    for metric, better in (("wrong", -1), ("useful", 1), ("false_drop", -1)):
        wins = sum((cand[m][metric] - best[m][metric]) * better > 0 for m in shared)
        losses = sum((cand[m][metric] - best[m][metric]) * better < 0 for m in shared)
        print(f"- {metric}: 후보 우세 {wins} · 열세 {losses} · p={_sign_p(wins, losses):.3f}")
    print(
        "채택 조건: wrong 우세(p<0.05) · useful 열세 아님 · false_drop 열세 아님 · 주입 재현율 ≥ 90% · ops 원천 악화 없음(status 표)"
    )
    return 0


def _per_meeting(prefix: str) -> dict[str, dict[str, float]]:
    totals: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    runs = [r for r in _RUNS.glob(f"*-{prefix}-r*") if (r / "links.jsonl").exists()]
    for run in runs:
        for line in (run / "links.jsonl").read_text().splitlines():
            row = json.loads(line)
            if row.get("role") != "student" or "error" in row or row["proposal"].startswith("INJ-"):
                continue
            meeting = totals[row["meeting"]]
            if row["kept"] and row.get("grade") == "틀림" and row["fate"] in _STRONG:
                meeting["wrong"] += 1 / len(runs)
            if row["kept"] and row.get("grade") in _USEFUL:
                meeting["useful"] += 1 / len(runs)
            if not row["kept"] and row.get("grade") in _USEFUL:
                meeting["false_drop"] += 1 / len(runs)
    return totals


def _count(prefix: str) -> int:
    return len([r for r in _RUNS.glob(f"*-{prefix}-r*") if (r / "links.jsonl").exists()])


def _sign_p(wins: int, losses: int) -> float:
    """양측 부호 검정입니다. 동점은 뺍니다."""
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2**n)


_MIN_FREE_GB = 4.0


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

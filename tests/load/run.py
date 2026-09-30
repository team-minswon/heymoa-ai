"""동시 회의 N 에서 실시간 lane 의 DB 연결 병목을 잽니다. 모델 호출은 없습니다.

    uv run python -m tests.load.run --container <이름> --port <포트> --out <폴더> \\
        --meetings 25 50 100 --minutes 5 --processes 2

N 마다 `--container` 의 Postgres 에 새 DB 를 만들고 `alembic upgrade head` 한 뒤, 같은 DB 를 보는 태스크
프로세스(`tests.load.process`)를 띄웁니다. 이 프로세스는 초마다 `pg_stat_activity` 와 컨테이너
메모리를 `pg.csv` 에 적고, 끝나면 N 별 요약을 `summary.json`·`summary.md` 로 냅니다.
"""

import argparse
import csv
import itertools
import json
import os
import statistics
import subprocess
import sys
import threading
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg

from tests.load.process import write_sessions
from tests.load.sessions import build_sessions

__all__ = ["summarize"]

_ROOT = Path(__file__).resolve().parents[2]
_BOOT_SECONDS = 10.0
"""자식 프로세스가 import 와 조립을 마칠 여유입니다. 발화 시계는 그 뒤에 시작합니다."""
_APPLICATION_NAME = "heymoa-ai"
_STATES = ("active", "idle", "idle in transaction")


def _sh(*command: str, env: dict[str, str] | None = None) -> str:
    return subprocess.run(
        command, check=True, capture_output=True, text=True, env=env, cwd=_ROOT
    ).stdout


def _create_database(container: str, name: str, port: int) -> str:
    _sh("docker", "exec", container, "createdb", "-U", "heymoa", name)
    _sh(
        "docker",
        "exec",
        container,
        "psql",
        "-U",
        "heymoa",
        "-d",
        name,
        "-qc",
        "create extension if not exists vector",
    )
    url = f"postgresql+psycopg://heymoa:heymoa@localhost:{port}/{name}"
    _sh("uv", "run", "alembic", "upgrade", "head", env={**os.environ, "DATABASE_URL": url})
    return url


class _Memory(threading.Thread):
    """`docker stats` 는 한 번에 1~2초가 걸려서 따로 돌리고 마지막 값을 씁니다."""

    def __init__(self, container: str) -> None:
        super().__init__(daemon=True)
        self._container = container
        self.mib: float | None = None
        self.stop = threading.Event()

    def run(self) -> None:
        while not self.stop.is_set():
            used = (
                _sh("docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", self._container)
                .split("/")[0]
                .strip()
            )
            self.mib = _to_mib(used)


def _to_mib(value: str) -> float:
    for unit, scale in (("GiB", 1024.0), ("MiB", 1.0), ("KiB", 1 / 1024), ("B", 1 / 1024**2)):
        if value.endswith(unit):
            return float(value.removesuffix(unit)) * scale
    raise ValueError(value)


def _sample(
    url: str,
    database: str,
    out: Path,
    started: float,
    children: list[subprocess.Popen[bytes]],
    memory: _Memory,
) -> None:
    plain = url.replace("postgresql+psycopg://", "postgresql://", 1)
    with (
        psycopg.connect(plain, application_name="heymoa-load-sampler", autocommit=True) as db,
        out.open("w", encoding="utf-8") as file,
    ):
        writer = csv.writer(file)
        writer.writerow(["t", *(state.replace(" ", "_") for state in _STATES), "total", "mem_mib"])
        while any(child.poll() is None for child in children):
            rows = db.execute(
                "select coalesce(state, ''), count(*) from pg_stat_activity "
                "where application_name = %s and datname = %s group by 1",
                (_APPLICATION_NAME, database),
            ).fetchall()
            counts: dict[str, int] = dict(rows)
            writer.writerow(
                [
                    round(time.time() - started, 1),
                    *(counts.get(state, 0) for state in _STATES),
                    sum(counts.values()),
                    memory.mib,
                ]
            )
            file.flush()
            time.sleep(1)


def _run_one(args: argparse.Namespace, meetings: int, out: Path, stamp: str) -> dict[str, Any]:
    out.mkdir(parents=True)
    database = f"load_{stamp}_n{meetings}"
    url = _create_database(args.container, database, args.port)
    seconds = args.minutes * 60
    write_sessions(out / "sessions.json", build_sessions(meetings, seconds, args.seed))
    started = datetime.now(UTC) + timedelta(seconds=_BOOT_SECONDS)
    (out / "started.txt").write_text(str(started.timestamp()), encoding="utf-8")
    children = [
        subprocess.Popen(
            [
                sys.executable,
                "-m",
                "tests.load.process",
                "--sessions",
                str(out / "sessions.json"),
                "--started",
                started.isoformat(),
                "--seconds",
                str(seconds),
                "--index",
                str(index),
                "--out",
                str(out),
                *(["--relations"] if args.relations else []),
            ],
            cwd=_ROOT,
            env={**os.environ, "DATABASE_URL": url},
            stdout=(out / f"proc{index}.log").open("wb"),
            stderr=subprocess.STDOUT,
        )
        for index in range(args.processes)
    ]
    memory = _Memory(args.container)
    memory.start()
    _sample(url, database, out / "pg.csv", started.timestamp(), children, memory)
    memory.stop.set()
    failed = [child.returncode for child in children if child.returncode != 0]
    if failed:
        raise RuntimeError(f"태스크 프로세스가 실패했습니다: returncodes={failed} out={out}")
    summary = {
        "meetings": meetings,
        "database": database,
        **summarize(out, args.processes, args.warmup, seconds),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def _rows(path: Path, warmup: float, seconds: float) -> list[dict[str, float]]:
    with path.open(encoding="utf-8") as file:
        return [
            {key: float(value) if value not in ("", "None") else 0.0 for key, value in row.items()}
            for row in csv.DictReader(file)
            if warmup <= float(row["t"]) <= seconds
        ]


def _percentile(values: list[float], share: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))]


def summarize(out: Path, processes: int, warmup: float, seconds: float) -> dict[str, Any]:
    """`warmup` 뒤부터 끝까지를 잽니다. 처음 게이트 시간 상한 동안은 cycle 이 안 돕니다."""
    window = seconds - warmup
    pg = _rows(out / "pg.csv", warmup, seconds)
    procs = [_rows(out / f"proc{i}.csv", warmup, seconds) for i in range(processes)]
    sessions_started = _started_at(out)
    ends: dict[int, list[float]] = defaultdict(list)
    felt: list[float] = []
    relation_errors: dict[str, int] = defaultdict(int)
    cycles = processed = relations_judged = 0
    for i in range(processes):
        for line in (out / f"proc{i}-cycles.jsonl").open(encoding="utf-8"):
            row = json.loads(line)
            at = float(row["t"]) - sessions_started
            if not warmup <= at <= seconds:
                continue
            cycles += 1
            processed += int(row["status"] == "PROCESSED")
            ends[int(row["note"])].append(at)
            if row.get("feltMs") is not None:
                felt.append(row["feltMs"] / 1000)
            relations_judged += row.get("relJudged") or 0
            if row.get("relError"):
                relation_errors[row["relError"]] += 1
    gaps = [b - a for times in ends.values() for a, b in itertools.pairwise(sorted(times))]
    errors: dict[str, int] = defaultdict(int)
    for i in range(processes):
        for name, count in json.loads((out / f"proc{i}-errors.json").read_text()).items():
            errors[name] += count
    totals = [row["total"] for row in pg]
    db = [json.loads((out / f"proc{i}-db.json").read_text()) for i in range(processes)]
    return {
        "feltP50": _percentile(felt, 0.5),
        "feltP95": _percentile(felt, 0.95),
        "relationsJudged": relations_judged,
        "relationErrors": dict(relation_errors),
        "dbPlaces": _merge_places(db),
        "poolWait": [item["poolWaitMs"] for item in db],
        "index": [item["index"] for item in db],
        "openConflictsPerSecond": round(sum(item["openConflicts"] for item in db) / seconds, 3),
        "duplicateModelCalls": _duplicates(
            [tuple(call) for item in db for call in item["modelCalls"]]
        ),
        "relationEvents": [item["relationEvents"] for item in db],
        "cyclesPerSecond": round(cycles / window, 3),
        "processedPerSecond": round(processed / window, 3),
        "pgConnectionsMax": max(totals, default=0),
        "pgConnectionsMean": round(statistics.fmean(totals), 2) if totals else None,
        "pgActiveMean": round(statistics.fmean(row["active"] for row in pg), 2) if pg else None,
        "pgIdleInTransactionMean": (
            round(statistics.fmean(row["idle_in_transaction"] for row in pg), 2) if pg else None
        ),
        "poolCheckedOutMaxPerTask": max(
            (row["pool_peak"] for rows in procs for row in rows), default=0
        ),
        "poolCheckedOutMeanPerTask": round(
            statistics.fmean(row["pool_now"] for rows in procs for row in rows), 2
        ),
        "lockMissedPerSecond": round(
            sum(row["lock_missed"] for rows in procs for row in rows) / window, 3
        ),
        "poolTimeouts": int(sum(row["timeouts"] for rows in procs for row in rows)),
        "cycleGapP50": _percentile(gaps, 0.5),
        "cycleGapP95": _percentile(gaps, 0.95),
        "meetingsWithCycles": len(ends),
        "memMibMax": max((row["mem_mib"] for row in pg), default=None),
        "errors": dict(errors),
    }


def _duplicates(calls: list[tuple[int, ...]]) -> int:
    """같은 배치(회의·첫 줄·끝 줄)로 모델을 두 번 이상 부른 수입니다. 실패 없는 실행에서는 겹침입니다."""
    counts = Counter(calls)
    return sum(count - 1 for count in counts.values() if count > 1)


def _merge_places(db: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """프로세스별 쿼리 자리를 합칩니다. p95 는 프로세스 중 큰 값입니다."""
    merged: dict[str, dict[str, float]] = {}
    for item in db:
        for place, value in item["places"].items():
            current = merged.setdefault(place, {"count": 0, "totalMs": 0.0, "p95Ms": 0.0})
            current["count"] += value["count"]
            current["totalMs"] = round(current["totalMs"] + value["totalMs"], 1)
            current["p95Ms"] = max(current["p95Ms"], value["p95Ms"])
    return merged


def _started_at(out: Path) -> float:
    """발화 시계의 시작입니다. 태스크 CSV 의 `t` 와 같은 원점입니다."""
    return float((out / "started.txt").read_text(encoding="utf-8"))


def _table(summaries: list[dict[str, Any]]) -> str:
    head = (
        "| N | cycle/s | 적용/s | PG 연결 최대 | PG 연결 평균 | 태스크당 풀 최대 | 태스크당 풀 평균 "
        "| 처리 중이라 건너뜀/s | cycle 간격 p50 | p95 | 체감 p50 | p95 | 풀 대기 타임아웃 "
        "| idle in tx 평균 | 메모리 최대 MiB |"
    )
    lines = [head, "|" + "---|" * 15]
    for s in summaries:
        gap50 = "-" if s["cycleGapP50"] is None else f"{s['cycleGapP50']:.1f}"
        gap95 = "-" if s["cycleGapP95"] is None else f"{s['cycleGapP95']:.1f}"
        felt50 = "-" if s["feltP50"] is None else f"{s['feltP50']:.1f}"
        felt95 = "-" if s["feltP95"] is None else f"{s['feltP95']:.1f}"
        lines.append(
            f"| {s['meetings']} | {s['cyclesPerSecond']} | {s['processedPerSecond']} "
            f"| {s['pgConnectionsMax']:.0f} | {s['pgConnectionsMean']} "
            f"| {s['poolCheckedOutMaxPerTask']:.0f} | {s['poolCheckedOutMeanPerTask']} "
            f"| {s['lockMissedPerSecond']} | {gap50} | {gap95} | {felt50} | {felt95} "
            f"| {s['poolTimeouts']} | {s['pgIdleInTransactionMean']} | {s['memMibMax']} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--meetings", type=int, nargs="+", default=[25, 50, 100])
    parser.add_argument("--minutes", type=float, default=5.0)
    parser.add_argument("--processes", type=int, default=2)
    parser.add_argument("--warmup", type=float, default=30.0)
    parser.add_argument("--seed", type=int, default=20260929)
    # 기본값을 두지 않습니다. 남이 쓰는 컨테이너에 실험 DB 를 만들지 않게 매번 고릅니다.
    parser.add_argument("--container", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--relations", action="store_true", help="LIVE_RELATIONS_ENABLED=true 조립")
    args = parser.parse_args()
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    out = args.out / (f"{stamp}-relations" if args.relations else stamp)
    summaries = [
        _run_one(args, meetings, out / f"n{meetings}", stamp) for meetings in args.meetings
    ]
    (out / "summary.md").write_text(_table(summaries), encoding="utf-8")
    print(_table(summaries))


if __name__ == "__main__":
    main()

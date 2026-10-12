"""루브릭을 바꾼 뒤 지난 회차의 연결 출력을 그대로 두고 채점만 다시 합니다. 판정자 일관성도 잽니다.

    uv run python -m benchmarks.meeting_links.rejudge <태그 접두>...
    uv run python -m benchmarks.meeting_links.rejudge --consistency 80 <태그 접두>

연결 출력(모델 판정)은 바꾸지 않으므로 기준선·후보를 같은 자로 다시 맞댈 수 있습니다. 원본은 links.v1.jsonl 로 남깁니다.
"""

import argparse
import asyncio
import json
import os
import random
from pathlib import Path

from benchmarks.meeting_links.archive import push_run_quietly
from benchmarks.meeting_links.data import EXPERIMENT_HOME, load_all
from benchmarks.meeting_links.judge import judge_links, judge_links_majority

_STRONG = frozenset({"대체", "취소", "완료", "해결"})


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("tags", nargs="+")
    parser.add_argument(
        "--consistency", type=int, default=0, help="같은 연결을 다시 채점해 일치율을 잴 표본 수"
    )
    parser.add_argument(
        "--consistency-only", action="store_true", help="다시 채점하지 않고 일치율만 잽니다"
    )
    parser.add_argument("--source", default="", help="이 원천의 연결만 다시 채점")
    parser.add_argument("--judge-concurrency", type=int, default=3)
    parser.add_argument("--votes", type=int, default=1, help="1 이면 한 번 채점, 3 이면 v3 다수결")
    parser.add_argument(
        "--strong-only", action="store_true", help="화면에 내는 강한 관계(대체·취소·완료·해결)만 다시 채점"
    )
    args = parser.parse_args()
    if os.environ.get("MEETING_LINKS_JUDGE") != "v3":
        # 관계 정의 없이 옛 판정 프롬프트로 채점하면 회차 기준이 섞입니다(10-12 사고)
        raise SystemExit("MEETING_LINKS_JUDGE=v3 로 실행하세요")
    meetings = {m.inputs.meeting_id: m for s in load_all() for m in s.meetings}
    gate = asyncio.Semaphore(args.judge_concurrency)
    pooled = []
    for tag in args.tags:
        for run in sorted((EXPERIMENT_HOME / "runs").glob(f"*-{tag}-r*")):
            path = run / "links.jsonl"
            if not path.exists():
                continue
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            links = [
                r
                for r in rows
                if "error" not in r
                and not r["proposal"].startswith("INJ-")
                and (not args.source or r.get("source") == args.source)
                and r["meeting"] in meetings
                and r["past_meeting"] in meetings
                and (not args.strong_only or r["fate"] in _STRONG)
            ]
            unique = list({r["key"]: r for r in links}.values())
            if args.consistency_only:
                pooled += unique
                continue
            grades = await (
                judge_links_majority(unique, meetings, gate, args.votes)
                if args.votes > 1
                else judge_links(unique, meetings, gate)
            )
            for row in rows:
                if "error" not in row and row["key"] in grades:
                    row.update(grades[row["key"]])
            backup = run / "links.v1.jsonl"
            if not backup.exists():
                backup.write_text(path.read_text())
            path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows))
            print(f"{run.name}: {len(grades)}/{len(unique)} 다시 채점")
            push_run_quietly(run)
            pooled += unique
    if args.consistency and pooled:
        sample = random.Random(7).sample(pooled, min(args.consistency, len(pooled)))
        if args.votes > 1:
            first = await judge_links_majority(sample, meetings, gate, args.votes, salt="A")
            second = await judge_links_majority(sample, meetings, gate, args.votes, salt="B")
        else:
            first = await judge_links(sample, meetings, gate)
            second = await judge_links(list(reversed(sample)), meetings, gate, salt="#repeat")
        both = [k for k in first if k in second]
        same_grade = sum(first[k]["grade"] == second[k]["grade"] for k in both)
        same_wrong = sum(
            (first[k]["grade"] == "틀림") == (second[k]["grade"] == "틀림") for k in both
        )
        print(
            f"판정자 일관성: 등급 일치 {same_grade}/{len(both)} · 틀림 여부 일치 {same_wrong}/{len(both)}"
        )
        Path(EXPERIMENT_HOME / "judge-consistency.json").write_text(
            json.dumps(
                {"n": len(both), "same_grade": same_grade, "same_wrong": same_wrong},
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    asyncio.run(main())

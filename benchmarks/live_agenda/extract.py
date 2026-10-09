"""실시간 ① 추출 + ② 정밀을 지시문만 바꿔 같은 회의에 다시 돌립니다(결정·할 일 명제 자기완결성 트랙).

    uv run python -m benchmarks.live_agenda.extract --tag base --prompt <live/context 지시문 파일> [--meetings a,b]

제품 분류기를 그대로 조립하고 모델만 Codex 구독(luna low)으로 바꿉니다. 운영 배치 게이트 대신 6줄씩 자릅니다
(benchmarks 실시간 재생과 같은 크기). 결과는 `~/heymoa-experiments/live-agenda/extract/<태그>.jsonl` 한 줄이 회의 하나:
`{id, props: [[id, kind, content, [근거 sequence]]], errors}`. 이미 있는 회의는 건너뜁니다.
"""

import argparse
import asyncio
import json
from pathlib import Path

from benchmarks.assembly import subjects
from benchmarks.datasets.loading import SpokenLine, TranscriptSession
from benchmarks.experiment.overrides import apply_overrides
from benchmarks.live.ledger import ProposalLedger
from benchmarks.live_agenda.run import HOME, MEETINGS
from benchmarks.live_agenda.timed import note
from benchmarks.meeting_links.classify import _proposals, _run_batch
from benchmarks.meeting_links.codex import CodexRegistry
from heymoa.infrastructure.policies.loading import load_policies

_SRC = HOME.parent / "cross-meeting-links"
BATCH_LINES = 6


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--meetings", default=",".join(MEETINGS))
    parser.add_argument("--concurrency", type=int, default=2)
    args = parser.parse_args()
    asyncio.run(
        _extract(
            args.tag,
            Path(args.prompt).read_text("utf-8"),
            args.meetings.split(","),
            args.concurrency,
        )
    )


def _done(out: Path) -> set[str]:
    return (
        {json.loads(x)["id"] for x in out.read_text("utf-8").splitlines()}
        if out.exists()
        else set()
    )


def _session(mid: str) -> TranscriptSession:
    """번역된 AMI 회의는 저장된 세션을, 운영 회의는 실험 묶음의 발화로 세션을 만듭니다."""
    cached = _SRC / "translated" / f"{mid}.json"
    if cached.exists():
        return TranscriptSession.model_validate_json(cached.read_text("utf-8"))
    for path in (_SRC / "series-ops").glob("*.json"):
        for m in json.loads(path.read_text("utf-8"))["meetings"]:
            if m["id"] == mid:
                lines = [
                    SpokenLine(
                        sequence=n, speaker=str(sp), text=str(t), finalized_after_ms=n * 1000
                    )
                    for n, (_, sp, t) in enumerate(m["utterances"], start=1)
                    if str(t).strip()
                ]
                return TranscriptSession(
                    session_id=mid,
                    dataset="ops",
                    meeting_type="ops",
                    speaker_state="LABELED",
                    participants=(),
                    utterances=tuple(lines),
                )
    raise SystemExit(f"회의를 못 찾았습니다: {mid}")


async def _extract(tag: str, prompt: str, ids: list[str], concurrency: int) -> None:
    out = HOME / "extract" / f"{tag}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    done = _done(out)
    policies = apply_overrides(load_policies(), {"prompt_fallbacks.live/context": prompt})
    models = CodexRegistry("gpt-6-luna", "low")
    gate = asyncio.Semaphore(concurrency)

    async def one(mid: str) -> None:
        session = _session(mid)
        ledger = ProposalLedger()
        seqs = [u.sequence for u in session.utterances]
        errors = []
        async with (
            gate,
            subjects(
                (session,),
                models=models,  # type: ignore[arg-type]
                policies=policies,
                proposals=ledger.open_proposals,
            ) as built,
        ):
            for i in range(0, len(seqs), BATCH_LINES):
                err = await _run_batch(
                    built,
                    ledger,
                    policies,
                    session,
                    seqs[i],
                    seqs[min(i + BATCH_LINES, len(seqs)) - 1],
                )
                if err:
                    errors.append(err)
        row = {"id": mid, "props": _proposals(ledger, session), "errors": errors}
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        note(f"추출 {tag} {mid}: 명제 {len(row['props'])} · 오류 {len(errors)}")

    await asyncio.gather(*(one(m) for m in ids if m not in done))


if __name__ == "__main__":
    main()

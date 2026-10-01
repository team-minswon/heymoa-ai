"""보류 셋 `synthetic-holdout-cases-40` 을 다시 씁니다.

실제 회의 길이(1~2시간, 전사 2만~6만 자)를 손으로 쓸 수 없어서, 답이 걸린 줄과 같은 주제의 미끼 줄만 손으로
쓰고 나머지는 이 세계의 대상 낱말을 잡담 틀에 넣어 시드로 채웁니다. 잡담에 케이스마다 적은 답 낱말이 섞이면
멈춥니다. 같은 입력이면 같은 바이트가 나와 색인의 `content_sha` 가 그대로입니다.

보류 셋은 합본에 넣지 않습니다. 카드(`datasets/cards/synthetic-holdout-cases-40.yaml`)는 사람이 손으로 고칩니다.
"""

import hashlib
import json
import random
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from scripts.holdout_cases import CASES
from scripts.holdout_world import SPEAKERS, TOPICS, Case, Meeting
from scripts.long_meeting_vocab import (
    CLAUSES,
    CLOSERS,
    OPENERS,
    PROPOSITIONS,
    REPLIES,
    Proposal,
    Revision,
    fill,
)

ROOT = Path(__file__).resolve().parents[1]
DATASETS = ROOT / "datasets"
NAME = "synthetic-holdout-cases-40"
LINE_INTERVAL_MS = 30000
"""대역이 전사 줄마다 늘리는 시각(`benchmarks/settings.yml` 의 `note_line_interval_ms`)과 같아야 검색 hit 의
시각이 노트 전사와 맞습니다."""

FILLER_PROPOSALS = 4
"""실시간 lane 이 돈 회의마다 잡담 줄을 인용해 섞는 명제 수입니다. 지도에 답 명제만 있으면 고를 것이 없습니다."""

CLAUSE_COUNTS = (1, 2, 3, 3, 4, 4, 5, 6)
"""한 발화에 넣는 잡담 문장 수입니다. 30초 한 줄이 실제 발화처럼 백몇십 자가 되게 합니다."""


def _filler(rng: random.Random, subjects: Sequence[str], speaker: str) -> str:
    if rng.random() < 0.08:
        return rng.choice(REPLIES)
    other = rng.choice([p for p in SPEAKERS if p != speaker])
    parts = []
    for _ in range(rng.choice(CLAUSE_COUNTS)):
        s, o = rng.sample(list(subjects), 2)
        parts.append(fill(rng.choice(CLAUSES), s=s, o=o, p=other))
    return rng.choice(OPENERS) + " ".join(parts) + rng.choice(CLOSERS)


def _transcript(meeting: Meeting, seed: str) -> list[str]:
    rng = random.Random(seed)  # noqa: S311 — 재현용 시드 표본입니다
    filler: list[str] = []
    speaker = rng.choice(SPEAKERS)
    while sum(len(line) + 1 for line in filler) < meeting.chars:
        speaker = rng.choice([p for p in SPEAKERS if p != speaker])
        filler.append(f"{speaker}: {_filler(rng, TOPICS[meeting.topic], speaker)}")
    lines = list(filler)
    for plant in sorted(meeting.plants, key=lambda each: each.at, reverse=True):
        lines[int(len(filler) * plant.at) : int(len(filler) * plant.at)] = plant.lines
    return lines


def _check_filler(case: Case, lines: Sequence[str], planted: set[str]) -> None:
    """손으로 쓴 줄 밖에 답 낱말이 없는지 봅니다. 잡담이 답이나 반대 값을 흘리면 케이스가 무너집니다."""
    for line in lines:
        if line in planted:
            continue
        if hit := next((word for word in case.banned if word in line), None):
            raise ValueError(f"{case.case_id}: 잡담에 답 낱말 {hit!r} 이 섞였습니다: {line}")


def _changes(
    case: Case, meeting: Meeting, lines: Sequence[str], planted: set[str]
) -> list[dict[str, Any]]:
    """명제 변경 피드의 행을 인용 sequence 순으로 만듭니다. 잡담 줄에서 뽑은 명제를 섞습니다.

    할 일 명제는 「화자: 할 일」 꼴이라 담당이 드러납니다. `focus` 낱말이 든 줄은 섞지 않아, 사람별·주제별로
    모으는 질문에 엉뚱한 명제가 정답처럼 끼지 않습니다.
    """
    proposals = list(meeting.proposals or ())
    counts = Counter(lines)
    candidates = [
        (line, found)
        for line in lines
        if line not in planted
        and counts[line] == 1
        and not any(word in line for word in case.focus)
        and (found := _proposition(line, TOPICS[meeting.topic]))
    ]
    rng = random.Random(f"{case.case_id}/{meeting.note_id}/proposals")  # noqa: S311 — 재현용 시드 표본입니다
    picked = sorted(
        rng.sample(candidates, min(FILLER_PROPOSALS, len(candidates))),
        key=lambda each: lines.index(each[0]),
    )
    for line, (kind, content) in picked:
        if hit := next((word for word in case.banned if word in content), None):
            raise ValueError(
                f"{case.case_id}: 섞음 명제에 답 낱말 {hit!r} 이 섞였습니다: {content}"
            )
        owned = f"{line.split(':', 1)[0]}: {content}" if kind == "ACTION_ITEM" else content
        proposals.append(Proposal(kind, (Revision(owned, line),)))
    rows: list[tuple[int, dict[str, Any]]] = []
    for number, proposal in enumerate(proposals, 1):
        proposal_id = f"0000076{meeting.note_id[-4:]}{number:02d}"
        born = _sequence_of(lines, proposal.revisions[0].line, meeting.note_id)
        for revision_number, revision in enumerate(proposal.revisions, 1):
            sequence = _sequence_of(lines, revision.line, meeting.note_id)
            row = _change(proposal_id, proposal.kind, revision, revision_number, (born, sequence))
            rows.append((sequence, row))
    rows.sort(key=lambda row: row[0])
    for cursor, (_, row) in enumerate(rows, 1):
        row["cursor"] = str(cursor)
    return [row for _, row in rows]


def _proposition(line: str, subjects: Sequence[str]) -> tuple[str, str] | None:
    """잡담 줄이 명제가 될 만한 틀로 만들어졌으면 (명제 종류, 명제 문장) 입니다. 긴 대상 이름부터 대 봅니다."""
    ordered = sorted(subjects, key=len, reverse=True)
    for clause, kind, form in PROPOSITIONS:
        pairs = (
            [(s, o) for s in ordered for o in ordered if s != o]
            if "{o}" in clause
            else [(s, s) for s in ordered]
        )
        for s, o in pairs:
            if fill(clause, s=s, o=o) in line:
                return kind, fill(form, s=s, o=o)
    return None


def _sequence_of(lines: Sequence[str], line: str, note_id: str) -> int:
    """인용한 줄의 전사 좌표(1부터)입니다. 같은 줄이 둘이거나 없으면 거절합니다."""
    found = [at for at, each in enumerate(lines, 1) if each == line]
    if len(found) != 1:
        raise ValueError(f"{note_id}: 인용한 줄이 전사에 {len(found)}번 있습니다: {line}")
    return found[0]


def _change(
    proposal_id: str, kind: str, revision: Revision, number: int, at: tuple[int, int]
) -> dict[str, Any]:
    """서버 `ProposalChangesResponse.changes` 의 행 하나입니다. `at` 은 (태어난 좌표, 이 판이 인용한 좌표) 입니다."""
    born, sequence = at
    closed = revision.operation == "RETRACT"
    return {
        "cursor": "",
        "operation": revision.operation,
        "proposalId": proposal_id,
        "revisions": [
            {
                "proposalId": proposal_id,
                "revision": number,
                "kind": kind,
                "status": "CLOSED" if closed else "OPEN",
                "closeReason": "RETRACTED" if closed else None,
                "content": revision.content,
                "createdSequence": born,
                "citations": [
                    {
                        "segmentId": f"00077{proposal_id[7:11]}{sequence:04d}",
                        "sequence": sequence,
                        "role": "RETRACTS" if closed else "SUPPORTS",
                        "metadata": {},
                    }
                ],
                "metadata": {},
            }
        ],
        "addedCitationsRevision": None,
        "addedCitations": [],
        "metadata": {},
    }


def _check_items(case: Case) -> None:
    """승인 항목 가운데 답 낱말이 든 내용은 손으로 심은 하나뿐이어야 합니다. 잡항목이 답을 흘리면 멈춥니다."""
    contents = {
        each["content"]
        for stub in case.knowledge
        for each in (stub.get("data") or {}).get("items", [])
    }
    for word in case.banned:
        if len(found := [each for each in contents if word in each]) > 1:
            raise ValueError(
                f"{case.case_id}: 승인 항목 여럿에 답 낱말 {word!r} 이 있습니다: {found}"
            )


def build(case: Case) -> dict[str, Any]:
    """케이스 JSON 한 벌입니다. 키 순서는 기존 합성 케이스와 같습니다."""
    _check_items(case)
    bodies: dict[str, Any] = {}
    hits: list[dict[str, Any]] = []
    feeds: dict[str, list[dict[str, Any]]] = {}
    for meeting in case.meetings:
        lines = _transcript(meeting, f"{case.case_id}/{meeting.note_id}")
        planted = {line for plant in meeting.plants for line in plant.lines}
        _check_filler(case, lines, planted)
        if meeting.proposals is not None:
            feeds[meeting.note_id] = _changes(case, meeting, lines, planted)
        hits.extend(
            {"noteId": meeting.note_id, "text": line, "startMs": at * LINE_INTERVAL_MS}
            for at, line in enumerate(lines)
            if any(line in plant.lines for plant in meeting.plants if plant.hit)
        )
        bodies[meeting.note_id] = {
            "title": meeting.title,
            "meetingStatus": meeting.status,
            "transcript": lines,
            "analysis": meeting.analysis,
        }
    raw: dict[str, Any] = {
        "name": case.name,
        "why": case.why,
        "profile": case.profile,
        "coverage": list(case.coverage),
    }
    if case.meetings and case.scoped:
        raw["noteIds"] = [each.note_id for each in case.meetings]
    raw["projectIds"] = list(case.project_ids)
    raw["workspace_notes"] = [
        {
            "noteId": each.note_id,
            "title": each.title,
            "meetingStatus": each.status,
            "createdAt": each.created,
            "hasAnalysis": each.analysis is not None,
        }
        for each in case.meetings
    ]
    raw["note_bodies"] = bodies
    raw["search_hits"] = hits
    if feeds:
        raw["proposal_changes"] = feeds
    raw["knowledge"] = list(case.knowledge)
    raw["turns"] = list(case.turns)
    if case.integrations:
        raw["integrations"] = list(case.integrations)
        raw["external"] = list(case.external)
    return raw


def _dump(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def write(cases: Sequence[Case]) -> None:
    """샘플·기대값·색인을 씁니다. 이 데이터셋 폴더의 옛 케이스 파일을 먼저 지워 지운 케이스가 남지 않습니다."""
    samples = DATASETS / "samples" / NAME
    (samples / "expect").mkdir(parents=True, exist_ok=True)
    for stale in [*samples.glob("*.json"), *(samples / "expect").glob("*.json")]:
        stale.unlink()
    rows = []
    for case in cases:
        content = _dump(build(case))
        (samples / f"{case.case_id}.json").write_bytes(content)
        expect = {"case_id": case.case_id, **case.expect}
        (samples / "expect" / f"{case.case_id}.json").write_bytes(_dump(expect))
        rows.append(
            {
                "case_id": case.case_id,
                "content_sha": hashlib.sha256(content).hexdigest(),
                "profile": case.profile,
                "turn_count": len(case.turns),
                "coverage": list(case.coverage),
                "polarity": case.polarity,
                "has_expect": True,
            }
        )
    index = DATASETS / "index" / NAME
    index.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    (index / "case.jsonl").write_text(text, encoding="utf-8")


def main() -> None:
    write(CASES)


if __name__ == "__main__":
    main()

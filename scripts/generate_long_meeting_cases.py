"""긴 회의 합성 데이터셋 `synthetic-long-meeting-cases-24` 와 합본 `chat-agent-pool-201` 을 다시 씁니다.

근거 방식(`context: scoped`·`index`·`auto`)을 가르려면 범위 회의록이 `scoped_transcript_chars` 를 크게 넘어야
합니다. 그만한 전사를 손으로 쓸 수 없어서, 답이 걸린 줄(심은 줄)만 손으로 쓰고 나머지는 주제별 낱말과 문장
틀을 시드로 섞은 잡담으로 채웁니다. 잡담에는 숫자를 넣지 않고 케이스마다 답 낱말이 들어가지 않는지 확인합니다.
같은 입력이면 같은 바이트가 나와 색인의 `content_sha` 가 그대로입니다.

카드(`datasets/cards/*.yaml`)는 리뷰 처리와 문형 빈도를 사람이 적어 손으로 고칩니다.
"""

import hashlib
import json
import random
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from scripts.long_meeting_cases import CASES
from scripts.long_meeting_vocab import (
    ASSIGNEES,
    CLAUSES,
    CLOSERS,
    ITEM_FORMS,
    OPENERS,
    REPLIES,
    SPEAKERS,
    TOPICS,
    Case,
    Meeting,
    Project,
    fill,
)

ROOT = Path(__file__).resolve().parents[1]
DATASETS = ROOT / "datasets"
NAME = "synthetic-long-meeting-cases-24"
POOL = "chat-agent-pool-201"
BASE_POOL = "chat-agent-pool-177"
LINE_INTERVAL_MS = 30000
"""대역이 전사 줄마다 늘리는 시각(`benchmarks/settings.yml` 의 `note_line_interval_ms`)과 같아야 검색 hit 의
시각이 노트 전사와 맞습니다."""

APPROVAL_VERSION = 7
PAGE_ITEMS = 30
"""승인 항목 첫 페이지 크기입니다. 턴 앞에 싣는 수(`knowledge_index_items`)와 같게 둡니다."""


def _filler(rng: random.Random, subjects: Sequence[str], speaker: str) -> str:
    if rng.random() < 0.10:
        return rng.choice(REPLIES)
    s, o = rng.sample(list(subjects), 2)
    other = rng.choice([p for p in SPEAKERS if p != speaker])
    text = rng.choice(OPENERS) + fill(rng.choice(CLAUSES), s=s, o=o, p=other)
    if rng.random() < 0.5:
        s2, o2 = rng.sample(list(subjects), 2)
        text += " " + fill(rng.choice(CLAUSES), s=s2, o=o2, p=other)
    return text + rng.choice(CLOSERS)


def _transcript(meeting: Meeting, seed: str) -> list[str]:
    if meeting.short_lines:
        return list(meeting.short_lines)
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
    """심은 줄 밖에 답 낱말이 없는지 봅니다. 잡담이 답이나 반대 값을 흘리면 케이스가 무너집니다."""
    for line in lines:
        if line in planted:
            continue
        if hit := next((word for word in case.banned if word in line), None):
            raise ValueError(f"{case.case_id}: 잡담에 답 낱말 {hit!r} 이 섞였습니다: {line}")


def _note_body(case: Case, meeting: Meeting) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    lines = _transcript(meeting, f"{case.case_id}/{meeting.note_id}")
    planted = {line for plant in meeting.plants for line in plant.lines}
    _check_filler(case, lines, planted | set(meeting.short_lines))
    hits = [
        {"noteId": meeting.note_id, "text": line, "startMs": at * LINE_INTERVAL_MS}
        for at, line in enumerate(lines)
        if any(line in plant.lines for plant in meeting.plants if plant.hit)
    ]
    body = {
        "title": meeting.title,
        "meetingStatus": "ENDED",
        "transcript": lines,
        "analysis": meeting.analysis,
    }
    return body, hits


def _item(number: int, kind: str, content: str, *, owner: str | None = None) -> dict[str, Any]:
    task = kind == "ACTION_ITEM"
    return {
        "reference": {"type": "APPROVED", "itemId": _item_id(number), "revision": 1},
        "kind": kind,
        "content": content,
        "current": True,
        "taskStatus": "OPEN" if task else None,
        "assignee": {"type": "USER", "id": ASSIGNEES[owner], "name": owner}
        if task and owner
        else None,
        "due": "2026-10-30" if task else None,
        "evidence": [_evidence_id(number)],
    }


def _item_id(number: int) -> str:
    return f"0000006400{number:03d}"


def _evidence_id(number: int) -> str:
    return f"0000006410{number:03d}"


def _knowledge(case: Case, project: Project) -> list[dict[str, Any]]:
    rng = random.Random(case.case_id)  # noqa: S311 — 재현용 시드 표본입니다
    items: list[dict[str, Any]] = []
    for number in range(1, project.total + 1):
        if number in project.planted:
            kind, content = project.planted[number]
            items.append(_item(number, kind, content, owner=rng.choice(SPEAKERS)))
            continue
        kind, form = ITEM_FORMS[(number - 1) % len(ITEM_FORMS)]
        content = fill(form, s=project.subjects[(number - 1) % len(project.subjects)])
        if any(word in content for word in case.banned):
            raise ValueError(f"{case.case_id}: 잡항목에 답 낱말이 섞였습니다: {content}")
        items.append(_item(number, kind, content, owner=rng.choice(SPEAKERS)))
    first, rest = items[:PAGE_ITEMS], items[PAGE_ITEMS:]
    tasks = [each for each in items if each["kind"] == "ACTION_ITEM"]
    stubs: list[dict[str, Any]] = [
        _items_stub(project, {}, first, more=bool(rest)),
        _items_stub(
            project,
            {"afterItemId": _item_id(PAGE_ITEMS), "approvalVersion": str(APPROVAL_VERSION)},
            rest,
            more=False,
        ),
        _items_stub(project, {"kind": "ACTION_ITEM"}, tasks, more=False),
    ]
    for number, (speaker, line) in sorted(project.details.items()):
        stubs.append(_detail_stub(project, items[number - 1], speaker, line))
    return stubs


def _items_stub(
    project: Project, query: dict[str, str], items: list[dict[str, Any]], *, more: bool
) -> dict[str, Any]:
    return {
        "projectId": project.project_id,
        "path": "items",
        "query": query,
        "data": {
            "approvalVersion": APPROVAL_VERSION,
            "items": items,
            "hasMore": more,
            "nextAfterId": items[-1]["reference"]["itemId"] if more else None,
        },
    }


def _detail_stub(project: Project, item: dict[str, Any], speaker: str, line: str) -> dict[str, Any]:
    item_id = item["reference"]["itemId"]
    evidence = item["evidence"][0]
    return {
        "projectId": project.project_id,
        "path": f"items/{item_id}",
        "query": {},
        "data": {
            "approvalVersion": APPROVAL_VERSION,
            "item": item,
            "relations": {"items": [], "hasMore": False, "nextAfterId": None},
            "evidence": {
                "items": [
                    {
                        "id": evidence,
                        "noteId": "0000006499001",
                        "segmentId": evidence.replace("641", "642", 1),
                        "text": f"{speaker}: {line}",
                        "originalProposalRef": None,
                    }
                ],
                "hasMore": False,
                "nextAfterId": None,
            },
        },
    }


def build(case: Case) -> dict[str, Any]:
    """케이스 JSON 한 벌입니다. 키 순서는 기존 합성 케이스와 같습니다."""
    bodies: dict[str, Any] = {}
    hits: list[dict[str, Any]] = []
    for meeting in case.meetings:
        bodies[meeting.note_id], found = _note_body(case, meeting)
        hits.extend(found)
    raw: dict[str, Any] = {
        "name": case.name,
        "why": case.why,
        "profile": case.profile,
        "coverage": list(case.coverage),
    }
    if case.meetings:
        raw["noteIds"] = [each.note_id for each in case.meetings]
    if case.project:
        raw["projectIds"] = [case.project.project_id]
    raw["workspace_notes"] = [
        {
            "noteId": each.note_id,
            "title": each.title,
            "meetingStatus": "ENDED",
            "createdAt": each.created,
            "hasAnalysis": each.analysis is not None,
        }
        for each in case.meetings
    ]
    raw["note_bodies"] = bodies
    raw["search_hits"] = hits
    if case.project:
        raw["knowledge"] = _knowledge(case, case.project)
    raw["turns"] = list(case.turns)
    return raw


def _dump(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def write(cases: Sequence[Case]) -> None:
    """샘플·기대값·색인을 쓰고 합본에 링크를 겁니다. 두 폴더를 비우고 다시 써서 지운 케이스가 남지 않습니다."""
    samples = DATASETS / "samples" / NAME
    for folder in (samples, DATASETS / "samples" / POOL):
        shutil.rmtree(folder, ignore_errors=True)
    (samples / "expect").mkdir(parents=True)
    rows = []
    for case in cases:
        content = _dump(build(case))
        (samples / f"{case.case_id}.json").write_bytes(content)
        if case.expect is not None:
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
                "has_expect": case.expect is not None,
            }
        )
    _write_index(NAME, rows)
    _write_pool(rows)


def _write_index(name: str, rows: Sequence[dict[str, Any]]) -> None:
    folder = DATASETS / "index" / name
    folder.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    (folder / "case.jsonl").write_text(text, encoding="utf-8")


def _write_pool(rows: Sequence[dict[str, Any]]) -> None:
    """합본은 바탕 합본의 링크를 그대로 따라가고 새 케이스를 덧붙입니다."""
    base = DATASETS / "samples" / BASE_POOL
    pool = DATASETS / "samples" / POOL
    (pool / "expect").mkdir(parents=True, exist_ok=True)
    for sub in ("", "expect"):
        for link in sorted((base / sub).glob("*.json")):
            (pool / sub / link.name).symlink_to(link.readlink())
    for row in rows:
        case_id = row["case_id"]
        (pool / f"{case_id}.json").symlink_to(Path("..") / NAME / f"{case_id}.json")
        if row["has_expect"]:
            (pool / "expect" / f"{case_id}.json").symlink_to(
                Path("..") / ".." / NAME / "expect" / f"{case_id}.json"
            )
    base_rows = (DATASETS / "index" / BASE_POOL / "case.jsonl").read_text(encoding="utf-8")
    new_rows = "".join(
        json.dumps(
            {
                "case_id": row["case_id"],
                "content_sha": row["content_sha"],
                "source": NAME,
                "profile": row["profile"],
                "turn_count": row["turn_count"],
                "has_expect": row["has_expect"],
            },
            ensure_ascii=False,
        )
        + "\n"
        for row in rows
    )
    folder = DATASETS / "index" / POOL
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "case.jsonl").write_text(base_rows + new_rows, encoding="utf-8")


def main() -> None:
    write(CASES)


if __name__ == "__main__":
    main()

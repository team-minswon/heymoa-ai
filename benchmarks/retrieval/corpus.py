"""Holdout을 열지 않고 APP-600 retrieval pilot corpus를 조립합니다."""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

__all__ = ["CandidateDocument", "RetrievalCase", "load_app600_pilot"]


@dataclass(frozen=True, slots=True)
class CandidateDocument:
    candidate_id: str
    text: str
    source: str


@dataclass(frozen=True, slots=True)
class RetrievalCase:
    case_id: str
    query: str
    target_id: str
    source: str
    difficulty: str


def load_app600_pilot(
    repository: Path, tc39: Path, *, pool_size: int = 500
) -> tuple[tuple[RetrievalCase, ...], tuple[CandidateDocument, ...]]:
    """개발 gold와 고정 공개 회의 distractor를 하나의 candidate pool로 만듭니다."""
    live_cases, live_targets = _live_cases(repository)
    mixed_cases, mixed_targets = _mixed_cases(repository)
    cases = (*live_cases, *mixed_cases)
    targets = (*live_targets, *mixed_targets)
    if len({item.candidate_id for item in targets}) != len(targets):
        raise ValueError("pilot target candidate ID가 겹칩니다")
    needed = pool_size - len(targets)
    if needed < 0:
        raise ValueError("candidate pool이 gold target 수보다 작습니다")
    distractors = _tc39_distractors(tc39, needed)
    documents = (*targets, *distractors)
    if len(documents) != pool_size:
        raise ValueError(f"candidate pool {pool_size}건을 만들지 못했습니다")
    return tuple(cases), tuple(documents)


def _live_cases(repository: Path) -> tuple[list[RetrievalCase], list[CandidateDocument]]:
    root = repository / "datasets/samples/synthetic-live-meetings-22"
    cases: list[RetrievalCase] = []
    targets: list[CandidateDocument] = []
    for expectation_path in sorted((root / "expect").glob("*.json")):
        expectation = json.loads(expectation_path.read_text(encoding="utf-8"))
        session = json.loads((root / f"{expectation_path.stem}.json").read_text(encoding="utf-8"))
        utterances = {item["sequence"]: item["text"] for item in session["utterances"]}
        state: dict[str, str] = {}
        for event in expectation["events"]:
            proposal_id = event["proposal_id"]
            operation = event["operation"]
            if operation != "CREATE" and proposal_id in state:
                case_id = f"live:{expectation_path.stem}:{event['at_sequence']}:{proposal_id}"
                target_id = f"gold:{case_id}"
                cases.append(
                    RetrievalCase(
                        case_id,
                        utterances[event["at_sequence"]],
                        target_id,
                        "synthetic-live-meetings-22",
                        operation.lower(),
                    )
                )
                targets.append(CandidateDocument(target_id, state[proposal_id], "dev-synthetic"))
            state[proposal_id] = " ".join(event["must_mention"])
    return cases, targets


def _mixed_cases(repository: Path) -> tuple[list[RetrievalCase], list[CandidateDocument]]:
    path = repository / "tests/evaluation/retrieval/cases/mixed-workspace.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    notes = {note["noteId"]: " ".join(note["segments"]) for note in raw["notes"]}
    cases: list[RetrievalCase] = []
    targets: list[CandidateDocument] = []
    for index, query in enumerate(raw["queries"], start=1):
        case_id = f"mixed:{index:02d}"
        target_id = f"gold:{case_id}"
        cases.append(
            RetrievalCase(case_id, query["q"], target_id, "mixed-workspace", "human-query")
        )
        targets.append(CandidateDocument(target_id, notes[query["expect"]], "curated-korean"))
    return cases, targets


def _tc39_distractors(root: Path, limit: int) -> list[CandidateDocument]:
    if not (root / ".git").exists():
        raise ValueError("TC39 source repository가 없습니다")
    found: list[CandidateDocument] = []
    seen: set[str] = set()
    for path in sorted((root / "meetings").glob("**/*.md")):
        if path.name.lower() in {"readme.md", "toc.md"}:
            continue
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            text = _clean_markdown(raw)
            if not 40 <= len(text) <= 500 or text in seen:
                continue
            seen.add(text)
            digest = hashlib.sha256(text.encode()).hexdigest()[:20]
            found.append(CandidateDocument(f"tc39:{digest}", text, "tc39-public"))
            if len(found) == limit:
                return found
    raise ValueError(f"TC39 distractor가 {limit}건보다 적습니다")


def _clean_markdown(value: str) -> str:
    value = re.sub(r"`([^`]*)`", r"\1", value.strip())
    value = re.sub(r"^\s*(?:[-*#>]+|\d+[.)])\s*", "", value)
    value = re.sub(r"\[([^]]+)]\([^)]+\)", r"\1", value)
    return " ".join(value.split())

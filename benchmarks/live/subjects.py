"""실시간 기록 한 줄을 등급·주장 판정 단위로 풉니다."""

import json
from typing import Any

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.experiment.definition import Workflow
from benchmarks.grading.claims.model_io.inputs import (
    EvidenceScope,
    Numbered,
    SourceText,
    Span,
    Statements,
)
from benchmarks.grading.models.judge import Subject
from benchmarks.grading.models.judge_text import LiveSubjectText
from benchmarks.grading.subjects import utterance_line


def live_subjects(
    row: dict[str, Any], session: TranscriptSession, *, context_lines: int, text: LiveSubjectText
) -> tuple[Subject, ...]:
    """성공한 배치마다 앞 발화·현재 발화와 변경을 판정 단위로 묶습니다."""
    lines = {line.sequence: line for line in session.utterances}
    subjects = []
    for batch in row.get("batches", []):
        if "error" in batch:
            continue
        first, last = batch["from"], batch["to"]
        before = [lines[n] for n in range(max(1, first - context_lines), first) if n in lines]
        current = [lines[n] for n in range(first, last + 1) if n in lines]
        context = (
            f"{text.before}\n"
            + ("\n".join(_line(line, text) for line in before) or text.nothing)
            + f"\n\n{text.batch}\n"
            + "\n".join(_line(line, text) for line in current)
        )
        changes = "\n".join(_change(change, text) for change in batch["changes"]) or text.no_changes
        dropped = text.dropped.format(count=batch["drops"])
        subjects.append(Subject(f"batch-{first}-{last}", context, f"{changes}\n{dropped}"))
    return tuple(subjects)


def live_statements(row: dict[str, Any], session: TranscriptSession) -> tuple[Statements, ...]:
    """내용 있는 변경을 원천으로, 배치 끝까지의 전사를 근거로 풉니다."""
    lines = sorted(session.utterances, key=lambda line: line.sequence)
    units = []
    for batch in row.get("batches", []):
        changes = [change for change in batch.get("changes", ()) if _change_content(change)]
        if "error" in batch or not changes:
            continue
        heard = tuple(
            Numbered(line.sequence, f"{line.speaker or '화자 미상'}: {line.text}")
            for line in lines
            if line.sequence <= batch["to"]
        )
        span = Span(heard[0].number, heard[-1].number) if heard else None
        sources = tuple(
            SourceText(f"change-{n}", (Numbered(1, _change_content(change)),))
            for n, change in enumerate(changes, 1)
        )
        citations = {
            (f"change-{n}", 1): tuple(
                sorted({citation["utterance"]["sequence"] for citation in change["citations"]})
            )
            for n, change in enumerate(changes, 1)
        }
        unit = f"batch-{batch['from']}-{batch['to']}"
        units.append(
            Statements(unit, sources, Workflow.LIVE, EvidenceScope(span, span), heard, citations)
        )
    return tuple(units)


def _line(line: Any, text: LiveSubjectText) -> str:
    return utterance_line(line.sequence, line.speaker or text.unknown_speaker, line.text)


def _change(change: dict[str, Any], text: LiveSubjectText) -> str:
    target = change.get("target") or {}
    content = change.get("content") or target.get("content", "")
    citations = json.dumps(change.get("citations", []), ensure_ascii=False)
    return f"- {change['operation']} {change.get('kind') or ''}: {content} ({text.evidence}: {citations})"


def _change_content(change: dict[str, Any]) -> str:
    content: str = change.get("content") or (change.get("target") or {}).get("content") or ""
    return content

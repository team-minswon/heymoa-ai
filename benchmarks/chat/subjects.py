"""채팅 기록 한 줄을 등급·주장 판정 단위로 풉니다."""

import json
from typing import Any

from benchmarks.chat.cases import ChatCase
from benchmarks.experiment.definition import Workflow
from benchmarks.grading.claims.model_io.inputs import (
    EvidenceScope,
    Exchange,
    Numbered,
    SourceText,
    Span,
    Statements,
)
from benchmarks.grading.models.judge import Subject


def chat_subjects(row: dict[str, Any], case: ChatCase) -> tuple[Subject, ...]:
    """턴마다 앞 질문과 실제 근거·도구 인자를 함께 보여 줍니다."""
    subjects = []
    for index, (turn, run) in enumerate(zip(case.turns, row.get("turns", []), strict=False)):
        asked = "\n".join(f"- {earlier.user}" for earlier in case.turns[:index]) or "없음"
        evidence = "\n---\n".join(run["contexts"]) or "없음"
        tools = json.dumps(run.get("tool_args", {}), ensure_ascii=False) if run["tools"] else "없음"
        subjects.append(
            Subject(
                f"turn-{index + 1}",
                f"## 앞 질문\n{asked}\n\n## 모델이 받은 근거\n{evidence}",
                f"질문: {turn.user}\n답: {run['answer']}\n부른 도구와 인자: {tools}",
            )
        )
    return tuple(subjects)


def chat_statements(row: dict[str, Any], case: ChatCase) -> tuple[Statements, ...]:
    """내용 있는 답을 줄 단위 주장과 그 턴의 근거 범위로 풉니다."""
    runs: list[dict[str, Any]] = row.get("turns", [])
    units = []
    for index, run in enumerate(runs):
        answer = [line for line in run["answer"].splitlines() if line.strip()]
        if not answer:
            continue
        evidence = tuple(Numbered(n, text) for n, text in enumerate(run["contexts"], 1))
        span = Span(1, len(evidence)) if evidence else None
        earlier = zip(case.turns[:index], runs[:index], strict=False)
        history = tuple(Exchange(turn.user, previous["answer"]) for turn, previous in earlier)
        lines = tuple(Numbered(n, text) for n, text in enumerate(answer, 1))
        units.append(
            Statements(
                f"turn-{index + 1}",
                (SourceText("answer", lines),),
                Workflow.CHAT,
                EvidenceScope(span, span),
                evidence,
                history=history,
            )
        )
    return tuple(units)

"""채팅 기록 한 줄을 등급·주장 판정 단위로 풉니다."""

import json
import re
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

_LABELED = re.compile(r"^(?:#{1,3} |- )\[[NPKRED]\d+\]")
"""번호표가 머리에 붙은 줄입니다. 범위 블록의 `### [N1]`, 목록·검색 결과의 `- [N1]` 입니다."""


def chat_subjects(row: dict[str, Any], case: ChatCase) -> tuple[Subject, ...]:
    """턴마다 앞 질문과 답, 실제 근거, 부른 도구를 맥락으로 보여 줍니다.

    부른 도구는 산출이 아니라 맥락에 둡니다. 도구 효율은 등급이 아니라 규칙 층이 셉니다.
    """
    runs: list[dict[str, Any]] = row.get("turns", [])
    subjects = []
    for index, (turn, run) in enumerate(zip(case.turns, runs, strict=False)):
        earlier = zip(case.turns[:index], runs[:index], strict=False)
        history = "\n".join(f"- 질문: {t.user}\n  답: {r['answer']}" for t, r in earlier) or "없음"
        evidence = "\n---\n".join(run["contexts"]) or "없음"
        tools = json.dumps(run.get("tool_args", {}), ensure_ascii=False) if run["tools"] else "없음"
        pending = run.get("approval_pending")
        waiting = f"\n승인 대기로 끝남: {pending}" if pending else ""
        subjects.append(
            Subject(
                f"turn-{index + 1}",
                f"## 앞 질문과 답\n{history}\n\n## 모델이 받은 근거\n{evidence}\n\n"
                f"## 부른 도구와 인자\n{tools}",
                f"질문: {turn.user}\n답: {run['answer']}{waiting}",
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
        pieces = [piece for context in run["contexts"] for piece in _labeled_pieces(context)]
        evidence = tuple(Numbered(n, text) for n, text in enumerate(pieces, 1))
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


def _labeled_pieces(context: str) -> list[str]:
    """근거 하나를 번호표 머리 단위로 쪼갭니다. 첫 머리 앞의 글은 따로 한 조각입니다.

    한 조각에 회의록이 여럿이면 `[N2]` 를 가리킨 인용과 `[N1]` 을 가리킨 인용이 같은 조각이 되어
    회의록을 잘못 가리킨 인용을 못 가립니다.
    """
    pieces: list[list[str]] = [[]]
    for line in context.splitlines():
        if _LABELED.match(line) and pieces[-1]:
            pieces.append([])
        pieces[-1].append(line)
    return [text for piece in pieces if (text := "\n".join(piece).strip())]

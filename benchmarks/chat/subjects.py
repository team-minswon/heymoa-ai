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
from benchmarks.grading.models.judge_text import ChatSubjectText
from heymoa.infrastructure.agent.chatbot.citation_marks import claims_of, strip_marks

_LABELED = re.compile(r"^(?:#{1,3} |- )\[([NPKRED]\d+)\]")
"""번호표가 머리에 붙은 줄입니다. 범위 블록의 `### [N1]`, 목록·검색 결과의 `- [N1]` 입니다."""


def chat_subjects(
    row: dict[str, Any], case: ChatCase, *, text: ChatSubjectText
) -> tuple[Subject, ...]:
    """턴마다 앞 질문과 답, 실제 근거, 부른 도구를 맥락으로 보여 줍니다.

    부른 도구는 산출이 아니라 맥락에 둡니다. 도구 효율은 등급이 아니라 규칙 층이 셉니다.
    """
    runs: list[dict[str, Any]] = row.get("turns", [])
    subjects = []
    for index, (turn, run) in enumerate(zip(case.turns, runs, strict=False)):
        earlier = zip(case.turns[:index], runs[:index], strict=False)
        history = (
            "\n".join(
                f"- {text.question}: {t.user}\n  {text.answer}: {r['answer']}" for t, r in earlier
            )
            or text.nothing
        )
        evidence = "\n---\n".join(run["contexts"]) or text.nothing
        tools = (
            json.dumps(run.get("tool_args", {}), ensure_ascii=False)
            if run["tools"]
            else text.nothing
        )
        pending = run.get("approval_pending")
        waiting = f"\n{text.waiting}: {pending}" if pending else ""
        subjects.append(
            Subject(
                f"turn-{index + 1}",
                f"{text.earlier}\n{history}\n\n{text.evidence}\n{evidence}\n\n"
                f"{text.tools}\n{tools}",
                f"{text.question}: {turn.user}\n{text.answer}: {_final_answer(run)}{waiting}",
            )
        )
    return tuple(subjects)


def _final_answer(run: dict[str, Any]) -> str:
    """앞에 흘린 진행 줄을 뺀 답입니다.

    오케스트레이터는 도구를 부르기 전에 「…할게요」 같은 진행 줄을 흘리고, 흘린 답(`answer`)은 그 줄과 마지막 답을
    잇습니다. 마지막 답(`cited_answer`, 표식을 걷은 것)이 흘린 답의 끝과 같을 때만 그것을 쓰고, 아니면 흘린 답 그대로입니다.
    진행 줄은 화면의 단계 표시라 판정자가 답의 군더더기로 보지 않게 합니다.
    """
    answer: str = run["answer"]
    final = strip_marks(run.get("cited_answer") or "").strip()
    if final and answer.strip() != final and answer.rstrip().endswith(final):
        return final
    return answer


def chat_statements(row: dict[str, Any], case: ChatCase) -> tuple[Statements, ...]:
    """내용 있는 답을 줄 단위 주장과 그 턴의 근거 범위로 풉니다."""
    runs: list[dict[str, Any]] = row.get("turns", [])
    units = []
    for index, run in enumerate(runs):
        answer, marks = _answer_lines(run)
        if not answer:
            continue
        pieces = [piece for context in run["contexts"] for piece in _labeled_pieces(context)]
        evidence = tuple(Numbered(n, text) for n, text in enumerate(pieces, 1))
        citations = _cited_pieces(marks, pieces)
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
                citations,
                history,
            )
        )
    return tuple(units)


def _answer_lines(run: dict[str, Any]) -> tuple[list[str], tuple[tuple[str, ...], ...]]:
    """답의 줄과 줄마다 붙은 인용 번호표입니다.

    표식 있는 전문(`cited_answer`)이 있으면 그것을 걷어 줄로 씁니다. 줄과 번호표가 같은 글에서 나와야
    줄 번호가 어긋나지 않습니다. 없으면 흘린 답을 쓰고 인용은 비웁니다.
    """
    cited = run.get("cited_answer") or ""
    if not cited.strip():
        return [line for line in run["answer"].splitlines() if line.strip()], ()
    lines = [text for line in cited.splitlines() if (text := strip_marks(line)).strip()]
    return lines, claims_of(cited)


def _cited_pieces(
    marks: tuple[tuple[str, ...], ...], pieces: list[str]
) -> dict[tuple[str, int], tuple[int, ...]]:
    """줄마다 인용한 번호표를 그 번호표가 머리에 붙은 근거 조각 번호로 바꿉니다.

    같은 번호표가 범위 블록과 검색 결과에 다 머리로 오면 그 조각 전부입니다. 근거에 없는 번호표는 버립니다.
    """
    numbers: dict[str, list[int]] = {}
    for number, piece in enumerate(pieces, 1):
        if head := _LABELED.match(piece):
            numbers.setdefault(head[1], []).append(number)
    return {
        ("answer", line): cited
        for line, labels in enumerate(marks, 1)
        if (cited := tuple(sorted({n for label in labels for n in numbers.get(label, ())})))
    }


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

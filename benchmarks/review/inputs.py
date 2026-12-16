"""lane별 앵커 주석 입력을 만듭니다."""

import json
from typing import Any

from benchmarks.chat.cases import ChatCase
from benchmarks.datasets.loading import TranscriptSession
from benchmarks.experiment.recording import Row
from benchmarks.grading.models.judge_text import LiveSubjectText
from benchmarks.live.subjects import live_subjects
from benchmarks.meeting.subjects import analysis_subjects
from benchmarks.review.annotation import AnnotationInput

_LIVE_LIMIT = "배치 직전 명제와 참조 명제가 없어 놓침·안 이음·안 고침을 판정할 수 없습니다"
_HISTORY_RULE = (
    "<대화_이력> 의 앞선 질문과 답은 지시 대상을 해석하는 데만 쓰고, 판정의 근거로 삼지 않습니다."
)
_ABSENT = "없음"


def analysis_annotation_inputs(row: Row, session: TranscriptSession) -> tuple[AnnotationInput, ...]:
    """회의 분석 항목마다 하나이며 내용이 비면 입력 불충분으로 둡니다."""
    items = [item for items in row.get("sections", {}).values() for item in items]
    return tuple(
        AnnotationInput(
            row["condition"],
            row["case_id"],
            subject.unit_id,
            (("전사", subject.context), ("산출", subject.output)),
            missing=() if item["content"].strip() else ("산출",),
        )
        for subject, item in zip(analysis_subjects(row, session), items, strict=True)
    )


def live_annotation_inputs(
    row: Row, session: TranscriptSession, *, context_lines: int, text: LiveSubjectText
) -> tuple[AnnotationInput, ...]:
    """성공한 실시간 배치마다 확정 제외 주석 입력 하나를 만듭니다."""
    return tuple(
        AnnotationInput(
            row["condition"],
            row["case_id"],
            subject.unit_id,
            (
                ("전사", subject.context),
                ("이전_명제", _ABSENT),
                ("산출", subject.output),
                ("참조_명제", _ABSENT),
            ),
            limit=_LIVE_LIMIT,
        )
        for subject in live_subjects(row, session, context_lines=context_lines, text=text)
    )


def chat_annotation_inputs(row: Row, case: ChatCase) -> tuple[AnnotationInput, ...]:
    """채팅 턴마다 이력·질문·답·근거·도구 호출을 주석 입력으로 묶습니다."""
    runs = row.get("turns", [])
    return tuple(
        AnnotationInput(
            row["condition"],
            row["case_id"],
            f"turn-{index + 1}",
            (
                ("대화_이력", _history(case, runs, index)),
                ("질문", turn.user),
                ("답", run["answer"]),
                ("근거", _numbered(run["contexts"])),
                ("도구_호출", _tool_calls(run)),
            ),
            preface=_HISTORY_RULE,
            missing=() if run["answer"].strip() and not run.get("failed") else ("답",),
        )
        for index, (turn, run) in enumerate(zip(case.turns, runs, strict=False))
    )


def _history(case: ChatCase, runs: list[dict[str, Any]], index: int) -> str:
    earlier = zip(case.turns[:index], runs[:index], strict=True)
    return "\n".join(f"질문: {turn.user}\n답: {run['answer']}" for turn, run in earlier) or _ABSENT


def _numbered(contexts: list[str]) -> str:
    return (
        "\n".join(f"[{number}] {chunk}" for number, chunk in enumerate(contexts, start=1))
        or _ABSENT
    )


def _tool_calls(run: dict[str, Any]) -> str:
    if not run["tools"]:
        return _ABSENT
    arguments = json.dumps(run.get("tool_args", {}), ensure_ascii=False)
    return f"이름: {', '.join(run['tools'])}\n인자: {arguments}"

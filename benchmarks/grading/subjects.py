"""실행 기록 한 줄을 판정 단위로 풉니다. 자리마다 단위와 판정자가 볼 맥락이 다릅니다."""

import json
from typing import Any

from benchmarks.chat.case import ChatCase
from benchmarks.datasets.loading import TranscriptSession
from benchmarks.datasets.restore import segment_id_of
from benchmarks.grading.judge import Subject

__all__ = ["analysis_subjects", "chat_subjects", "live_subjects"]

_SECTION_LABELS = {"overview": "개요", "action_items": "할 일", "decisions": "결정"}

_LIVE_CONTEXT_LINES = 8
"""실시간 배치를 판정할 때 앞에 보여 줄 발화 수입니다. 판정자가 배치만 보면 앞말을 받는 발화를 못 읽습니다."""


def analysis_subjects(row: dict[str, Any], session: TranscriptSession) -> tuple[Subject, ...]:
    """회의 분석 항목마다 하나입니다. 맥락은 번호를 붙인 전사이고 근거는 그 번호로 보입니다.

    근거가 세그먼트 id 라 번호로 바꿔 줍니다. id 그대로 두면 판정자가 어느 줄인지 못 짚어서
    근거 등급을 추측으로 매깁니다.
    """
    lines = sorted(session.utterances, key=lambda line: line.sequence)
    numbers = {
        segment_id_of(session.session_id, line.sequence).to_string(): line.sequence
        for line in lines
    }
    transcript = "\n".join(_line(line) for line in lines)
    context = f"참여자: {', '.join(session.participants) or '알 수 없음'}\n\n{transcript}"
    return tuple(
        Subject(
            f"{section}-{index}",
            context,
            f"[{_SECTION_LABELS.get(section, section)}] {item['content']}\n"
            f"근거 줄: {_cited(item['evidence'], numbers)}",
        )
        for section, items in row.get("sections", {}).items()
        for index, item in enumerate(items)
    )


def _line(line: Any) -> str:
    return f"[{line.sequence}] {line.speaker or '화자 미상'}: {line.text}"


def _cited(evidence: list[str], numbers: dict[str, int]) -> str:
    cited = sorted(numbers[segment] for segment in evidence if segment in numbers)
    return ", ".join(f"[{number}]" for number in cited) or "없음"


def chat_subjects(row: dict[str, Any], case: ChatCase) -> tuple[Subject, ...]:
    """턴마다 하나입니다. 맥락은 앞 턴의 질문과 그 턴까지 모델이 실제로 받은 근거입니다.

    부른 도구는 인자까지 보여 줍니다. 이름만 보이면 핵심어 없는 인자로 부른 호출을 판정자가 못 가립니다.
    """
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


def live_subjects(row: dict[str, Any], session: TranscriptSession) -> tuple[Subject, ...]:
    """실시간 배치마다 하나입니다. 맥락은 앞 발화 몇 줄과 배치 발화이고, 산출은 그 배치의 변경입니다.

    분류기가 실패한 배치는 뺍니다. 그것은 실패율로 셉니다.
    """
    lines = {line.sequence: line for line in session.utterances}
    subjects = []
    for batch in row.get("batches", []):
        if "error" in batch:
            continue
        first, last = batch["from"], batch["to"]
        before = [lines[n] for n in range(max(1, first - _LIVE_CONTEXT_LINES), first) if n in lines]
        current = [lines[n] for n in range(first, last + 1) if n in lines]
        context = (
            "## 앞 발화\n"
            + ("\n".join(_line(line) for line in before) or "없음")
            + "\n\n## 이번 배치\n"
            + "\n".join(_line(line) for line in current)
        )
        changes = "\n".join(_change(change) for change in batch["changes"]) or "변경 없음"
        subjects.append(
            Subject(
                f"batch-{first}-{last}",
                context,
                f"{changes}\n계약을 어겨 버린 출력: {batch['drops']}건",
            )
        )
    return tuple(subjects)


def _change(change: dict[str, Any]) -> str:
    target = change.get("target") or {}
    content = change.get("content") or target.get("content", "")
    citations = json.dumps(change.get("citations", []), ensure_ascii=False)
    return f"- {change['operation']} {change.get('kind') or ''}: {content} (근거: {citations})"

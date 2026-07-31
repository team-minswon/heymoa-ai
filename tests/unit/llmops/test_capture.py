"""eval의 채점 근거가 **모델이 실제로 본 것**인가.

eval 자체는 과금돼서 기본 실행에서 빠집니다(`-m eval`). 그래서 근거를 뽑는 로직만
여기서 따로 봅니다 — 이 부분이 틀리면 정상 답이 오탐 실패하거나 환각이 통과합니다.
"""

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from tests.evaluation.chatbot.evidence import evidence

SYSTEM = "# 노트: 배포 회의\n\n## 전사\n스크립트를 고치기로 했습니다"
TOOL = "- `0NOTE1` 배포 회의 (2026-07-01, ENDED, 요약 있음)"


def _messages() -> list[object]:
    return [
        SystemMessage(SYSTEM),
        HumanMessage("무엇을 정했나요"),
        AIMessage("확인해 보겠습니다"),
        ToolMessage(TOOL, tool_call_id="c1", name="notes_list"),
    ]


def test_주입된_컨텍스트를_근거로_잡는다() -> None:
    """`WholeNote`·`NoteIndex`가 넣은 것은 시스템 프롬프트로 들어옵니다."""
    assert SYSTEM in list(evidence(_messages()))


def test_도구_결과를_근거로_잡는다() -> None:
    """**도구가 자르거나 포맷을 바꿔도 여기 그대로 옵니다.** 그것이 이 방식의 요점입니다."""
    assert TOOL in list(evidence(_messages()))


def test_유저_질문과_모델_답은_근거가_아니다() -> None:
    """질문은 채점 대상이고 답은 산출물입니다. 근거로 세면 자기 답으로 자기를 정당화합니다."""
    found = list(evidence(_messages()))

    assert not [text for text in found if "무엇을 정했나요" in text or "확인해 보겠습니다" in text]


def test_잘린_결과는_잘린_채로_잡힌다() -> None:
    """자르기 전 전문을 잡으면 **모델이 못 본 뒤쪽이 근거로 인정돼 환각이 통과합니다** (APP-179)."""
    clipped = "앞부분만 남았습니다"
    found = list(evidence([ToolMessage(clipped, tool_call_id="c1", name="notes_read")]))

    assert found == [clipped]

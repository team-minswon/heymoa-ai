"""화면에 나간 줄에 사용자가 모르는 말이 몇 번 섞였는지 셉니다(APP-848). 내부 번호는 이름으로 바꿉니다(APP-928).

1차 책임은 지시문입니다. 세는 값은 그 지시가 지켜지는지를 운영에서 보는 자리이고, 번호를 이름으로 바꾸는
것은 지시가 어겨졌을 때의 그물입니다. 내부 말(「전사」 같은 것)은 세기만 하고 고치지 않습니다 — 문장에서
바꿔 넣을 자리를 기계로 정할 수 없습니다.
"""

import re
from typing import Any

from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.infrastructure.agent.chatbot.citation_marks import strip_marks
from heymoa.infrastructure.agent.chatbot.visible_text import to_visible_text

__all__ = [
    "INTERNAL_TERMS",
    "NARRATION",
    "narration_paragraph",
    "count_internal_terms",
    "count_reference_numbers",
    "rename_reference_numbers",
]

INTERNAL_TERMS = ("전사", "명제", "걸음", "홉", "후보 구간")
"""사용자 화면에 쓰지 않는 말입니다. 화면 말은 「스크립트」·「요약」입니다(APP-848 사용자 결정)."""

_REFERENCE_NUMBER = re.compile(r"(?<![0-9A-Za-z])[NPKRED]\d+(?![0-9A-Za-z])")


def count_reference_numbers(text: str, references: ChatReferences) -> int:
    """번호표에 있는 근거 번호(N·P·K·R·E·D)가 몇 번 나왔나. 표에 없는 같은 꼴은 사용자가 쓴 말일 수 있어 안 셉니다."""
    return sum(1 for found in _REFERENCE_NUMBER.findall(text) if references.resolves(found))


def rename_reference_numbers(text: str, references: ChatReferences) -> str:
    """번호표에 있는 근거 번호를 화면 이름으로 바꿉니다. 「N95」·「E2E」처럼 표에 없는 꼴은 그대로 둡니다."""

    def swap(match: re.Match[str]) -> str:
        label = match.group(0)
        return references.screen_name(label) if references.resolves(label) else label

    return _REFERENCE_NUMBER.sub(swap, text)


_PARTICLES = (
    "에서",
    "으로",
    "까지",
    "부터",
    "마다",
    "처럼",
    "이나",
    "은",
    "는",
    "이",
    "가",
    "을",
    "를",
    "의",
    "에",
    "로",
    "과",
    "와",
    "도",
    "만",
    "씩",
    "나",
)
"""내부 말 뒤에 붙어도 그 말로 세는 조사입니다. 「에서는」처럼 겹쳐 붙어도 받습니다. 긴 것을 앞에 둡니다."""

_INTERNAL_TERM = re.compile(
    r"(?<![가-힣])(?:" + "|".join(map(re.escape, INTERNAL_TERMS)) + r")([가-힣]*)"
)
"""내부 말과 그 뒤에 붙은 한글 묶음입니다. 묶음이 조사뿐일 때만 셉니다(`_is_particles`)."""


def count_internal_terms(text: str) -> int:
    """한 낱말인 내부 말만 셉니다. 조사는 받고, 「안전사고」·「걸음마」·「전사자」처럼 다른 낱말의 일부는 안 셉니다."""
    return sum(1 for rest in _INTERNAL_TERM.findall(text) if _is_particles(rest))


def _is_particles(rest: str) -> bool:
    """앞에서부터 가장 긴 조사를 떼어 다 떨어지나 봅니다. 되돌아가지 않아 모델 출력이 길어도 선형입니다."""
    while rest:
        particle = next((each for each in _PARTICLES if rest.startswith(each)), None)
        if particle is None:
            return False
        rest = rest[len(particle) :]
    return True


NARRATION = "narration"
"""탐색 agent 의 답(`ToolMessage.additional_kwargs`)에 싣는 계획 문장 목록입니다. 스트림과 저장되는 답이 같은 것을 씁니다."""


def narration_paragraph(before: str, content: Any, references: ChatReferences) -> str:
    """도구를 부르기 전 계획 문장을 답에 덧붙일 문단입니다. 이미 흘린 같은 문장이면 빈 글입니다.

    스트림(`stream/events.py`)과 저장되는 답(`TURN_CONTENT`)이 이것 하나로 같은 글을 만듭니다. 승인으로 턴이
    끊기면 재개 조각이 `TURN_CONTENT` 를 이어 받으므로 둘이 갈리면 저장되는 답이 흘린 토큰과 달라집니다.
    """
    text = rename_reference_numbers(strip_marks(to_visible_text(content)), references).strip()
    if not text or text in before:
        return ""
    if not before or before.endswith("\n\n"):
        lead = ""
    else:
        lead = "\n" if before.endswith("\n") else "\n\n"
    return lead + text + "\n\n"

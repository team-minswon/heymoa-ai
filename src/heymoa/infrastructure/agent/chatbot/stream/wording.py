"""화면에 나간 줄에 사용자가 모르는 말이 몇 번 섞였는지 세고, 내부 번호를 이름으로 바꿉니다."""

import re
from collections.abc import Mapping

from heymoa.application.services.chat.chat_references import ChatReferences

__all__ = [
    "INTERNAL_TERMS",
    "count_internal_terms",
    "count_reference_numbers",
    "rename_reference_numbers",
]

INTERNAL_TERMS = ("전사", "명제", "걸음", "홉", "후보 구간")
"""사용자 화면에 쓰지 않는 내부 말입니다."""

_REFERENCE_NUMBER = re.compile(r"(?<![0-9A-Za-z])[NPKRED]\d+(?![0-9A-Za-z])")


def count_reference_numbers(text: str, references: ChatReferences) -> int:
    """번호표에 있는 근거 번호(N·P·K·R·E·D)가 몇 번 나왔는지 셉니다."""
    return sum(1 for found in _REFERENCE_NUMBER.findall(text) if references.resolves(found))


def rename_reference_numbers(
    text: str, references: ChatReferences, *, kinds: Mapping[str, str] | None = None
) -> str:
    """번호표에 있는 근거 번호를 화면 이름으로 바꿉니다. 표에 없는 꼴은 그대로 둡니다."""

    def swap(match: re.Match[str]) -> str:
        label = match.group(0)
        return references.screen_name(label, kinds=kinds) if references.resolves(label) else label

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
"""내부 말 뒤에 붙어도 그 말로 세는 조사입니다. 긴 것을 앞에 둡니다."""

_INTERNAL_TERM = re.compile(
    r"(?<![가-힣])(?:" + "|".join(map(re.escape, INTERNAL_TERMS)) + r")([가-힣]*)"
)
"""내부 말과 그 뒤에 붙은 한글 묶음입니다. 묶음이 조사뿐일 때만 셉니다(`_is_particles`)."""


def count_internal_terms(text: str) -> int:
    """한 낱말인 내부 말만 셉니다. 조사가 붙은 것은 세고, 다른 낱말의 일부는 세지 않습니다."""
    return sum(1 for rest in _INTERNAL_TERM.findall(text) if _is_particles(rest))


def _is_particles(rest: str) -> bool:
    """앞에서부터 가장 긴 조사를 떼어 남김없이 떨어지는지 봅니다."""
    while rest:
        particle = next((each for each in _PARTICLES if rest.startswith(each)), None)
        if particle is None:
            return False
        rest = rest[len(particle) :]
    return True

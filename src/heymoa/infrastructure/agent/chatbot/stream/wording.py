"""화면에 나간 줄에 사용자가 모르는 말이 몇 번 섞였는지 셉니다(APP-848).

세기만 하고 글은 고치지 않습니다. 모델이 쓴 글은 지시문이 정하고, 이 값은 그 지시가 지켜지는지를 운영에서
보는 자리입니다.
"""

import re

from heymoa.application.services.chat.chat_references import ChatReferences

__all__ = ["INTERNAL_TERMS", "count_internal_terms", "count_reference_numbers"]

INTERNAL_TERMS = ("전사", "명제", "걸음", "홉", "후보 구간")
"""사용자 화면에 쓰지 않는 말입니다. 화면 말은 「스크립트」·「요약」입니다(APP-848 사용자 결정)."""

_REFERENCE_NUMBER = re.compile(r"(?<![0-9A-Za-z])[NPKRED]\d+(?![0-9A-Za-z])")


def count_reference_numbers(text: str, references: ChatReferences) -> int:
    """번호표에 있는 근거 번호(N·P·K·R·E·D)가 몇 번 나왔나. 표에 없는 같은 꼴은 사용자가 쓴 말일 수 있어 안 셉니다."""
    return sum(1 for found in _REFERENCE_NUMBER.findall(text) if references.resolves(found))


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

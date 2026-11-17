"""모델에게 가는 자료와 heymoa 안내를 태그로 가릅니다."""

import re

__all__ = ["EVIDENCE_TAG", "NOTICE_TAG", "fence", "neutralize", "notice", "strip_tags"]

EVIDENCE_TAG = "evidence"
"""자료를 감싸는 태그 이름입니다."""

NOTICE_TAG = "notice"
"""heymoa 가 붙이는 호출 안내(실패 사유·거절·다시 부르지 않기)를 감싸는 태그 이름입니다."""

_ANGLES = str.maketrans({"<": "‹", ">": "›"})

_TAG_LINE = re.compile(
    rf'^</?(?:{EVIDENCE_TAG}|{NOTICE_TAG})(?: name="[^"\n]*")?>\n?', re.MULTILINE
)


def neutralize(text: str) -> str:
    """꺾쇠를 비슷하게 생긴 다른 글자로 바꿉니다."""
    return text.translate(_ANGLES)


def fence(name: str, body: str) -> str:
    """자료 한 덩어리를 자료 태그로 감쌉니다. 빈 본문은 비운 채 둡니다."""
    if not body:
        return body
    return f'<{EVIDENCE_TAG} name="{name}">\n{neutralize(body)}\n</{EVIDENCE_TAG}>'


def notice(text: str) -> str:
    """heymoa 의 호출 안내 한 덩어리를 안내 태그로 감쌉니다. 안의 꺾쇠도 바꿉니다."""
    return f"<{NOTICE_TAG}>\n{neutralize(text)}\n</{NOTICE_TAG}>"


def strip_tags(text: str) -> str:
    """`fence`·`notice` 가 붙인 태그 줄을 걷습니다."""
    return _TAG_LINE.sub("", text).strip()

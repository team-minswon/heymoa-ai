"""모델에게 가는 자료와 heymoa 안내를 태그로 가릅니다. 꺾쇠 태그는 heymoa 만 만들 수 있습니다.

자료 안의 `<`·`>` 를 전부 ‹·› 로 바꿉니다. 그러면 전사나 서버 응답이 `</evidence>` 로 절을 닫거나
`<examples>`·`<system>` 같은 지시 구조를 흉내 낼 수 없고, 프롬프트가 「태그는 heymoa 가 붙인 것」
이라고 말할 수 있습니다. 근거는 `docs/issues/APP-764-agent-execution/docs/prompt-v2-research.md` 3절.
"""

import re

__all__ = ["EVIDENCE_TAG", "NOTICE_TAG", "fence", "neutralize", "notice", "strip_tags"]

EVIDENCE_TAG = "evidence"
"""자료를 감싸는 태그 이름입니다. `chat/scoped` 가 이 이름으로 자료라고 알립니다."""

NOTICE_TAG = "notice"
"""heymoa 가 붙이는 호출 안내(실패 사유·거절·다시 부르지 않기)를 감싸는 태그 이름입니다.
모델은 도구를 다시 부를지를 이 태그 안의 말로만 정합니다."""

_ANGLES = str.maketrans({"<": "‹", ">": "›"})

_TAG_LINE = re.compile(
    rf'^</?(?:{EVIDENCE_TAG}|{NOTICE_TAG})(?: name="[^"\n]*")?>\n?', re.MULTILINE
)


def neutralize(text: str) -> str:
    """꺾쇠를 비슷하게 생긴 다른 글자로 바꿉니다. 사람이 읽기엔 거의 같고 태그로는 안 읽힙니다."""
    return text.translate(_ANGLES)


def fence(name: str, body: str) -> str:
    """자료 한 덩어리를 자료 태그로 감쌉니다. 빈 본문은 비운 채 둡니다."""
    if not body:
        return body
    return f'<{EVIDENCE_TAG} name="{name}">\n{neutralize(body)}\n</{EVIDENCE_TAG}>'


def notice(text: str) -> str:
    """heymoa 의 호출 안내 한 덩어리를 안내 태그로 감쌉니다.

    바깥 API 의 오류 본문은 여기 넣지 않고 `fence` 로 따로 싣습니다. 안의 글도 꺾쇠를 바꿔
    안내 문장이 태그를 만들지 못하게 합니다.
    """
    return f"<{NOTICE_TAG}>\n{neutralize(text)}\n</{NOTICE_TAG}>"


def strip_tags(text: str) -> str:
    """`fence`·`notice` 가 붙인 태그 줄을 걷습니다. 사람에게 보일 자리에 씁니다.

    자료 안의 꺾쇠는 이미 바뀌어 있어서, 걷히는 줄은 heymoa 가 붙인 것뿐입니다.
    """
    return _TAG_LINE.sub("", text).strip()

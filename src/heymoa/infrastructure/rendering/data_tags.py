"""모델에게 가는 자료를 태그로 감쌉니다. 꺾쇠 태그는 heymoa 만 만들 수 있습니다.

자료 안의 `<`·`>` 를 전부 ‹·› 로 바꿉니다. 그러면 전사나 서버 응답이 `</evidence>` 로 절을 닫거나
`<examples>`·`<system>` 같은 지시 구조를 흉내 낼 수 없고, 프롬프트가 「태그는 heymoa 가 붙인 것」
이라고 말할 수 있습니다. 근거는 `docs/issues/APP-764-agent-execution/docs/prompt-v2-research.md` 3절.
"""

__all__ = ["EVIDENCE_TAG", "fence", "neutralize"]

EVIDENCE_TAG = "evidence"
"""자료를 감싸는 태그 이름입니다. `chat/scoped` 가 이 이름으로 자료라고 알립니다."""

_ANGLES = str.maketrans({"<": "‹", ">": "›"})


def neutralize(text: str) -> str:
    """꺾쇠를 비슷하게 생긴 다른 글자로 바꿉니다. 사람이 읽기엔 거의 같고 태그로는 안 읽힙니다."""
    return text.translate(_ANGLES)


def fence(name: str, body: str) -> str:
    """자료 한 덩어리를 자료 태그로 감쌉니다. 빈 본문은 비운 채 둡니다."""
    if not body:
        return body
    return f'<{EVIDENCE_TAG} name="{name}">\n{neutralize(body)}\n</{EVIDENCE_TAG}>'

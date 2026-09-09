"""가져온 근거가 질문에 닿는지를 코드가 먼저 봅니다.

질문의 낱말이 근거 블록에 얼마나 겹치는지를 잽니다. 뜻을 판단하는 것이 아니라 "질문의
말이 근거에 한 번도 안 나온다" 를 잡는 근사이고, 놓치는 질문은 모델이 도구로 넓힙니다.
"""

import re

__all__ = ["coverage", "is_supported", "question_terms"]

_TERM = re.compile(r"[가-힣A-Za-z0-9]{2,}")
"""대조에 쓸 낱말입니다. 한 글자는 어디에나 있어서 아무 블록이나 통과시킵니다."""


def question_terms(message: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(_TERM.findall(message)))


def coverage(message: str, evidence: str) -> float:
    """질문 낱말 중 근거에 있는 비율입니다. 낱말이 하나도 없으면 1.0 — 잴 것이 없으면 충분으로 봅니다.

    한국어는 조사가 붙어 낱말이 그대로 안 맞습니다("얘기가" 와 "얘기"). 세 글자 넘는 낱말은
    끝 한 글자를 뗀 형태도 있는 것으로 칩니다.
    """
    terms = question_terms(message)
    if not terms:
        return 1.0
    found = sum(1 for term in terms if _present(term, evidence))
    return found / len(terms)


def _present(term: str, evidence: str) -> bool:
    if term in evidence:
        return True
    return len(term) > 2 and term[:-1] in evidence


def is_supported(content: str, evidence: str) -> bool:
    """근거 줄이 항목 본문의 낱말을 하나라도 담고 있는가입니다.

    한 낱말이면 통과로 봅니다 — 조사 때문에 엄격하게 보면 늘 실패하고, 근거를 통째로 잘못
    댄 항목은 겹치는 낱말이 하나도 없어서 여기서 걸립니다.
    """
    return coverage(content, evidence) > 0

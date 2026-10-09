"""전사를 토큰 한도로, 발언 경계에서 나눕니다. 운영 실시간 lane 의 배치 게이트(300토큰)와 앞 맥락 예산(300토큰)을
따릅니다. 어느 자리든 한도를 넘기는 줄은 잘라 버리지 않고 **통째로 넣은 뒤** 멈추고, 한 사람의 발언 중간에서
끊지 않습니다.

발언(turn)은 같은 화자가 연달아 말한 줄들입니다. 묶음은 줄을 통째로 쌓아 `BATCH_TOKENS` 를 넘긴 뒤, 그 발언이 끝날
때까지 `BATCH_MAX_TOKENS` 안에서 이어 붙입니다. 앞 맥락은 예산 안에서 거슬러 올라가되 발언 첫 줄부터 넣습니다.
"""

import re
from collections.abc import Sequence

import tiktoken

__all__ = ["batches", "batch_of", "context", "is_filler", "opening", "sentence_cut"]

BATCH_TOKENS = 300
BATCH_MAX_TOKENS = 450
CONTEXT_TOKENS = 300
OPENING_TOKENS = 300
SENTENCE_CHARS = 160
_ENC = tiktoken.get_encoding("o200k_base")


_FILLER = re.compile(
    r"^(?:(?:응|음|으음|어|아|오|네|넵|예|ㅇㅇ|그쵸|그죠|그렇죠|그렇군요|맞아요|맞아|맞습니다|아하|흠|오케이|좋아요|알겠어요|"
    r"알겠습니다|그래요|그래|uh|um|hmm|okay|ok|\{[a-z]+\}|\[[^\]]*\]|\(웃음\))[\s.,!?…~ㅋㅎ]*)+$",
    re.IGNORECASE,
)
"""줄 전체가 맞장구·간투사·전사 표식뿐인 줄입니다. 「아니」는 넣지 않습니다 — 혼자 나와도 앞말을 부정하는 답입니다."""


def is_filler(text: str) -> bool:
    return bool(_FILLER.match(text.strip())) or not text.strip()


def _tokens(text: str) -> int:
    """맞장구만 있는 줄은 예산에 세지 않습니다."""
    return 0 if is_filler(text) else len(_ENC.encode(text))


def batches(lines: Sequence[tuple[str, str]]) -> list[tuple[int, int]]:
    """(시작, 끝) 줄 위치 목록입니다. 끝은 포함하지 않습니다."""
    out, start, used = [], 0, 0
    for i, (speaker, text) in enumerate(lines):
        used += _tokens(text)
        nxt = lines[i + 1][0] if i + 1 < len(lines) else None
        turn_ends = nxt != speaker
        if (used >= BATCH_TOKENS and turn_ends) or used >= BATCH_MAX_TOKENS:
            out.append((start, i + 1))
            start, used = i + 1, 0
    if start < len(lines):
        out.append((start, len(lines)))
    return out


def batch_of(spans: Sequence[tuple[int, int]]) -> list[int]:
    """줄 위치 → 묶음 번호입니다."""
    index = []
    for n, (a, b) in enumerate(spans):
        index += [n] * (b - a)
    return index


def context(
    lines: Sequence[tuple[str, str]], start: int, budget: int = CONTEXT_TOKENS
) -> list[tuple[str, str]]:
    """`start` 앞의 줄을 거슬러 올라가며 넣고, 한도를 넘기는 줄까지 넣은 뒤 멈춥니다. 멈춘 줄이 발언 중간이면 그
    발언 첫 줄까지 넓히되, 넓힌 양이 한도의 절반을 넘으면 넓히지 않습니다."""
    i, used = start, 0
    while i > 0 and used < budget:
        i -= 1
        used += _tokens(lines[i][1])
    j = i
    while j > 0 and lines[j - 1][0] == lines[i][0]:
        j -= 1
    if j < i and sum(_tokens(t) for _, t in lines[j:i]) <= budget // 2:
        i = j
    return list(lines[i:start])


def opening(
    lines: Sequence[tuple[str, str]], upto: int, budget: int = OPENING_TOKENS
) -> list[tuple[str, str]]:
    """회의 첫머리를 앞에서부터 넣고, 한도를 넘기는 줄이 든 발언이 끝날 때까지 넣은 뒤 멈춥니다. `upto` 앞까지만."""
    out, used = [], 0
    for k, (speaker, text) in enumerate(lines[:upto]):
        if used >= budget and (k == 0 or lines[k - 1][0] != speaker):
            break
        out.append((speaker, text))
        used += _tokens(text)
    return out


def sentence_cut(text: str, limit: int = SENTENCE_CHARS) -> str:
    """`limit` 글자 안에서 마지막 문장 끝까지 자릅니다. 문장 끝이 없으면 낱말 경계에서 자르고 말줄임표를 붙입니다."""
    if len(text) <= limit:
        return text
    head = text[:limit]
    ends = [m.end() for m in re.finditer(r"[.?!。]|[다요죠까](?=\s)", head)]
    if ends and ends[-1] > limit // 3:
        return head[: ends[-1]].strip()
    return head.rsplit(" ", 1)[0].strip() + "…"

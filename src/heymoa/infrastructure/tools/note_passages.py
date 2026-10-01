"""회의 하나 안에서 대목을 찾는 첫 구현입니다. 서버를 부르지 않고 이미 읽은 전사 안에서 낱말로 찾습니다.

한국어는 조사가 붙어 낱말이 그대로 안 맞으므로(「제출일은」·「제출은」) 질의 낱말을 두 글자 조각으로
쪼개 줄에 들어 있는지 봅니다. 여러 줄에 흔한 조각은 덜 칩니다. 뜻이 같고 낱말이 다른 말(「마감」과
「기한」)은 못 찾습니다 — 그 자리는 다음 단계의 의미 검색이 맡습니다(`docs/design/agent-graphs.md`).
"""

import math
import re
from collections.abc import Iterable, Sequence

from heymoa.application.dto.notes import NoteSnapshot, Passage, PassageBudget, SpokenLine
from heymoa.application.interfaces.note_passages import NotePassages

__all__ = ["LexicalNotePassages"]

_WORD = re.compile(r"\w+")
GRAM = 2
"""질의 낱말을 쪼개는 조각 길이입니다. 두 글자면 한국어 낱말 줄기 대부분이 조사와 갈립니다."""


class LexicalNotePassages(NotePassages):
    async def find_passages(
        self, snapshot: NoteSnapshot, query: str, budget: PassageBudget
    ) -> list[Passage]:
        lines = snapshot.lines
        ranked = _rank(lines, _grams(query))
        kept: set[int] = set()
        used = 0
        for at in ranked[: budget.hits]:
            window = range(max(0, at - budget.around), min(len(lines), at + budget.around + 1))
            new = [each for each in window if each not in kept]
            size = sum(_size(lines[each]) for each in new)
            if used + size > budget.chars:
                continue
            kept.update(new)
            used += size
        return [Passage(tuple(lines[each] for each in run)) for run in _runs(sorted(kept))]


def _grams(query: str) -> frozenset[str]:
    """질의 낱말의 두 글자 조각입니다. 두 글자 이하 낱말은 통째로 씁니다."""
    grams: set[str] = set()
    for word in _WORD.findall(query.lower()):
        if len(word) <= GRAM:
            grams.add(word)
            continue
        grams.update(word[at : at + GRAM] for at in range(len(word) - GRAM + 1))
    return frozenset(grams)


def _rank(lines: Sequence[SpokenLine], grams: frozenset[str]) -> list[int]:
    """조각이 하나라도 든 줄을 점수 높은 순으로 돌려줍니다. 같은 점수면 앞선 줄이 먼저입니다.

    점수는 든 조각마다 그 조각이 드문 만큼(`log(1 + 줄 수 / 든 줄 수)`) 더한 값입니다.
    """
    texts = [line.text.lower() for line in lines]
    weights = {
        gram: math.log(1 + len(texts) / found)
        for gram in grams
        if (found := sum(gram in text for text in texts))
    }
    scores = [sum(weight for gram, weight in weights.items() if gram in text) for text in texts]
    return sorted((at for at, score in enumerate(scores) if score > 0), key=lambda at: -scores[at])


def _size(line: SpokenLine) -> int:
    return len(line.speaker) + len(line.text)


def _runs(indexes: Iterable[int]) -> list[list[int]]:
    """이어진 줄 번호끼리 묶습니다. 겹치거나 맞닿은 대목은 하나가 됩니다."""
    runs: list[list[int]] = []
    for at in indexes:
        if runs and runs[-1][-1] + 1 == at:
            runs[-1].append(at)
        else:
            runs.append([at])
    return runs

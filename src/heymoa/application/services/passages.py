"""찾은 전사 조각을 회의 전사의 줄로 되짚어, 앞뒤 줄을 붙인 대목으로 묶습니다.

검색이 돌려주는 것은 색인 단위(이어진 발화 몇 개)의 본문과 시작 시각뿐입니다. 사람이 읽을 대목이 되려면
「그 말이 어느 줄인가」와 「앞뒤에 누가 무슨 말을 했나」가 붙어야 해서, 회의 전사에서 그 단위를 찾아
앞뒤 줄을 같이 싣습니다.
"""

from collections.abc import Sequence

from heymoa.application.dto.notes import Passage, PassageBudget, SpokenLine
from heymoa.application.interfaces.transcript_search import RetrievedHit
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.application.services.rank_fusion import fuse_lists
from heymoa.domain.value_objects.search import SearchHit

__all__ = ["Located", "fuse_hits", "locate_passages"]

type _HitKey = tuple[str, int, str]

type Located = tuple[list[list[Passage]], int]
"""회의마다 시간순 대목과, 글자 상한에 걸려 싣지 못한 조각 수입니다."""


def fuse_hits(per_query: Sequence[Sequence[RetrievedHit]]) -> list[RetrievedHit]:
    """질의마다 찾은 결과를 RRF 로 합칩니다. 같은 조각을 올린 레인은 합쳐 둡니다."""
    channels: dict[_HitKey, set[RetrievalChannel]] = {}
    rankings: list[list[_HitKey]] = []
    for hits in per_query:
        keys = [_key(each.hit) for each in hits]
        for key, each in zip(keys, hits, strict=True):
            channels.setdefault(key, set()).update(each.channels)
        rankings.append(keys)
    return [
        RetrievedHit(
            SearchHit(note_id=key[0], start_ms=key[1], text=key[2]), frozenset(channels[key])
        )
        for key in fuse_lists(rankings)
    ]


def locate_passages(
    notes: Sequence[tuple[Sequence[SpokenLine], Sequence[SearchHit]]], budget: PassageBudget
) -> Located:
    """회의마다 조각이 덮는 줄에 앞뒤 `budget.around` 줄을 붙이고, 겹치거나 맞닿은 대목은 하나로 묶습니다.

    조각이 덮는 줄은 정확히 맞춰 찾습니다. 시작 시각이 조각과 같고, 그 줄부터 이은 본문(빈칸 하나로
    이음)이 조각 본문의 앞부분인 줄들입니다. 맞출 수 없는 조각(전사가 그 사이 바뀌었거나 읽지 못한 회의)은
    조각 본문을 한 줄로 싣습니다 — 버리면 찾은 근거가 사라집니다.

    글자 상한 `budget.chars` 는 회의 전체에 걸린 하나입니다. 받은 순서(관련도)로 채우고 넘는 조각은
    싣지 않고 셉니다.

    Args:
        notes: 회의마다 `(전사 줄, 그 회의에서 찾은 조각)`. 관련도가 높은 회의가 앞입니다.

    Returns:
        회의마다 시간순 대목(받은 순서 그대로)과, 싣지 못한 조각 수입니다.
    """
    used = 0
    omitted = 0
    found: list[list[Passage]] = []
    for lines, hits in notes:
        kept: set[int] = set()
        loose: list[SpokenLine] = []
        for hit in hits:
            window = _window(lines, hit, budget.around)
            new = (
                [SpokenLine(hit.text, hit.start_ms)]
                if window is None
                else [lines[at] for at in window if at not in kept]
            )
            size = sum(_size(line) for line in new)
            if used + size > budget.chars:
                omitted += 1
                continue
            used += size
            if window is None:
                loose.extend(new)
            else:
                kept.update(window)
        passages = [Passage(tuple(lines[at] for at in run)) for run in _runs(sorted(kept))]
        passages += [Passage((line,)) for line in loose]
        found.append(sorted(passages, key=lambda each: each.lines[0].start_ms))
    return found, omitted


def _window(lines: Sequence[SpokenLine], hit: SearchHit, around: int) -> range | None:
    """조각이 덮는 줄과 그 앞뒤 `around` 줄입니다. 전사 줄과 맞출 수 없으면 없습니다."""
    span = _span(lines, hit)
    if span is None:
        return None
    return range(max(0, span.start - around), min(len(lines), span.stop + around))


def _span(lines: Sequence[SpokenLine], hit: SearchHit) -> range | None:
    for at, line in enumerate(lines):
        if line.start_ms != hit.start_ms or not hit.text.startswith(line.text):
            continue
        end, joined = at + 1, line.text
        while end < len(lines) and hit.text.startswith(f"{joined} {lines[end].text}"):
            joined = f"{joined} {lines[end].text}"
            end += 1
        return range(at, end)
    return None


def _size(line: SpokenLine) -> int:
    return len(line.speaker) + len(line.text)


def _runs(indexes: Sequence[int]) -> list[list[int]]:
    """이어진 줄 번호끼리 묶습니다."""
    runs: list[list[int]] = []
    for at in indexes:
        if runs and runs[-1][-1] + 1 == at:
            runs[-1].append(at)
        else:
            runs.append([at])
    return runs


def _key(hit: SearchHit) -> _HitKey:
    return (hit.note_id, hit.start_ms, hit.text)

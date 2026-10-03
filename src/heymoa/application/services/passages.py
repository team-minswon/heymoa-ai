"""찾은 전사 조각을 회의 전사의 줄로 되짚어, 조각마다 후보 줄 하나를 고릅니다.

검색이 돌려주는 것은 색인 단위(이어진 발화 몇 개)의 본문과 시작 시각뿐입니다. 그 단위를 통째로 실으면 대목
하나가 수백 자라 결과 상한에 몇 개밖에 안 실리고, 정답이 그 밖으로 밀립니다. 그래서 조각마다 질의와 가장 많이
겹치는 줄 하나만 후보로 싣습니다. 앞뒤 발언은 고른 줄의 시각으로 따로 엽니다(`open_windows`).
"""

from collections.abc import Sequence

from heymoa.application.dto.notes import LineBudgetDto, SpokenLineDto
from heymoa.application.interfaces.transcript_search import RetrievedHitDto
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.application.services.rank_fusion import fuse_lists
from heymoa.domain.value_objects.search import SearchHitVo

__all__ = ["Opened", "Picked", "fuse_hits", "open_windows", "pick_lines"]

type _HitKey = tuple[str, int, str]

type Picked = tuple[list[list[SpokenLineDto]], int]
"""회의마다 받은 순서(관련도)의 후보 줄과, 글자 상한에 걸려 싣지 못한 후보 수입니다."""

type Opened = tuple[list[tuple[SpokenLineDto, ...]], list[int]]
"""시간순으로 연 구간들과, 전사 범위 밖이라 못 연 시각(초)입니다."""

CLIPPED = "…"


def fuse_hits(per_query: Sequence[Sequence[RetrievedHitDto]]) -> list[RetrievedHitDto]:
    """질의마다 찾은 결과를 RRF 로 합칩니다. 같은 조각을 올린 레인은 합쳐 둡니다."""
    channels: dict[_HitKey, set[RetrievalChannel]] = {}
    rankings: list[list[_HitKey]] = []
    for hits in per_query:
        keys = [_key(each.hit) for each in hits]
        for key, each in zip(keys, hits, strict=True):
            channels.setdefault(key, set()).update(each.channels)
        rankings.append(keys)
    return [
        RetrievedHitDto(
            SearchHitVo(note_id=key[0], start_ms=key[1], text=key[2]), frozenset(channels[key])
        )
        for key in fuse_lists(rankings)
    ]


def pick_lines(
    notes: Sequence[tuple[Sequence[SpokenLineDto], Sequence[SearchHitVo]]],
    queries: Sequence[str],
    budget: LineBudgetDto,
) -> Picked:
    """회의마다 조각 하나에 후보 줄 하나를 고릅니다. 같은 줄을 고른 조각은 한 번만 싣습니다.

    고르는 규칙은 낱말 겹침입니다. 질의들을 빈칸으로 나눈 낱말 중 줄 본문에 **부분 문자열로** 들어 있는
    것의 수가 가장 큰 줄이고, 같으면 앞 줄입니다. 조각이 덮는 줄은 시작 시각이 조각과 같고 그 줄부터 이은
    본문(빈칸 하나로 이음)이 조각 본문의 앞부분인 줄들입니다. 맞출 수 없는 조각(전사가 그 사이 바뀌었거나
    읽지 못한 회의)은 조각 본문을 한 줄로 싣습니다 — 버리면 찾은 근거가 사라집니다.

    줄 본문이 `budget.line_chars` 를 넘으면 자릅니다. 글자 상한 `budget.chars` 는 회의 전체에 걸린
    하나이고, 받은 순서로 채워 넘는 후보는 싣지 않고 셉니다.

    Args:
        notes: 회의마다 `(전사 줄, 그 회의에서 찾은 조각)`. 관련도가 높은 회의와 조각이 앞입니다.
        queries: 검색에 쓴 질의들입니다.
    """
    terms = frozenset(word for query in queries for word in query.split())
    used = 0
    omitted = 0
    found: list[list[SpokenLineDto]] = []
    for lines, hits in notes:
        picked: list[SpokenLineDto] = []
        seen: set[tuple[int, str]] = set()
        for hit in hits:
            line = _best_line(lines, hit, terms)
            if (line.start_ms, line.text) in seen:
                continue
            seen.add((line.start_ms, line.text))
            clipped = _clip(line, budget.line_chars)
            size = len(clipped.speaker) + len(clipped.text)
            if used + size > budget.chars:
                omitted += 1
                continue
            used += size
            picked.append(clipped)
        found.append(picked)
    return found, omitted


def _best_line(
    lines: Sequence[SpokenLineDto], hit: SearchHitVo, terms: frozenset[str]
) -> SpokenLineDto:
    span = _span(lines, hit)
    if span is None:
        return SpokenLineDto(" ".join(hit.text.split()), hit.start_ms)
    return max((lines[at] for at in span), key=lambda line: _overlap(line.text, terms))


def _overlap(text: str, terms: frozenset[str]) -> int:
    return sum(1 for term in terms if term in text)


def _clip(line: SpokenLineDto, chars: int) -> SpokenLineDto:
    if len(line.text) <= chars:
        return line
    return SpokenLineDto(line.text[:chars] + CLIPPED, line.start_ms, line.speaker, line.sequence)


def _span(lines: Sequence[SpokenLineDto], hit: SearchHitVo) -> range | None:
    for at, line in enumerate(lines):
        if line.start_ms != hit.start_ms or not hit.text.startswith(line.text):
            continue
        end, joined = at + 1, line.text
        while end < len(lines) and hit.text.startswith(f"{joined} {lines[end].text}"):
            joined = f"{joined} {lines[end].text}"
            end += 1
        return range(at, end)
    return None


def open_windows(lines: Sequence[SpokenLineDto], seconds: Sequence[int], around: int) -> Opened:
    """시각마다 그 시각에 말하던 줄과 앞뒤 `around` 줄을 엽니다. 겹치거나 맞닿은 구간은 하나로 묶습니다.

    그 시각에 말하던 줄은 시작 초가 그 시각 이하인 줄 중 가장 늦은 초에 시작한 첫 줄입니다. 후보 줄의
    시각은 초까지라 같은 초에 시작한 줄이 여럿이면 그중 첫 줄입니다. 첫 줄보다 이르거나 마지막 줄의 시작
    초보다 늦은 시각은 그 회의 전사에 없는 시각이라 열지 않고 돌려줍니다.

    Args:
        lines: 회의 전사 줄입니다. 시간순입니다.
        seconds: 열 시각(초)입니다.
    """
    starts = [line.start_ms // 1000 for line in lines]
    spans: list[tuple[int, int]] = []
    missing: list[int] = []
    for second in seconds:
        if not starts or not starts[0] <= second <= starts[-1]:
            missing.append(second)
            continue
        spoken = max(start for start in starts if start <= second)
        at = starts.index(spoken)
        spans.append((max(0, at - around), min(len(lines) - 1, at + around)))
    return [tuple(lines[first : last + 1]) for first, last in _merge(spans)], missing


def _merge(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """겹치거나 맞닿은 줄 구간(양끝 포함)을 묶어 시간순으로 둡니다."""
    merged: list[tuple[int, int]] = []
    for first, last in sorted(spans):
        if merged and first <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], last))
        else:
            merged.append((first, last))
    return merged


def _key(hit: SearchHitVo) -> _HitKey:
    return (hit.note_id, hit.start_ms, hit.text)

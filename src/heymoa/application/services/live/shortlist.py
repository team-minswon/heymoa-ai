import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Protocol
from unicodedata import normalize

from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationSnapshot,
    ShortlistedCandidate,
)
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.services.live.context import RenderedContext
from heymoa.domain.value_objects.live_context import CandidateStatus, SelectionChannel

__all__ = ["ShortlistResult", "shortlist"]

_WORDS = re.compile(r"[^\W_]+", re.UNICODE)
_ISO_DATE = re.compile(
    r"(?<![A-Za-z0-9_])[0-9]{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12][0-9]|3[01])(?![A-Za-z0-9_])"
)
_ASCII_IDENTIFIER = re.compile(
    r"(?<![A-Za-z0-9_])(?=[A-Za-z0-9._:/-]*[A-Za-z])"
    r"(?:[A-Za-z0-9]+(?:[._:/-][A-Za-z0-9]+)+|"
    r"(?=[A-Za-z0-9]*[0-9])[A-Za-z0-9]+|[A-Z]{2,}[A-Z0-9]*)"
    r"(?![A-Za-z0-9_])"
)
_NUMBER = re.compile(
    r"(?<![A-Za-z0-9_])[-+]?(?:[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?|\.[0-9]+)"
    r"(?:%|퍼센트)?(?![A-Za-z0-9_])"
)
_CORRECTION_CUES = re.compile(
    r"정정|수정|변경|다시\s+말(?:하면|하자면|할게요|하겠습니다)|"
    r"잘못\s+말(?:했어요|했습니다|했네요|한\s+겁니다)|정확히(?:는|\s+말하면)|아니고|아니라"
)
_RETRACTION_CUES = re.compile(
    r"철회|취소|폐기|없던\s+(?:일|것|걸)\s*로|"
    r"방금\s+말(?:한|씀드린)\s+(?:건|것은?)\s+(?:무시|취소)|"
    r"그\s+말은?\s+(?:무시|취소)|(?:그건|그것은)\s+빼|하지\s+않기로"
)


class _TokenCodec(Protocol):
    def size_of(self, text: str) -> int: ...


@dataclass(frozen=True, slots=True)
class ShortlistResult:
    heads: tuple[CandidateHead, ...]
    items: tuple[ShortlistedCandidate, ...]


@dataclass(frozen=True, slots=True)
class _Scores:
    lexical: float
    containment: float
    identifier: float
    cue: float

    @property
    def hybrid(self) -> float:
        return (
            0.35 * self.lexical + 0.35 * self.containment + 0.20 * self.identifier + 0.10 * self.cue
        )


def shortlist(
    snapshot: ClassificationSnapshot,
    context: RenderedContext,
    tokenizer: _TokenCodec,
    policy: ClassificationPolicy,
) -> ShortlistResult:
    compared = " ".join((*context.window_texts, *context.batch_texts))
    batch = " ".join(context.batch_texts)
    scores = {
        candidate.ordinal: _scores(candidate, compared, batch) for candidate in snapshot.candidates
    }
    stages = _selection_stages(snapshot.candidates, scores)
    return _select(stages, tokenizer, policy)


def _selection_stages(
    candidates: tuple[CandidateHead, ...],
    scores: dict[int, _Scores],
) -> tuple[tuple[list[CandidateHead], SelectionChannel], ...]:
    recent = sorted(
        candidates,
        key=lambda candidate: (-candidate.last_evidence_sequence, candidate.ordinal),
    )[:3]
    kind_best = _kind_best(candidates, scores)
    hybrid = sorted(
        candidates,
        key=lambda candidate: (
            -scores[candidate.ordinal].hybrid,
            -candidate.last_evidence_sequence,
            candidate.ordinal,
        ),
    )
    return (
        (recent, SelectionChannel.RECENT),
        (kind_best, SelectionChannel.KIND_LEXICAL),
        (hybrid, SelectionChannel.HYBRID),
    )


def _select(
    stages: tuple[tuple[list[CandidateHead], SelectionChannel], ...],
    tokenizer: _TokenCodec,
    policy: ClassificationPolicy,
) -> ShortlistResult:
    selected: list[CandidateHead] = []
    items: list[ShortlistedCandidate] = []
    selected_ordinals: set[int] = set()
    token_count = 0
    for candidates, channel in stages:
        for candidate in candidates:
            if candidate.ordinal in selected_ordinals:
                continue
            size = tokenizer.size_of(candidate.content)
            if token_count + size > policy.max_shortlist_tokens:
                continue
            selected.append(candidate)
            items.append(ShortlistedCandidate(candidate.ordinal, candidate.candidate_id, channel))
            selected_ordinals.add(candidate.ordinal)
            token_count += size
            if len(selected) == policy.max_shortlist_items:
                return ShortlistResult(tuple(selected), tuple(items))
    return ShortlistResult(tuple(selected), tuple(items))


def _kind_best(
    candidates: tuple[CandidateHead, ...], scores: dict[int, _Scores]
) -> list[CandidateHead]:
    best: list[CandidateHead] = []
    kinds = {candidate.kind for candidate in candidates}
    for kind in kinds:
        same_kind = (candidate for candidate in candidates if candidate.kind is kind)
        best.append(
            min(
                same_kind,
                key=lambda candidate: (
                    -scores[candidate.ordinal].lexical,
                    -candidate.last_evidence_sequence,
                    candidate.ordinal,
                ),
            )
        )
    return sorted(
        best,
        key=lambda candidate: (
            -scores[candidate.ordinal].lexical,
            -candidate.last_evidence_sequence,
            candidate.ordinal,
        ),
    )[:3]


def _scores(candidate: CandidateHead, compared: str, batch: str) -> _Scores:
    candidate_text = _normalized(candidate.content)
    compared_text = _normalized(compared)
    lexical = _jaccard(_words(candidate_text), _words(compared_text))
    containment = _containment(_trigrams(candidate_text), _trigrams(compared_text))
    identifier = min(
        1.0,
        len(_identifiers(candidate.content) & _identifiers(compared)) / 3.0,
    )
    cue_present = _CORRECTION_CUES.search(batch) or _RETRACTION_CUES.search(batch)
    matched = lexical > 0.0 or containment > 0.0 or identifier > 0.0
    cue = float(bool(cue_present and candidate.status is CandidateStatus.OPEN and matched))
    return _Scores(lexical, containment, identifier, cue)


def _normalized(text: str) -> str:
    return " ".join(normalize("NFC", text).casefold().split())


def _words(text: str) -> set[str]:
    return set(_WORDS.findall(text))


def _trigrams(text: str) -> set[str]:
    return {text[index : index + 3] for index in range(max(0, len(text) - 2))}


def _jaccard(left: set[str], right: set[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def _containment(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    overlap = len(left & right)
    return max(overlap / len(left), overlap / len(right))


def _identifiers(text: str) -> set[str]:
    occupied: list[tuple[int, int]] = []
    tokens: set[str] = set()
    for match in _ISO_DATE.finditer(text):
        try:
            parsed = date.fromisoformat(match.group())
        except ValueError:
            continue
        occupied.append(match.span())
        tokens.add(f"date:{parsed.isoformat()}")
    for match in _unoccupied(_ASCII_IDENTIFIER.finditer(text), occupied):
        occupied.append(match.span())
        tokens.add(f"id:{match.group().casefold()}")
    for match in _unoccupied(_NUMBER.finditer(text), occupied):
        tokens.add(_number_token(match.group()))
    return tokens


def _unoccupied(
    matches: Iterable[re.Match[str]], occupied: list[tuple[int, int]]
) -> Iterable[re.Match[str]]:
    for match in matches:
        if not any(match.start() < end and start < match.end() for start, end in occupied):
            yield match


def _number_token(raw: str) -> str:
    percent = raw.endswith(("%", "퍼센트"))
    number = raw.removesuffix("퍼센트").removesuffix("%").replace(",", "")
    try:
        value = Decimal(number)
    except InvalidOperation as error:
        raise ValueError(f"숫자 token을 해석할 수 없습니다: {raw}") from error
    if value == 0:
        canonical = "0"
    else:
        canonical = format(value, "f")
        if "." in canonical:
            canonical = canonical.rstrip("0").rstrip(".")
    return f"num:{canonical}{'%' if percent else ''}"

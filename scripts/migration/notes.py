"""사람이 쓴 회의록 markdown 을 발화로 읽습니다.

**화자를 추측해서 맺지 않습니다.** 참석자 명단에 없는 화자는 적힌 그대로 두고 `LABELED` 로
셉니다. 이름이 비슷하다고 붙이면 오귀속이 정답처럼 데이터에 들어가고, 담당 오귀속을 재는
실험이 자기가 만든 오귀속을 재게 됩니다.

명단은 세 모양으로 옵니다 — 표(`| Name | Abbreviation |`), 목록(`- Shu-yu Guo (SYG)`), 한
줄(`Present: Plinss, mnot`). **시리즈마다 따로 짜지 않고 셋을 차례로 봅니다.** 같은 시리즈
안에서도 해에 따라 모양이 바뀝니다.

**빈 줄이 발화를 끝냅니다.** 화자 접두가 없는 다음 문단은 설명일 수 있어서 앞 화자에게 붙이지
않습니다. 화자 접두 모양인데 화자가 아닌 줄(`When: 4pm`, `GitHub Issue: https://…`)도 발화를
끝냅니다 — 앞 화자에게 붙으면 그 사람이 한 말이 됩니다.

회의록에는 시각이 없어 `finalized_after_ms` 는 0 입니다. 순서만 갖습니다.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from benchmarks.datasets.loading import SpokenLine

__all__ = ["NoteDocument", "read_note"]

_SPEAKER = re.compile(
    r"^\s*(?:[-*]\s+)?\*{0,2}([^\W\d_](?:[^\W\d_]|[ .'-]){0,24}?)(?:\s*\([^)]{0,60}\))?"
    r"\*{0,2}\s*:\*{0,2}\s+(\S.*)$"
)
"""화자 접두입니다. 이름은 글자로 시작하고(`José`), 이름 뒤 괄호(`Dan (Google)`)는 화자에 넣지
않습니다."""

_LINK_ONLY = re.compile(r"^(?:[<(\[]*(?:https?://\S+|\[[^\]]*\]\(https?://[^)]*\))[>)\]]*[\s,]*)+$")
"""값이 링크뿐인 줄입니다. `Recording: https://…` 처럼 회의 안내의 항목이지 발화가 아닙니다."""

_ROSTER_WORDS = r"(attendees?|present|participants?|guests?)"
"""명단을 여는 말입니다. 명단을 찾는 데 쓰고, 같은 말이 화자 자리에 오면 발화가 아닙니다."""

_ROSTER_HEADING = re.compile(rf"^\s*#+\s*[*_]*{_ROSTER_WORDS}\b[*_]*\s*:?[*_]*\s*$", re.I)
_ROSTER_LABEL = re.compile(rf"^\s*[*_]*{_ROSTER_WORDS}\b[*_]*\s*:[*_]*\s*(.*)$", re.I)
_ABBREVIATION = re.compile(r"\(([A-Z]{1,5})\)")
_HANDLE = re.compile(r"@([\w-]+)")
_BULLET = re.compile(r"^\s*[-*]\s+(.*)$")

_NOT_SPEAKERS = frozenset(
    {
        "action",
        "action item",
        "action items",
        "agenda",
        "ai",
        "all",
        "conclusion",
        "date",
        "doc",
        "location",
        "minutes",
        "note",
        "notes",
        "presenter",
        "proposal",
        "q",
        "regrets",
        "related",
        "slides",
        "summary",
        "time",
        "topic",
        "when",
        "where",
    }
)
"""화자 자리에 오지만 사람이 아닌 접두입니다. 명단 접두(`Attendees`·`Participants` 등)는 여기가
아니라 `_ROSTER_WORDS` 가 가립니다. 시리즈마다 60개 표본에서 센 접두에서 뽑았고,
`date`·`doc`·`location`·`minutes`·`proposal`·`time`·`when`·`where` 는 이관한 store 의 화자
빈도에서 더했습니다.

`From 누구 to Everyone` 처럼 화상 회의 채팅을 붙여 넣은 줄은 이 목록이 아니라 `from ` 으로
시작하는지로 거릅니다.
"""

type SpeakerStateName = Literal["NAMED", "LABELED", "NONE"]


@dataclass(frozen=True, slots=True)
class NoteDocument:
    """회의록 한 장을 읽은 것입니다. 발화가 없어도 만들어집니다 — 대화 없는 회의록도 색인에 섭니다."""

    utterances: tuple[SpokenLine, ...]
    roster_size: int
    named: int
    """명단의 사람에게 맺힌 발화 수입니다."""

    labeled: int
    """화자가 적혀 있지만 명단에서 못 찾은 발화 수입니다."""

    @property
    def speaker_state(self) -> SpeakerStateName:
        """발화가 없으면 `NONE`, 전부 맺혔으면 `NAMED`, 하나라도 못 맺었으면 `LABELED` 입니다."""
        if not self.utterances:
            return "NONE"
        return "NAMED" if self.labeled == 0 else "LABELED"


def read_note(text: str) -> NoteDocument:
    """회의록 markdown 한 장을 발화로 읽습니다."""
    lines = text.splitlines()
    roster = _roster(lines)
    turns = list(_turns(lines))
    utterances = []
    named = 0
    for sequence, (label, words) in enumerate(turns, start=1):
        person = roster.get(label.lower())
        named += person is not None
        utterances.append(
            SpokenLine(
                sequence=sequence,
                speaker=person or label,
                text=" ".join(words),
                finalized_after_ms=0,
            )
        )
    return NoteDocument(tuple(utterances), len(set(roster.values())), named, len(turns) - named)


def _turns(lines: list[str]) -> Iterator[tuple[str, list[str]]]:
    """화자 접두로 시작해 빈 줄이나 제목이나 표에서 끝나는 발화들입니다."""
    label: str | None = None
    words: list[str] = []
    for line in lines:
        stripped = line.strip()
        match = _SPEAKER.match(line)
        if match:
            if label is not None:
                yield label, words
            said = match.group(2).strip()
            is_turn = _is_speaker(match.group(1)) and not _LINK_ONLY.match(said)
            label, words = (match.group(1).strip(), [said]) if is_turn else (None, [])
        elif not stripped or stripped.startswith(("#", "|")):
            if label is not None:
                yield label, words
            label, words = None, []
        elif label is not None:
            words.append(stripped)
    if label is not None:
        yield label, words


def _is_speaker(label: str) -> bool:
    lowered = label.strip().lower()
    return (
        lowered not in _NOT_SPEAKERS
        and not lowered.startswith("from ")
        and not re.fullmatch(_ROSTER_WORDS, lowered)
    )


def _roster(lines: list[str]) -> dict[str, str]:
    """명단의 약칭·이름·첫 이름·핸들을 소문자 키로, 사람의 이름을 값으로 둡니다.

    **두 사람에게 걸리는 키는 버립니다.** `Michael Dawson` 과 `Michael Ficarra` 가 같이 있으면
    `michael` 로는 누구인지 모릅니다. 먼저 나온 사람에게 붙이면 오귀속이 됩니다.
    """
    claims: dict[str, set[str]] = {}
    for index, line in enumerate(lines):
        if label := _ROSTER_LABEL.match(line):
            rest = label.group(2).strip(" *_")
            entries = rest.split(",") if rest else list(_block(lines[index + 1 :]))
        elif _ROSTER_HEADING.match(line):
            entries = list(_block(lines[index + 1 :]))
        else:
            continue
        for entry in entries:
            _claim_keys(claims, entry)
    return {key: next(iter(persons)) for key, persons in claims.items() if len(persons) == 1}


def _block(following: list[str]) -> Iterator[str]:
    """명단 제목 아래의 표 행이나 목록 행입니다. 빈 줄을 건넌 뒤 모양이 끊기면 멈춥니다."""
    started = False
    for line in following:
        stripped = line.strip()
        if not stripped:
            if started:
                return
            continue
        if stripped.startswith("|"):
            started = True
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            if len(cells) >= 2 and cells[0] and not set(cells[0]) <= set("-: "):
                if cells[0].lower() != "name":
                    yield f"{cells[0]} ({cells[1]})"
        elif bullet := _BULLET.match(line):
            started = True
            yield bullet.group(1)
        else:
            return


def _claim_keys(claims: dict[str, set[str]], entry: str) -> None:
    person = re.split(r"\s+-\s+|\s*\(|\s*@", entry.strip())[0].strip(" *_")
    if not person:
        return
    keys = {person.lower(), person.split()[0].lower()}
    keys |= {found.lower() for found in _ABBREVIATION.findall(entry)}
    keys |= {found.lower() for found in _HANDLE.findall(entry)}
    for key in keys:
        claims.setdefault(key, set()).add(person)

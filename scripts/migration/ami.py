"""AMI Meeting Corpus 의 NXT stand-off XML 을 발화로 읽습니다.

본문(`words`)과 주석이 다른 파일에 있고, 주석은 `words.xml#id(a)..id(b)` 범위로 본문을
가리킵니다. 범위를 푸는 자리는 `WordFiles.resolve` 하나이고 층마다 그것을 씁니다.

**풀지 못한 참조를 조용히 버리지 않고 셉니다.** 일부만 빠지면 결과가 그럴듯해 보여서 알아채지
못합니다.

발화 하나는 세그먼트 하나입니다. 글자는 범위 안의 `w` 만 잇습니다 — `vocalsound`·`disfmarker`·
`gap` 이 같은 범위에 섞여 있습니다. 시각은 세그먼트의 끝 시각이고 실제 값입니다. 화자는 채널
문자(`A`~`D`)라 이름이 아닙니다.

XML 은 개발자가 받아 둔 공개 코퍼스 파일을 로컬에서 한 번 읽습니다. 서비스 경로도 네트워크
입력도 아니라서 `defusedxml` 을 들이지 않습니다.
"""

import hashlib
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from benchmarks.datasets.card import Access, DatasetCard, Format, Visibility, load_card
from benchmarks.datasets.loading import SpokenLine, TranscriptSession
from benchmarks.datasets.validate import require_matches
from scripts.migration.catalog import with_body_shas, write_card, write_index
from scripts.migration.store import write_sessions

__all__ = ["AmiMeeting", "WordFiles", "meeting_ids", "migrate_ami", "read_meeting", "read_summary"]

_NITE_ID = "{http://nite.sourceforge.net/}id"
_SECTIONS = ("abstract", "actions", "decisions", "problems")
"""사람이 쓴 회의 요약의 절입니다. 앞의 셋이 우리 회의 분석 세 섹션과 대응하고 `problems` 는
대응하는 섹션이 없습니다."""

_SCENARIO = frozenset({"ES", "IS", "TS"})
"""역할을 나눠 제품을 설계하는 각본 회의의 접두입니다. 나머지(`EN`·`IB`·`IN`)는 실제 회의입니다."""

_RELEASE = "AMI Manual Annotations 1.7 (2014-06-16)"
_HREF = re.compile(r"^(?P<file>[^#]+)#id\((?P<first>[^)]+)\)(?:\.\.id\((?P<last>[^)]+)\))?$")


@dataclass(frozen=True, slots=True)
class _Element:
    tag: str
    text: str
    punc: bool


@dataclass(frozen=True, slots=True)
class AmiMeeting:
    """회의 하나를 읽은 것입니다."""

    utterances: tuple[SpokenLine, ...]
    unresolved: int
    """풀지 못한 범위 참조 수입니다. 0 이 아니면 발화가 빠진 것입니다."""


class WordFiles:
    """`words/` 의 파일을 한 번씩만 읽어 두고 범위 참조를 풉니다."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._loaded: dict[str, tuple[tuple[_Element, ...], dict[str, int]]] = {}

    def resolve(self, href: str) -> tuple[_Element, ...] | None:
        """`파일#id(a)..id(b)` 나 `파일#id(a)` 가 가리키는 요소입니다. 못 풀면 `None` 입니다."""
        match = _HREF.match(href)
        if match is None:
            return None
        loaded = self._load(match["file"])
        if loaded is None:
            return None
        elements, positions = loaded
        first = positions.get(match["first"])
        last = positions.get(match["last"] or match["first"])
        if first is None or last is None or last < first:
            return None
        return elements[first : last + 1]

    def _load(self, name: str) -> tuple[tuple[_Element, ...], dict[str, int]] | None:
        if name not in self._loaded:
            path = self._folder / name
            if not path.is_file():
                return None
            root = ET.parse(path).getroot()  # noqa: S314
            elements = tuple(
                _Element(child.tag, (child.text or "").strip(), child.get("punc") == "true")
                for child in root
            )
            positions = {
                identity: index
                for index, child in enumerate(root)
                if (identity := child.get(_NITE_ID)) is not None
            }
            self._loaded[name] = (elements, positions)
        return self._loaded[name]


def meeting_ids(corpus: Path) -> tuple[str, ...]:
    """세그먼트가 있는 회의의 식별자입니다."""
    return tuple(sorted({path.name.split(".")[0] for path in (corpus / "segments").glob("*.xml")}))


def read_meeting(corpus: Path, meeting: str) -> AmiMeeting:
    """회의 하나의 채널별 세그먼트를 시작 시각순 발화로 읽습니다."""
    words = WordFiles(corpus / "words")
    spans: list[tuple[float, str, float, str]] = []
    unresolved = 0
    for path in sorted((corpus / "segments").glob(f"{meeting}.*.segments.xml")):
        channel = path.name.split(".")[1]
        for segment in ET.parse(path).getroot():  # noqa: S314
            text = _text_of(segment, words)
            if text is None:
                unresolved += 1
            elif text:
                start = float(segment.attrib["transcriber_start"])
                end = float(segment.attrib["transcriber_end"])
                spans.append((start, channel, end, text))
    spans.sort()
    utterances = tuple(
        SpokenLine(
            sequence=sequence, speaker=channel, text=text, finalized_after_ms=round(end * 1000)
        )
        for sequence, (_, channel, end, text) in enumerate(spans, start=1)
    )
    return AmiMeeting(utterances, unresolved)


def _text_of(segment: ET.Element, words: WordFiles) -> str | None:
    """세그먼트가 가리키는 단어를 잇습니다. 참조 하나라도 못 풀면 `None` 입니다."""
    parts: list[str] = []
    for child in segment:
        href = child.get("href")
        resolved = words.resolve(href) if href else None
        if resolved is None:
            return None
        for element in resolved:
            if element.tag != "w" or not element.text:
                continue
            if element.punc and parts:
                parts[-1] += element.text
            else:
                parts.append(element.text)
    return " ".join(parts)


def read_summary(corpus: Path, meeting: str) -> dict[str, tuple[str, ...]] | None:
    """회의 요약의 절마다 문장입니다. 요약이 없는 회의는 `None` 입니다.

    요약 문장은 본문을 범위로 가리키지 않고 글자를 직접 담습니다. 근거 발화와의 연결은
    `extractive` 층에 있고 여기서는 읽지 않습니다.
    """
    path = corpus / "abstractive" / f"{meeting}.abssumm.xml"
    if not path.is_file():
        return None
    root = ET.parse(path).getroot()  # noqa: S314
    return {
        section: tuple(
            text
            for sentence in root.iterfind(f"{section}/sentence")
            if (text := (sentence.text or "").strip())
        )
        for section in _SECTIONS
    }


def migrate_ami(source: Path, *, out: Path) -> tuple[str, ...]:
    """AMI 를 카드·색인·store 로 옮기고 검증기로 확인합니다.

    Raises:
        ValueError: 회의가 하나도 없거나 풀지 못한 범위 참조가 있습니다. 빈 카드나 발화가 빠진
            카드를 만들지 않습니다.
    """
    found = meeting_ids(source)
    if not found:
        raise ValueError(f"{source}: 세그먼트가 있는 회의가 없습니다. manual 폴더를 가리킵니다")
    meetings = {meeting: read_meeting(source, meeting) for meeting in found}
    broken = sorted(meeting for meeting, read in meetings.items() if read.unresolved)
    if broken:
        raise ValueError(f"풀지 못한 범위 참조가 있는 회의: {', '.join(broken)}")
    card = _card(len(meetings))
    write_card(card, out)
    sessions = [
        _session(meeting, read, card) for meeting, read in meetings.items() if read.utterances
    ]
    rows = [_index_row(source, meeting, read) for meeting, read in meetings.items()]
    write_index(card, with_body_shas(rows, sessions), out)
    write_sessions(sessions, out / "store" / card.name)
    require_matches(load_card(card.name, root=out), root=out)
    return (card.name,)


def _card(size: int) -> DatasetCard:
    name = f"ami-meetings-{size}"
    return DatasetCard(
        name=name,
        unit="meeting",
        size=size,
        visibility=Visibility.FULL,
        access=Access.PUBLIC,
        redistributable=True,
        fetch=(
            f"{_RELEASE} 를 http://corpus.amiproject.org/ 에서 받아 풀고 `uv run python -m "
            f"scripts.migrate_datasets ami --source <manual 폴더>` 로 `datasets/store/{name}/` 를 "
            "만듭니다."
        ),
        format=Format.PARQUET,
        tier="gold",
        license="CC BY 4.0",
        source=(
            f"AMI Meeting Corpus {_RELEASE}. CC BY 4.0 이라 쓸 때 출처를 밝힙니다. "
            "원천: http://corpus.amiproject.org/"
        ),
        collected_by="AMI 프로젝트 주석자가 전사하고 요약",
        description=(
            "읽은 층은 words · segments · abstractive 셋입니다. 나머지 주석 층은 읽지 않았습니다.\n"
            "화자는 채널 문자(A~D)라 이름이 아닙니다.\n"
            "요약이 없는 회의가 있고 색인의 `has_summary` 가 가릅니다.\n"
            "발화의 끝 시각은 실제 값이지만 `restore.to_transcript` 가 겹친 발화의 끝을 밉니다. "
            "시각이나 말 겹침을 재는 실험에 쓰지 않습니다.\n"
            "영어입니다.\n"
        ),
    )


def _index_row(source: Path, meeting: str, read: AmiMeeting) -> dict[str, object]:
    """회의 한 건의 발화 수와 요약 절입니다. 재배포가 허락돼 요약 글자를 싣습니다."""
    summary = read_summary(source, meeting)
    return {
        "unit_id": meeting,
        "content_sha": _content_sha(source, meeting),
        "utterance_count": len(read.utterances),
        "channels": len({line.speaker for line in read.utterances}),
        "speaker_state": "LABELED",
        "meeting_type": _meeting_type(meeting),
        "has_summary": summary is not None,
        **{section: list(summary[section]) if summary else [] for section in _SECTIONS},
    }


def _content_sha(source: Path, meeting: str) -> str:
    """회의 하나의 단어와 세그먼트 파일 전부의 지문입니다."""
    digest = hashlib.sha256()
    paths = [
        *(source / "words").glob(f"{meeting}.*.xml"),
        *(source / "segments").glob(f"{meeting}.*.xml"),
    ]
    for path in sorted(paths):
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _meeting_type(meeting: str) -> str:
    return "scenario" if meeting[:2] in _SCENARIO else "non_scenario"


def _session(meeting: str, read: AmiMeeting, card: DatasetCard) -> TranscriptSession:
    return TranscriptSession.model_validate(
        {
            "session_id": meeting,
            "dataset": card.name,
            "meeting_type": _meeting_type(meeting),
            "speaker_state": "LABELED",
            "participants": [],
            "utterances": [line.model_dump(mode="json") for line in read.utterances],
        }
    )

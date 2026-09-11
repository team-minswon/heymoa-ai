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

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from benchmarks.datasets.loading import SpokenLine

__all__ = ["AmiMeeting", "WordFiles", "meeting_ids", "read_meeting"]

_NITE_ID = "{http://nite.sourceforge.net/}id"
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

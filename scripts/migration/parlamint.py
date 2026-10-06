"""ParlaMint-ES(스페인 하원 본회의 회의록)의 연속 회의를 표준 카드·색인·store 로 옮깁니다.

ParlaMint-ES 에는 본회의만 있고 위원회가 없습니다. 그래서 묶음은 **입법기마다 본회의 연속 회의
6개**입니다. 입법기 처음(구성·투표)과 끝(해산)은 형식 절차가 많아 입법기 가운데 6개를 고릅니다.

발화 하나는 TEI 의 `seg`(발언 안의 문단) 하나입니다. 본회의 하나가 문단 수백 개라 회의마다 앞에서
`_UTTERANCES_PER_MEETING` 개만 싣습니다. 화자는 `who` 를 명단의 이름으로 풀고, 의장석은 원본에
사람이 없어 `Presidencia` 로 둡니다. 원본에 시각이 없어 `finalized_after_ms` 는 0 입니다.

XML 은 개발자가 받아 둔 공개 코퍼스 파일을 로컬에서 한 번 읽습니다. 서비스 경로도 네트워크
입력도 아니라서 `defusedxml` 을 들이지 않습니다.
"""

import hashlib
import json
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from benchmarks.datasets.card import Access, DatasetCard, Format, Visibility, load_card
from benchmarks.datasets.loading import SpokenLine, TranscriptSession, load_store_sessions
from benchmarks.datasets.validate import load_index, require_matches
from scripts.migration.catalog import with_body_shas, write_card, write_index
from scripts.migration.store import write_sessions

__all__ = ["Sitting", "migrate_parlamint", "migrate_parlamint_ko", "read_sitting", "select_series"]

_TEI = "{http://www.tei-c.org/ns/1.0}"
_XML_ID = "{http://www.w3.org/XML/1998/namespace}id"
_RELEASE = "ParlaMint-ES 5.0"
_HANDLE = "http://hdl.handle.net/11356/2004"
_CHAIR = "Presidencia"
_MEETINGS_PER_SERIES = 6
_UTTERANCES_PER_MEETING = 150
"""본회의 하나는 문단 541개가 평균입니다. 번역과 판정 호출을 회의당 넷 안팎으로 묶으려고 자릅니다."""

_LEGISLATURES = ("10", "11", "12", "13", "14")
_ROMAN = {"10": "X", "11": "XI", "12": "XII", "13": "XIII", "14": "XIV"}


@dataclass(frozen=True, slots=True)
class Sitting:
    """본회의 하루입니다."""

    session_id: str
    date: str
    legislature: str
    session_number: str
    path: Path


def read_sitting(path: Path) -> Sitting:
    """머리의 `meeting` 셋에서 날짜·입법기·회기 번호를 읽습니다."""
    root = ET.parse(path).getroot()  # noqa: S314
    meetings = {
        kind: meeting.get("n") or ""
        for meeting in root.iter(f"{_TEI}meeting")
        for kind in ("sitting", "session", "term")
        if f"#parla.{kind}" in (meeting.get("ana") or "").split()
    }
    return Sitting(
        session_id=root.get(_XML_ID) or path.stem,
        date=meetings.get("sitting", ""),
        legislature=meetings.get("term", ""),
        session_number=meetings.get("session", ""),
        path=path,
    )


def select_series(sittings: Sequence[Sitting]) -> dict[str, tuple[Sitting, ...]]:
    """입법기마다 날짜순 가운데의 연속 6개입니다. 6개가 안 되는 입법기는 뺍니다."""
    series: dict[str, tuple[Sitting, ...]] = {}
    for legislature in _LEGISLATURES:
        ordered = sorted(
            (s for s in sittings if s.legislature == legislature), key=lambda s: s.date
        )
        if len(ordered) < _MEETINGS_PER_SERIES:
            continue
        start = (len(ordered) - _MEETINGS_PER_SERIES) // 2
        series[f"CD-{_ROMAN[legislature]}"] = tuple(ordered[start : start + _MEETINGS_PER_SERIES])
    return series


def _people(corpus: Path) -> dict[str, str]:
    root = ET.parse(corpus / "ParlaMint-ES-listPerson.xml").getroot()  # noqa: S314
    names: dict[str, str] = {}
    for person in root.iter(f"{_TEI}person"):
        name = person.find(f"{_TEI}persName")
        if name is not None:
            names[person.get(_XML_ID) or ""] = " ".join(
                part.text.strip() for part in name if part.text and part.text.strip()
            )
    return names


def _lines(path: Path, people: dict[str, str]) -> list[tuple[str, str]]:
    """발언 문단마다 (화자, 글) 입니다. 박수·소란 같은 끼어든 기록은 뺍니다."""
    root = ET.parse(path).getroot()  # noqa: S314
    lines: list[tuple[str, str]] = []
    for speech in root.iter(f"{_TEI}u"):
        who = (speech.get("who") or "").removeprefix("#")
        speaker = people.get(who, who) if who else _CHAIR
        for seg in speech.iter(f"{_TEI}seg"):
            text = " ".join("".join([seg.text or "", *(child.tail or "" for child in seg)]).split())
            if text:
                lines.append((speaker, text))
    return lines


def migrate_parlamint(source: Path, *, out: Path, store: Path | None = None) -> tuple[str, ...]:
    """ParlaMint-ES TEI 폴더에서 연속 회의 묶음을 골라 카드·색인·store 로 옮깁니다.

    Args:
        source: 받은 묶음을 푼 `ParlaMint-ES.TEI` 폴더입니다.
        out: 카드와 색인을 쓰는 `datasets/` 입니다.
        store: 본문을 쓰는 `store/` 입니다. 비우면 `out/store` 입니다.

    Raises:
        ValueError: 고른 회의가 없습니다.
    """
    sittings = [read_sitting(path) for path in sorted(source.glob("*/ParlaMint-ES_*.xml"))]
    series = select_series(sittings)
    if not series:
        raise ValueError(f"{source}: 연속 회의 묶음을 고르지 못했습니다. TEI 폴더를 가리킵니다")
    people = _people(source)
    card = _card(sum(len(chosen) for chosen in series.values()))
    sessions, rows = [], []
    for series_id, chosen in series.items():
        for sitting in chosen:
            lines = _lines(sitting.path, people)
            session = _session(sitting.session_id, lines[:_UTTERANCES_PER_MEETING], card.name)
            sessions.append(session)
            rows.append(_index_row(sitting, series_id, session, len(lines)))
    write_card(card, out)
    write_index(card, with_body_shas(rows, sessions), out)
    write_sessions(sessions, (store or out / "store") / card.name)
    require_matches(load_card(card.name, root=out), root=out)
    return (card.name,)


def migrate_parlamint_ko(source: Path, *, out: Path, store: Path | None = None) -> tuple[str, ...]:
    """원문 데이터셋의 세션마다 번역 캐시로 본문을 바꿔 한국어 번역본을 만듭니다.

    원문 카드·색인·store 는 고치지 않습니다. 화자·sequence·줄 수는 원문과 같습니다.

    Args:
        source: 번역 캐시 폴더입니다. `<세션>.json` 이 `{"lines": {sequence: 글}}` 입니다.

    Raises:
        ValueError: 원문 카드가 없거나, 번역이 없는 세션이나 빠진 줄이 있습니다. 일부만 옮긴
            번역본을 만들지 않습니다.
    """
    store = store or out / "store"
    originals = sorted((out / "cards").glob("parlamint-es-meetings-*.yaml"))
    if not originals:
        raise ValueError("원문 parlamint-es-meetings-* 카드가 없습니다. parlamint 를 먼저 돌립니다")
    original = load_card(originals[-1].stem, root=out)
    rows = {row["unit_id"]: row for row in load_index(original, root=out)}
    card = _card_ko(original)
    sessions, missing = [], []
    for session in load_store_sessions(store / original.name):
        lines = _cached_lines(source, session)
        if lines is None:
            missing.append(session.session_id)
            continue
        sessions.append(_translated(session, lines, card.name))
    if missing:
        raise ValueError(f"번역이 없거나 줄이 빠진 세션: {', '.join(missing)}")
    index = [{k: v for k, v in rows[s.session_id].items() if k != "body_sha"} for s in sessions]
    write_card(card, out)
    write_index(card, with_body_shas(index, sessions), out)
    write_sessions(sessions, store / card.name)
    require_matches(load_card(card.name, root=out), root=out)
    return (card.name,)


def _cached_lines(source: Path, session: TranscriptSession) -> dict[int, str] | None:
    path = source / f"{session.session_id}.json"
    if not path.is_file():
        return None
    cached = {int(k): v for k, v in json.loads(path.read_text(encoding="utf-8"))["lines"].items()}
    wanted = {line.sequence for line in session.utterances}
    return cached if wanted <= {k for k, v in cached.items() if v.strip()} else None


def _translated(
    session: TranscriptSession, lines: dict[int, str], dataset: str
) -> TranscriptSession:
    return session.model_copy(
        update={
            "dataset": dataset,
            "utterances": tuple(
                line.model_copy(update={"text": lines[line.sequence]})
                for line in session.utterances
            ),
        }
    )


def _session(session_id: str, lines: list[tuple[str, str]], dataset: str) -> TranscriptSession:
    return TranscriptSession(
        session_id=session_id,
        dataset=dataset,
        meeting_type="plenary",
        speaker_state="NAMED",
        participants=tuple(dict.fromkeys(s for s, _ in lines if s != _CHAIR)),
        utterances=tuple(
            SpokenLine(sequence=n, speaker=speaker, text=text, finalized_after_ms=0)
            for n, (speaker, text) in enumerate(lines, start=1)
        ),
    )


def _index_row(
    sitting: Sitting, series_id: str, session: TranscriptSession, source_lines: int
) -> dict[str, object]:
    return {
        "unit_id": sitting.session_id,
        "content_sha": hashlib.sha256(sitting.path.read_bytes()).hexdigest(),
        "series_id": series_id,
        "date": sitting.date,
        "legislature": sitting.legislature,
        "session_number": sitting.session_number,
        "utterance_count": len(session.utterances),
        "source_utterance_count": source_lines,
        "speaker_state": "NAMED",
    }


_SHARED = {
    "unit": "meeting",
    "visibility": Visibility.FULL,
    "access": Access.PUBLIC,
    "redistributable": True,
    "format": Format.PARQUET,
    "tier": "gold",
    "license": "CC BY 4.0",
    "collected_by": "ECPC 연구 그룹이 스페인 하원 누리집 회의록을 TEI 로 정리",
}


def _card(size: int) -> DatasetCard:
    name = f"parlamint-es-meetings-{size}"
    return DatasetCard(
        name=name,
        size=size,
        fetch=(
            f"{_RELEASE} 의 `ParlaMint-ES.tgz` 를 {_HANDLE} 에서 받아 풀고 `uv run python -m "
            "scripts.migrate_datasets parlamint --source <ParlaMint-ES.TEI 폴더> --store "
            f"<store>` 로 `store/{name}/` 를 만듭니다."
        ),
        source=(
            f"{_RELEASE} (CLARIN.SI, {_HANDLE}). 스페인 하원(Congreso de los Diputados) 본회의 "
            "회의록입니다. CC BY 4.0 이라 쓸 때 출처를 밝힙니다."
        ),
        description=(
            "- language: es\n"
            "본회의만 있고 위원회가 없습니다. 입법기 X~XIV 마다 날짜순 가운데의 본회의 6개가 "
            "한 묶음이고, 색인의 `series_id`·`date` 가 묶음과 순서입니다.\n"
            "발화는 발언 안의 문단(TEI `seg`) 하나입니다. 박수·소란 기록은 뺐습니다.\n"
            f"회의마다 앞 {_UTTERANCES_PER_MEETING} 문단만 실었습니다. 원래 문단 수는 색인의 "
            "`source_utterance_count` 입니다. 회의 뒷부분의 안건은 빠집니다.\n"
            f"의장석은 원본에 사람이 없어 화자가 `{_CHAIR}` 입니다. 나머지 화자는 명단의 이름입니다.\n"
            "원본에 시각이 없어 `finalized_after_ms` 가 0 입니다.\n"
        ),
        **_SHARED,
    )


def _card_ko(original: DatasetCard) -> DatasetCard:
    name = original.name.replace("parlamint-es-", "parlamint-es-ko-")
    return DatasetCard(
        name=name,
        size=original.size,
        fetch=(
            f"`{original.name}` store 를 먼저 만들고 `uv run python -m scripts.migration."
            "parlamint_translate` 로 번역 캐시를 채운 뒤 `uv run python -m "
            "scripts.migrate_datasets parlamint-ko --source <번역 캐시 폴더> --store <store>` "
            f"로 `store/{name}/` 를 만듭니다."
        ),
        source=(
            f"{original.source} 이 데이터셋은 그 번역 파생물이라 같은 라이선스와 출처를 따릅니다."
        ),
        description=(
            "- language: ko\n"
            f"ParlaMint-ES 원문을 Codex gpt-6-luna(low) 로 스페인어에서 한국어로 직역했습니다(영어 경유 없음). 원문은 `{original.name}` "
            "입니다. 번역 날짜는 2026-10 입니다.\n"
            "화자·sequence·줄 수·묶음(`series_id`)은 원문과 같고 본문만 다릅니다.\n"
            "회의 말투는 한국 회의 구어로 옮겼고, 의회 의례 표현은 뜻이 통하게 바꿨습니다. "
            "사람·정당·기관 이름은 원문 표기를 살렸습니다.\n"
            "원문 카드의 나머지 한계(문단 상한·시각 없음·의장석 화자)를 그대로 받습니다.\n"
        ),
        **_SHARED,
    )

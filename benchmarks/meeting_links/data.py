"""회의 간 연결 실험의 표본입니다. 같은 프로젝트(연속 회의 묶음)의 회의를 날짜순으로 둡니다.

원천은 공개 연속 회의를 한국어로 옮겨 실시간 분류를 돌린 결과 JSON 입니다. 본문은 레포 밖(`EXPERIMENT_HOME`)에만
둡니다. 운영 DB(복원본 포함)는 읽지 않습니다 — 운영 사용자 데이터는 실험과 벤치마크 버킷에 넣지 않습니다(APP-1372).
"""

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

from benchmarks.meeting_links.inputs import MeetingInputs, Proposal, Utterance

__all__ = ["EXPERIMENT_HOME", "Meeting", "Section", "Series", "load_all", "split_of"]

EXPERIMENT_HOME = Path(
    os.environ.get("MEETING_LINKS_HOME", Path.home() / "heymoa-experiments/cross-meeting-links")
)
_HOLDOUT_SHARE = 30
"""확인용으로 떼는 묶음의 백분율입니다. 확인용은 마지막에만 엽니다."""


@dataclass(frozen=True, slots=True)
class Section:
    """회의 요약의 안건 섹션 하나입니다. 철회 뺀 명제는 정확히 한 섹션에 있습니다."""

    title: str
    members: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Meeting:
    inputs: MeetingInputs
    date: str
    title: str
    sections: tuple[Section, ...] = ()
    """제품 요약을 돌린 결과입니다. 아직 안 돌렸으면 비어 있고 안건 간 연결을 못 잽니다."""


@dataclass(frozen=True, slots=True)
class Series:
    id: str
    source: str
    meetings: tuple[Meeting, ...]


def split_of(series_id: str) -> str:
    """묶음 단위로 조정용·확인용을 가릅니다. 해시라 실행마다 같습니다."""
    bucket = int(hashlib.sha256(series_id.encode()).hexdigest(), 16) % 100
    return "holdout" if bucket < _HOLDOUT_SHARE else "tune"


def load_all() -> tuple[Series, ...]:
    return _load_json(EXPERIMENT_HOME / "series")


def _load_json(folder: Path) -> tuple[Series, ...]:
    """`series/<id>.json`: {"id","source","meetings":[{"id","date","title","utterances":[[seq,speaker,text]],
    "proposals":[[id,kind,content,[seq...]]]}]}"""
    if not folder.exists():
        return ()
    series = []
    for path in sorted(folder.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        meetings = tuple(
            Meeting(
                MeetingInputs(
                    m["id"],
                    tuple(Utterance(s, sp, t) for s, sp, t in m["utterances"]),
                    tuple(
                        Proposal(i, k, c, "OPEN", tuple(seq), None)
                        for i, k, c, seq in m["proposals"]
                    ),
                    (),
                ),
                m["date"],
                m.get("title", ""),
                _override_sections(m["id"])
                or tuple(Section(s["title"], tuple(s["members"])) for s in m.get("sections", ()))
                or _cached_sections(m["id"]),
            )
            for m in raw["meetings"]
            if m["proposals"]
        )
        if len(meetings) >= 2:
            series.append(Series(raw["id"], raw["source"], meetings))
    return tuple(series)


def _override_sections(meeting_id: str) -> tuple[Section, ...]:
    """`MEETING_LINKS_SECTIONS_DIR` 가 있으면 그 폴더의 섹션을 먼저 씁니다(실시간 안건 세션이 내보낸 주제 구조)."""
    folder = os.environ.get("MEETING_LINKS_SECTIONS_DIR")
    path = Path(folder) / f"{meeting_id}.json" if folder else None
    if path is None or not path.exists():
        return ()
    raw = json.loads(path.read_text(encoding="utf-8"))
    sections = raw["sections"] if isinstance(raw, dict) else raw
    return tuple(Section(s["title"], tuple(s["members"])) for s in sections)


def _cached_sections(meeting_id: str) -> tuple[Section, ...]:
    """`sections/<회의>.json` 캐시입니다. 운영 회의는 옛 분석 형식이라 요약을 다시 돌려 채웁니다."""
    if found := _override_sections(meeting_id):
        return found
    path = EXPERIMENT_HOME / "sections" / f"{meeting_id}.json"
    if not path.exists():
        return ()
    raw = json.loads(path.read_text(encoding="utf-8"))
    return tuple(Section(s["title"], tuple(s["members"])) for s in raw["sections"])

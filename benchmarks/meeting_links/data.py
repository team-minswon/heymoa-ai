"""회의 간 연결 실험의 표본입니다. 같은 프로젝트(연속 회의 묶음)의 회의를 날짜순으로 둡니다.

원천은 둘입니다. 운영 복원 DB(동의받은 내부 회의)와, 공개 연속 회의를 한국어로 옮겨 실시간 분류를
돌린 결과 JSON 입니다. 본문은 레포 밖(`EXPERIMENT_HOME`)에만 둡니다.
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
_DSN = "host=127.0.0.1 port=55433 user=postgres password=poc dbname={}"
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
    return (*_load_ops(), *_load_json(EXPERIMENT_HOME / "series"))


def _load_ops() -> tuple[Series, ...]:
    import psycopg

    # 최신 복원(srv1007)은 회의 순서와 명제가 한 DB 에 있습니다. 없으면 옛 두 DB 를 씁니다
    db = os.environ.get("MEETING_LINKS_OPS_DB", "srv1007")
    order_db = os.environ.get("MEETING_LINKS_OPS_DB", "srv1007")

    try:
        with psycopg.connect(_DSN.format(order_db), connect_timeout=3) as conn:
            notes = conn.execute(
                """select n.project_id, n.id, to_char(coalesce(n.meeting_started_at, n.created_at), 'YYYY-MM-DD'),
                          coalesce(n.title, '')
                   from notes n where n.project_id is not null and n.meeting_ended_at is not null
                   order by 1, coalesce(n.meeting_started_at, n.created_at)"""
            ).fetchall()
    except psycopg.OperationalError as error:
        # 운영 표본이 조용히 빠지면 회차가 멀쩡해 보이므로 멈춥니다(10-07 실측: 컨테이너가 내려가 3시간치 회차에서 ops 누락)
        raise RuntimeError(f"운영 복원 DB({order_db})를 읽지 못했습니다: {error}") from error
    by_project: dict[str, list[tuple[str, str, str]]] = {}
    for project, note, date, title in notes:
        by_project.setdefault(project, []).append((note, date, title))
    series = []
    with psycopg.connect(_DSN.format(db)) as conn:
        for project, rows in by_project.items():
            meetings = [m for m in (_ops_meeting(conn, *row) for row in rows) if m.inputs.proposals]
            if len(meetings) >= 2:
                series.append(Series(f"ops:{project}", "ops", tuple(meetings)))
    return tuple(series)


def _ops_meeting(conn: object, note_id: str, date: str, title: str) -> Meeting:
    utterances = conn.execute(  # type: ignore[attr-defined]
        "select sequence, speaker_label, text from transcript_segments where note_id=%s order by sequence",
        (note_id,),
    ).fetchall()
    proposals = conn.execute(  # type: ignore[attr-defined]
        """with latest as (select distinct on (proposal_id) * from proposals order by proposal_id, revision desc)
           select l.proposal_id, l.kind, l.content, l.status, array_agg(distinct s.sequence order by s.sequence)
           from latest l join proposal_citations pc on pc.proposal_id=l.proposal_id and pc.revision=l.revision
           join transcript_segments s on s.id=pc.transcript_segment_id
           where s.note_id=%s and l.close_reason is distinct from 'RETRACTED'
           group by 1,2,3,4 order by min(s.sequence)""",
        (note_id,),
    ).fetchall()
    inputs = MeetingInputs(
        note_id,
        tuple(Utterance(s, speaker, text) for s, speaker, text in utterances),
        tuple(Proposal(i, k, c, st, tuple(seq), None) for i, k, c, st, seq in proposals),
        (),
    )
    return Meeting(inputs, date, title, _cached_sections(note_id))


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

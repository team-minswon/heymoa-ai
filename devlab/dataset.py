"""devlab이 서빙할 목데이터입니다. eval 골든 데이터셋을 워크스페이스 하나로 합칩니다.

**새 목데이터를 쓰지 않는 이유**는 두 벌이 되면 갈라지기 때문입니다. eval이 보는 전사와
devlab에서 사람이 보는 전사가 같아야, 여기서 발견한 것을 eval 케이스로 바로 옮길 수 있습니다.

합치는 방법은 제목을 키로 씁니다 — `chat_data`의 케이스들이 같은 회의를 여러 파일에서
참조하는데(`7월 4주차 배포 회의`가 셋), id는 `workspace_notes`·`note_bodies`에만 있고
케이스 본문(`note`)에는 없어서 제목만이 공통입니다.

진행 중인 회의(live)는 분석 eval의 긴 전사(`long-commerce-release`)를 씁니다. `chat_data`의
회의는 3~5줄이라 실시간으로 자라는 것을 볼 시간이 없습니다.
"""

import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
CHAT_DATA = REPO_ROOT / "tests" / "eval" / "chat_data"
LIVE_SOURCE = REPO_ROOT / "tests" / "eval" / "data" / "long-commerce-release.json"

WORKSPACE_ID = "0WSPACE000001"
LIVE_NOTE_ID = "0LIVENOTE0001"
SEGMENT_MS = 30_000
"""전사 한 줄의 offset 간격입니다. 실제 값이 아니라 순서를 만드는 자리표시입니다."""

DEFAULT_SPEED_S = 3.0
"""live 회의에서 한 줄이 공개되는 간격(초)입니다. `DEVLAB_SPEED`로 덮습니다."""

_GENERATED_CREATED_AT = "2026-07-15T00:00:00Z"
"""`workspace_notes`에 없던 노트의 생성 시각입니다. 목록에서 순서만 만듭니다."""


@dataclass
class Note:
    """노트 하나입니다. 전사는 화면에 뜨는 문자열 그대로 둡니다.

    계약(`InternalNoteContextResponse`)의 전사 항목이 `{text, startMs}`뿐이라 화자가
    text 안에 들어가야 합니다. 그래서 여기서도 화자를 따로 들고 있지 않습니다.
    """

    id: str
    title: str
    created_at: str
    transcript: list[str]
    language: str = "ko"
    participants: list[str] = field(default_factory=list)
    analysis: dict[str, str] | None = None
    """분석 callback이 도착하면 채워집니다. 처음에는 전부 비어 있습니다."""
    live: bool = False


@dataclass
class Meeting:
    """live 노트의 재생 상태입니다.

    **배경 태스크가 없습니다.** 공개된 줄 수는 읽는 시점에 경과 시간으로 계산합니다 —
    계약이 "답변은 질문 시점의 스냅숏"이라 매 턴 다시 당겨가므로, 읽을 때 계산하는 것이
    같은 결과를 내고 정리할 태스크도 없습니다.
    """

    speed_s: float = DEFAULT_SPEED_S
    playing: bool = False
    ended: bool = False
    _banked: float = 0.0
    """일시정지 시점까지 누적된 초입니다."""
    _resumed_at: float | None = None

    def elapsed(self) -> float:
        if self._resumed_at is None:
            return self._banked
        return self._banked + (time.monotonic() - self._resumed_at)

    def play(self) -> None:
        if self._resumed_at is None and not self.ended:
            self._resumed_at = time.monotonic()
            self.playing = True

    def pause(self) -> None:
        self._banked = self.elapsed()
        self._resumed_at = None
        self.playing = False

    def end(self) -> None:
        self.pause()
        self.ended = True

    def reset(self) -> None:
        self._banked = 0.0
        self._resumed_at = None
        self.playing = False
        self.ended = False

    def revealed(self, transcript: list[str]) -> list[str]:
        if self.ended:
            return transcript
        return transcript[: int(self.elapsed() / self.speed_s)]


class Workspace:
    """워크스페이스 하나와 live 회의 시계를 들고 있습니다. devlab 서버의 유일한 상태입니다."""

    def __init__(self, speed_s: float = DEFAULT_SPEED_S) -> None:
        self.meeting = Meeting(speed_s=speed_s)
        live = _live_note()
        self.live_id = live.id
        self.notes: dict[str, Note] = {live.id: live}
        for note in _merged_notes():
            self.notes.setdefault(note.id, note)

    def live_note(self) -> Note:
        return self.notes[self.live_id]

    def transcript(self, note: Note) -> list[str]:
        """지금 시점에 읽을 수 있는 전사입니다. live 노트만 시계를 따릅니다."""
        return self.meeting.revealed(note.transcript) if note.live else note.transcript

    def meeting_status(self, note: Note) -> str:
        if not note.live:
            return "ENDED"
        return "ENDED" if self.meeting.ended else "IN_PROGRESS"

    def note_context(self, note_id: str) -> dict[str, Any] | None:
        """`GET /internal/v1/notes/{noteId}/context`의 data입니다."""
        note = self.notes.get(note_id)
        if note is None:
            return None
        return {
            "noteId": note.id,
            "title": note.title,
            "meetingStatus": self.meeting_status(note),
            "transcript": [
                {"text": line, "startMs": i * SEGMENT_MS}
                for i, line in enumerate(self.transcript(note))
            ],
            "analysis": note.analysis,
        }

    def notes_list(self) -> list[dict[str, Any]]:
        """`GET /internal/v1/workspaces/{workspaceId}/notes`의 data.notes입니다."""
        return [
            {
                "noteId": note.id,
                "title": note.title,
                "meetingStatus": self.meeting_status(note),
                "createdAt": note.created_at,
                "hasAnalysis": note.analysis is not None,
            }
            for note in self.notes.values()
        ]


def _live_note() -> Note:
    raw = json.loads(LIVE_SOURCE.read_text(encoding="utf-8"))
    return Note(
        id=LIVE_NOTE_ID,
        title=str(raw["name"]),
        created_at=datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        transcript=[f"{speaker}: {text}" for speaker, text in raw["segments"]],
        language=str(raw.get("language", "ko")),
        participants=[str(p) for p in raw.get("participants", [])],
        live=True,
    )


def _merged_notes() -> list[Note]:
    """`chat_data`의 케이스들을 노트 목록 하나로 합칩니다.

    같은 제목이 여러 케이스에 나오면 **전사가 긴 쪽**을 씁니다. 케이스마다 정보를 일부러
    덜어낸 판본이 있어서, 짧은 쪽을 고르면 devlab에서 물어볼 것이 없어집니다.
    """
    ids: dict[str, str] = {}
    created: dict[str, str] = {}
    transcripts: dict[str, list[str]] = {}

    for path in sorted(CHAT_DATA.glob("*.json")):
        case = json.loads(path.read_text(encoding="utf-8"))
        for entry in case.get("workspace_notes", []):
            title = str(entry["title"])
            ids.setdefault(title, str(entry["noteId"]))
            created.setdefault(title, str(entry.get("createdAt", _GENERATED_CREATED_AT)))
        bodies: list[tuple[str | None, dict[str, Any]]] = [
            (str(note_id), body) for note_id, body in case.get("note_bodies", {}).items()
        ]
        if case.get("note"):
            bodies.append((None, case["note"]))
        for note_id, body in bodies:
            title = str(body["title"])
            if note_id:
                ids.setdefault(title, note_id)
            lines = [str(line) for line in body.get("transcript", [])]
            if len(lines) > len(transcripts.get(title, [])):
                transcripts[title] = lines

    notes: list[Note] = []
    for n, title in enumerate(transcripts, start=1):
        notes.append(
            Note(
                id=ids.get(title, f"0DEVNOTE{n:05d}"),
                title=title,
                created_at=created.get(title, _GENERATED_CREATED_AT),
                transcript=transcripts[title],
            )
        )
    return notes

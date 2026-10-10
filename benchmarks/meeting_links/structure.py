"""CS: 프로젝트 압축 구조입니다. 회의를 시간 순서로 쌓으며 줄기마다 지금 유효한 결정·열린 항목·하위 줄기·사건 흐름을 남깁니다.

새 회의는 지난 명제 전부가 아니라 이 구조에 붙습니다. 항목 연결의 후보는 유효·열린 항목뿐이고, 닫히거나 바뀐 항목은
사건 흐름으로만 남습니다. 주제는 회의당 한 번 줄기에 붙입니다(같은 주제·하위·상위·새 줄기).
"""

from dataclasses import dataclass, field
from typing import Any

from benchmarks.meeting_links.propositions import PastItem

_CLOSE = {"완료": "끝남", "해결": "끝남", "대체": "바뀜", "취소": "바뀜"}
_OPEN_KINDS = frozenset({"DECISION", "ACTION_ITEM", "QUESTION", "ISSUE"})


@dataclass(slots=True)
class Thread:
    id: str
    title: str
    parent: str | None
    items: dict[str, PastItem] = field(default_factory=dict)
    """지금 유효한 결정과 열린 할 일·질문·이슈입니다."""
    meetings: list[str] = field(default_factory=list)
    last_date: str = ""
    events: list[dict[str, Any]] = field(default_factory=list)

    def state(self) -> str:
        if not self.events:
            return "열림"
        last = self.events[-1]["event"]
        if last in ("끝남", "바뀜") and not any(i.kind in ("ACTION_ITEM", "QUESTION", "ISSUE") for i in self.items.values()):
            return "끝남" if last == "끝남" else "정해짐"
        if any(i.kind == "DECISION" for i in self.items.values()):
            return "진행 중" if any(i.kind == "ACTION_ITEM" for i in self.items.values()) else "정해짐"
        return "열림"


@dataclass(slots=True)
class Structure:
    threads: dict[str, Thread] = field(default_factory=dict)
    item_thread: dict[str, str] = field(default_factory=dict)

    def pool(self) -> list[PastItem]:
        return [item for t in self.threads.values() for item in t.items.values()]

    def render(self, limit: int) -> tuple[list[str], dict[str, str]]:
        """줄기마다 한 줄 요약과 항목 몇 개입니다. 최근에 다룬 줄기부터, 오래 쉰 줄기도 남깁니다."""
        ordered = sorted(self.threads.values(), key=lambda t: t.last_date, reverse=True)
        labels = {f"J{i}": t.id for i, t in enumerate(ordered, start=1)}
        lines = []
        for lab, tid in labels.items():
            t = self.threads[tid]
            items = "; ".join(f"[{i.kind}] {i.content}" for i in list(t.items.values())[-limit:])
            lines.append(f"{lab} 「{t.title}」 상태 {t.state()} · 마지막 {t.last_date} · {items}")
        return lines, labels

    def attach(self, meeting_id: str, date: str, topic_title: str, items: list[PastItem], thread: str | None, relation: str) -> str:
        """주제를 줄기에 붙이고 그 주제의 항목을 줄기에 더합니다. 붙인 줄기 id 를 돌려줍니다."""
        if thread is None or relation == "새 줄기":
            tid = f"{meeting_id}:{len(self.threads)}"
            self.threads[tid] = Thread(tid, topic_title, None)
        elif relation == "하위":
            tid = f"{meeting_id}:{len(self.threads)}"
            self.threads[tid] = Thread(tid, topic_title, thread)
        else:
            tid = thread
            if relation == "상위":
                self.threads[tid].title = topic_title
        t = self.threads[tid]
        t.meetings.append(meeting_id)
        t.last_date = date
        for item in items:
            if item.kind in _OPEN_KINDS:
                t.items[item.id] = item
                self.item_thread[item.id] = tid
                t.events.append({"date": date, "event": "열림" if item.kind != "DECISION" else "정해짐", "item": item.content})
        return tid

    def apply_link(self, date: str, past_id: str, fate: str, text: str) -> None:
        """닫음·바꿈이면 지난 항목을 구조에서 빼고 사건 흐름에 남깁니다."""
        tid = self.item_thread.get(past_id)
        if tid is None or fate not in _CLOSE:
            return
        t = self.threads[tid]
        old = t.items.pop(past_id, None)
        if old is not None:
            t.events.append({"date": date, "event": _CLOSE[fate], "item": old.content, "by": text})

    def snapshot(self) -> list[dict[str, Any]]:
        return [
            {
                "id": t.id,
                "title": t.title,
                "parent": t.parent,
                "state": t.state(),
                "meetings": t.meetings,
                "items": [{"kind": i.kind, "text": i.content} for i in t.items.values()],
                "events": t.events,
            }
            for t in self.threads.values()
        ]

"""프롬프트 본문의 슬롯에 실행마다 바뀌는 근거를 끼웁니다."""

import re
from collections.abc import Callable, Mapping

from langchain_core.messages import BaseMessage, SystemMessage

from heymoa.infrastructure.llm.prompts.source import PerRun, Stable, per_run, stable

__all__ = ["SLOT", "Sections", "assemble", "insert_before_slots", "slot_names"]

SLOT = re.compile(r"\{\{\s*([a-z][a-z0-9_]*)\s*\}\}")
"""프롬프트 본문에서 섹션이 들어갈 자리입니다."""

_BLANK_RUN = re.compile(r"\n{3,}")

type Sections = Mapping[str, str]
"""섹션 이름별 본문입니다. 순서는 슬롯이 부르지 않은 것을 뒤에 붙일 때의 순서입니다."""


def assemble(
    text: str,
    sections: Sections,
    *,
    filled_as: Callable[[str], BaseMessage] = SystemMessage,
    trailing: Callable[[str], BaseMessage] = SystemMessage,
) -> tuple[Stable, PerRun]:
    """본문과 섹션을 캐시 축에 맞춰 두 자리로 나눕니다.

    Args:
        text: 프롬프트 본문입니다. 슬롯이 없어도 됩니다.
        sections: 이번 실행의 근거입니다. 빈 본문은 슬롯을 비우고 뒤에도 붙이지 않습니다.
        filled_as: 슬롯을 채운 뒤 본문의 메시지 종류입니다. 입력이 호출마다 바뀌는 자리는
            `HumanMessage` 를 줍니다.
        trailing: 슬롯이 부르지 않은 섹션을 뒤에 붙일 때의 메시지 종류입니다.
    """
    first = SLOT.search(text)
    head, tail = (
        (text, "") if first is None else (text[: first.start()].rstrip(), text[first.start() :])
    )
    used: set[str] = set()

    def fill(match: re.Match[str]) -> str:
        used.add(match.group(1))
        return sections.get(match.group(1), "")

    filled = _BLANK_RUN.sub("\n\n", SLOT.sub(fill, tail)).strip()
    messages: list[BaseMessage] = [filled_as(filled)] if filled else []
    messages.extend(trailing(body) for name, body in sections.items() if name not in used and body)
    return stable(SystemMessage(head)), per_run(*messages)


def insert_before_slots(text: str, insert: str) -> str:
    """본문의 첫 슬롯 앞에 글을 끼웁니다. 슬롯이 없으면 맨 뒤에 붙입니다."""
    first = SLOT.search(text)
    at = len(text) if first is None else first.start()
    return f"{text[:at].rstrip()}\n\n{insert.strip()}\n\n{text[at:]}".rstrip() + "\n"


def slot_names(text: str) -> tuple[str, ...]:
    """본문이 부르는 슬롯 이름을 돌려줍니다."""
    return tuple(dict.fromkeys(SLOT.findall(text)))

"""프롬프트 본문의 슬롯에 실행마다 바뀌는 근거를 끼웁니다.

프롬프트가 `{{scope}}` 처럼 슬롯을 적으면 그 자리에 같은 이름의 섹션이 들어갑니다. 슬롯을 하나도
안 적으면 섹션 전부가 본문 뒤에 따로 붙어 예전과 같은 모양입니다 -- 슬롯을 모르는 옛 프롬프트
버전도 그대로 돌아야 합니다. 프롬프트가 안 부른 섹션도 버리지 않고 뒤에 붙입니다. 근거는
자리가 어긋나는 편이 잃는 것보다 쌉니다.

**캐시는 앞에서부터 일치하는 구간만 먹습니다.** 그래서 첫 슬롯 앞까지가 배포 사이에만 바뀌는
자리(`Stable`)이고 첫 슬롯부터 끝까지가 실행마다 바뀌는 자리(`PerRun`)입니다. 슬롯을 지시문
중간에 두면 그 뒤의 지시가 매 턴 캐시를 놓칩니다. 슬롯은 맨 뒤에 몰아 둡니다.
"""

import re
from collections.abc import Callable, Mapping

from langchain_core.messages import BaseMessage, SystemMessage

from heymoa.infrastructure.llm.prompts import PerRun, Stable, per_run, stable

__all__ = ["SLOT", "Sections", "assemble", "insert_before_slots", "slot_names"]

SLOT = re.compile(r"\{\{\s*([a-z][a-z0-9_]*)\s*\}\}")
"""프롬프트 본문에서 섹션이 들어갈 자리입니다."""

_BLANK_RUN = re.compile(r"\n{3,}")

type Sections = Mapping[str, str]
"""섹션 이름 → 본문. 순서는 슬롯이 안 부른 것을 뒤에 붙일 때의 순서입니다."""


def assemble(
    text: str,
    sections: Sections,
    *,
    filled_as: Callable[[str], BaseMessage] = SystemMessage,
    trailing: Callable[[str], BaseMessage] = SystemMessage,
) -> tuple[Stable, PerRun]:
    """본문과 섹션을 캐시 축에 맞춰 두 자리로 나눕니다.

    Args:
        text: 프롬프트 본문. 슬롯이 있을 수도 없을 수도 있습니다.
        sections: 이번 실행의 근거. 빈 본문은 슬롯을 비우고 뒤에도 안 붙습니다.
        filled_as: 슬롯을 채운 뒤 본문의 메시지 종류. 자동 캐시는 마지막 사람 메시지 앞까지를
            다시 쓰므로, 입력이 호출마다 바뀌는 자리는 `HumanMessage` 를 줍니다.
        trailing: 슬롯이 안 부른 섹션을 뒤에 붙일 때의 메시지 종류. 분석은 전사를 사람
            메시지로 넘겨 왔으므로 그쪽이 `HumanMessage` 를 줍니다.
    """
    first = SLOT.search(text)
    # 슬롯이 없으면 본문을 한 글자도 안 건드립니다. 운영 프롬프트와 캐시 접두사가 그대로입니다.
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
    """본문의 첫 슬롯 앞에 글을 끼웁니다. 슬롯이 없으면 맨 뒤에 붙입니다.

    끼운 글은 첫 슬롯 앞이라 캐시가 먹는 자리(`Stable`)에 섭니다. 안내 절처럼 배포 사이에만 바뀌는
    글을 넣는 자리이고, 실행마다 바뀌는 글을 넣으면 그 뒤가 매 턴 캐시를 놓칩니다.
    """
    first = SLOT.search(text)
    at = len(text) if first is None else first.start()
    return f"{text[:at].rstrip()}\n\n{insert.strip()}\n\n{text[at:]}".rstrip() + "\n"


def slot_names(text: str) -> tuple[str, ...]:
    """본문이 부르는 슬롯 이름입니다. 기동 검증이 정책의 섹션 이름과 대조합니다."""
    return tuple(dict.fromkeys(SLOT.findall(text)))

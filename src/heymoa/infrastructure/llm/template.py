"""프롬프트 본문의 슬롯에 실행마다 바뀌는 근거를 끼웁니다.

프롬프트가 `{{scope}}` 처럼 슬롯을 적으면 그 자리에 같은 이름의 섹션이 들어갑니다. 슬롯을 하나도
안 적으면 섹션 전부가 본문 뒤에 따로 붙어 예전과 같은 모양입니다 -- Langfuse 의 운영 프롬프트가
슬롯을 모르는 채로도 돌아야 합니다. 프롬프트가 안 부른 섹션도 버리지 않고 뒤에 붙입니다. 근거는
자리가 어긋나는 편이 잃는 것보다 쌉니다.

**캐시는 앞에서부터 일치하는 구간만 먹습니다.** 그래서 첫 슬롯 앞까지가 배포 사이에만 바뀌는
자리(`Stable`)이고 첫 슬롯부터 끝까지가 실행마다 바뀌는 자리(`PerRun`)입니다. 슬롯을 지시문
중간에 두면 그 뒤의 지시가 매 턴 캐시를 놓칩니다. 슬롯은 맨 뒤에 몰아 둡니다.
"""

import re
from collections.abc import Callable, Mapping

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from heymoa.infrastructure.llm.prompts import PerRun, Stable, per_run, stable

__all__ = ["SLOT", "Sections", "assemble", "assemble_input_first", "slot_names"]

SLOT = re.compile(r"\{\{\s*([a-z][a-z0-9_]*)\s*\}\}")
"""Langfuse 텍스트 프롬프트의 변수 표기와 같습니다. 그쪽 화면에서도 변수로 보입니다."""

_BLANK_RUN = re.compile(r"\n{3,}")

type Sections = Mapping[str, str]
"""섹션 이름 → 본문. 순서는 슬롯이 안 부른 것을 뒤에 붙일 때의 순서입니다."""


def assemble(
    text: str,
    sections: Sections,
    *,
    trailing: Callable[[str], BaseMessage] = SystemMessage,
) -> tuple[Stable, PerRun]:
    """본문과 섹션을 캐시 축에 맞춰 두 자리로 나눕니다.

    Args:
        text: 프롬프트 본문. 슬롯이 있을 수도 없을 수도 있습니다.
        sections: 이번 실행의 근거. 빈 본문은 슬롯을 비우고 뒤에도 안 붙습니다.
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
    messages: list[BaseMessage] = [SystemMessage(filled)] if filled else []
    messages.extend(trailing(body) for name, body in sections.items() if name not in used and body)
    return stable(SystemMessage(head)), per_run(*messages)


def assemble_input_first(
    text: str,
    sections: Sections,
    *,
    leading: Callable[[str], BaseMessage] = HumanMessage,
) -> tuple[Stable, PerRun]:
    """근거를 앞에, 지시를 뒤에 둡니다. 실행 하나에서 지시가 다른 호출 여럿이 같은 근거를 나눌 때 씁니다.

    그런 호출끼리는 근거가 캐시 앞부분이 되고 지시만 갈립니다. 슬롯이 부른 섹션은 지시 안에 남고,
    안 부른 섹션만 `leading` 메시지로 앞에 섭니다. 둘 다 실행 하나 동안 고정이라 전부 `PerRun` 입니다.
    """
    used = set(slot_names(text))
    instructions = (
        text
        if not used
        else _BLANK_RUN.sub("\n\n", SLOT.sub(lambda m: sections.get(m.group(1), ""), text)).strip()
    )
    ahead = [leading(body) for name, body in sections.items() if name not in used and body]
    return stable(), per_run(*ahead, SystemMessage(instructions))


def slot_names(text: str) -> tuple[str, ...]:
    """본문이 부르는 슬롯 이름입니다. 기동 검증이 정책의 섹션 이름과 대조합니다."""
    return tuple(dict.fromkeys(SLOT.findall(text)))

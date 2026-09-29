"""코드의 프롬프트(`prompts.yml`)와 Langfuse production이 갈렸는지 주기로 대조합니다.

갈려도 서비스는 그대로 돕니다. 여기서 하는 일은 경고 한 줄을 남기는 것뿐입니다 —
`prompts.py`가 조회 실패를 fallback으로 넘기는 것과 같은 이유로, Langfuse 사정이
기동이나 요청 실패로 번지면 안 됩니다.
"""

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass

from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.llm.prompts import PromptSource

__all__ = ["DriftReport", "audit", "same_text", "watch"]

logger = logging.getLogger(__name__)


def same_text(code: str, production: str) -> bool:
    """끝 공백은 무시합니다. Langfuse UI가 저장할 때 끝 개행을 떨어뜨려서, 안 그러면
    yml의 블록 스칼라와 영원히 달라 보입니다."""
    return code.strip() == production.strip()


@dataclass(frozen=True, slots=True)
class DriftReport:
    drifted: tuple[str, ...]
    """production을 읽었는데 본문이 코드와 다른 이름입니다."""

    unverified: tuple[str, ...]
    """production을 못 읽어 대조를 못 한 이름입니다. **갈림으로 세지 않습니다** —
    Langfuse 장애를 드리프트로 보고하면 경고를 아무도 안 믿게 됩니다."""


async def audit(source: PromptSource, fallbacks: Mapping[str, str]) -> DriftReport:
    """이름마다 production을 코드 본문과 대조하고, 어긋난 것을 경고로 남깁니다.

    한 이름의 조회가 실패해도 나머지를 계속 봅니다.
    """
    drifted: list[str] = []
    unverified: list[str] = []
    for name, code_text in sorted(fallbacks.items()):
        try:
            resolved = await source.resolve(name)
        except Exception:
            logger.debug("프롬프트 조회에 실패했습니다: %s", name, exc_info=True)
            unverified.append(name)
            continue
        if resolved.langfuse_prompt is None:
            unverified.append(name)
        elif not same_text(code_text, resolved.text):
            drifted.append(name)
    report = DriftReport(tuple(drifted), tuple(unverified))
    _warn(report)
    return report


def _warn(report: DriftReport) -> None:
    if report.drifted:
        logger.warning(
            "Langfuse production이 코드와 갈렸습니다: %s. `register_prompts`를 돌려야 합니다",
            ", ".join(report.drifted),
        )
    if report.unverified:
        logger.warning(
            "Langfuse production을 못 읽어 대조를 건너뜁니다: %s",
            ", ".join(report.unverified),
        )


async def watch(source: PromptSource, fallbacks: Mapping[str, str], interval: float) -> None:
    """한 주기 잔 뒤 대조하기를 되풀이합니다. 취소될 때까지 돕니다.

    **첫 점검을 한 주기 미룹니다.** 배포는 헬스체크를 통과한 뒤에 프롬프트를 올려서,
    기동 직후에 대조하면 정상 배포마다 갈렸다고 웁니다.
    """
    while True:
        await asyncio.sleep(interval)
        try:
            await audit(source, fallbacks)
        except Exception as error:
            logger.warning(
                "프롬프트 대조에 실패했습니다: error_type=%s %s",
                type(error).__name__,
                failure_where(error),
            )

"""도구 카탈로그. provider 모듈이 무엇을 내놓는지 여기서 모아 묶음으로 폅니다.

바인딩과 실행이 같은 카탈로그를 봐야 합니다. 갈라지면 모델이 이름을 지어내
승인 게이트를 우회하는 길이 생깁니다.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import Any

import httpx
from langchain_core.tools import BaseTool

from heymoa.application.interfaces.transcript_search import TranscriptSearch
from heymoa.infrastructure.tools.spec import ToolSpec

__all__ = ["ToolCatalog", "ToolDeps"]

TRUNCATED = "\n\n(결과가 길어 앞부분만 실었습니다)"

EXTERNAL_TIMEOUT_SECONDS = 15.0


@dataclass(frozen=True, slots=True)
class ToolDeps:
    """도구가 물어야 하는 것 중 앱 수명 동안 사는 것입니다.

    턴마다 바뀌는 것(조회 창구·크리덴셜)은 runtime context로 갑니다.
    """

    search: TranscriptSearch
    external_transport: Any = None
    """외부 provider 호출을 갈아끼우는 자리입니다. 테스트가 씁니다."""

    def external_client(self) -> httpx.AsyncClient:
        """provider마다 인증이 달라서 클라이언트를 공유하지 않습니다."""
        return httpx.AsyncClient(timeout=EXTERNAL_TIMEOUT_SECONDS, transport=self.external_transport)


class ToolCatalog:
    def __init__(self, specs: Iterable[ToolSpec]) -> None:
        self._specs = tuple(specs)
        self._by_model_name = {spec.model_name: spec for spec in self._specs}

    @property
    def bundle_names(self) -> frozenset[str]:
        return frozenset(spec.bundle for spec in self._specs)

    def write_model_names(self) -> frozenset[str]:
        """승인 게이트가 실행 직전에 대조하는 집합입니다."""
        return frozenset(spec.model_name for spec in self._specs if spec.kind == "write")

    def contract_name(self, model_name: str) -> str:
        """모르는 이름(모델이 지어낸 것)은 그대로 돌려줍니다."""
        spec = self._by_model_name.get(model_name)
        return spec.name if spec else model_name

    def has_write(self, bundles: Collection[str]) -> bool:
        """직결 도구 검증용입니다. 승인 게이트 밖에 쓰기가 섞이면 기동을 막아야 합니다."""
        return any(spec.kind == "write" for spec in self._for_bundles(bundles))

    def unknown_bundles(self, bundles: Collection[str]) -> frozenset[str]:
        return frozenset(bundles) - self.bundle_names

    def build(
        self,
        bundles: Collection[str],
        deps: ToolDeps,
        *,
        integrations: Collection[str] = (),
    ) -> list[BaseTool]:
        """묶음을 실제 도구로 폅니다. 연동 안 된 도구는 모델에게 아예 안 보입니다."""
        return [
            spec.build(deps)
            for spec in self._for_bundles(bundles)
            if spec.credential is None or spec.credential in integrations
        ]

    def clamp(self, model_name: str, text: str) -> str:
        """결과를 그 도구의 상한까지 줄입니다. 행 단위로 자릅니다.

        글자 수로 자르면 id가 담긴 행이 반토막 나서 모델이 다음 호출에 쓸 값을
        잃습니다. 모르는 이름은 실행된 적이 없으니 안 자릅니다.
        """
        spec = self._by_model_name.get(model_name)
        if spec is None or len(text) <= spec.max_chars:
            return text
        kept: list[str] = []
        used = 0
        for line in text.splitlines():
            if used + len(line) + 1 <= spec.max_chars:
                kept.append(line)
                used += len(line) + 1
                continue
            # 첫 행부터 상한을 넘으면 그 행만 글자로 자릅니다. 안 그러면 결과가
            # 통째로 사라져 도구를 부른 의미가 없어집니다.
            if not kept:
                kept.append(line[: spec.max_chars])
            break
        return "\n".join(kept) + TRUNCATED

    def _for_bundles(self, bundles: Collection[str]) -> Iterable[ToolSpec]:
        wanted = frozenset(bundles)
        return (spec for spec in self._specs if spec.bundle in wanted)

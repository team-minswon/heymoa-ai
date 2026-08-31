"""최상단 manifest 가 자리별 정책과 운영 값을 한 덩어리로 합성하는가.

정책 파일 각각의 규칙(순환 거절·역할 겹침 거절)은 그쪽 테스트가 봅니다.
"""

from pathlib import Path

import pytest

from heymoa.application.policies.nodes import Capability, Effort
from heymoa.infrastructure.policies import loading
from heymoa.infrastructure.policies.loading import load_policies

_PACKAGED = Path(loading.__file__).parent


def test_패키지에_담긴_manifest_가_자리별_정책까지_읽힌다() -> None:
    policies = load_policies()

    assert policies.chat.providers and policies.analysis.sections and policies.prompt_fallbacks


def test_manifest_경로를_주면_그_파일을_읽는다(tmp_path: Path) -> None:
    """배포 환경별로 갈릴 값이 생겼을 때 다른 파일을 가리키는 자리입니다."""
    for name in ("profiles.yml", "sections.yml", "live.yml", "prompts.yml"):
        (tmp_path / name).write_text((_PACKAGED / name).read_text("utf-8"), encoding="utf-8")
    manifest = tmp_path / "other.yml"
    manifest.write_text(
        _MANIFEST.replace("request_timeout_seconds: 120", "request_timeout_seconds: 7"),
        encoding="utf-8",
    )

    assert load_policies(manifest).gateway.request_timeout_seconds == 7


def test_자리별_정책_파일은_manifest_옆에서_찾는다(tmp_path: Path) -> None:
    manifest = tmp_path / "heymoa.yml"
    manifest.write_text(_MANIFEST, encoding="utf-8")

    with pytest.raises(FileNotFoundError):
        load_policies(manifest)


def test_추론을_끈_자리도_추론_기능을_요구한다() -> None:
    """`none` 도 인자를 싣습니다. 요구를 비우면 기동은 통과하고 첫 호출이 거절됩니다."""
    spec = load_policies().live.context

    assert spec.effort is Effort.NONE and Capability.REASONING in spec.required_capabilities()


def test_실시간_분류는_구조화_출력을_요구한다() -> None:
    assert Capability.STRUCTURED_OUTPUTS in load_policies().live.context.required_capabilities()


def test_임베딩은_아무_기능도_요구하지_않는다() -> None:
    """게이트웨이 모델 목록에 임베딩이 없어서 대조할 능력이 없습니다."""
    assert load_policies().gateway.embedding.required_capabilities() == frozenset()


_MANIFEST = """
gateway:
  request_timeout_seconds: 120
  allowed_providers: [openai]
  embedding:
    model: openai/text-embedding-3-small
    timeout_seconds: 20
    max_chunk_size: 500
database:
  pool_size: 5
  max_overflow: 10
live:
  max_concurrency: 4
  token_threshold: 150
  time_threshold_seconds: 15.0
  poll_interval_seconds: 1.0
indexing:
  max_chunk_size: 500
prompt_fetch:
  timeout_seconds: 2
  max_retries: 1
policies:
  chat: profiles.yml
  analysis: sections.yml
  live: live.yml
  prompts: prompts.yml
"""


def test_분석_섹션은_구조화_출력을_요구한다() -> None:
    section = load_policies().analysis.sections[0]

    assert Capability.STRUCTURED_OUTPUTS in section.required_capabilities()


def test_provider_는_도구_호출을_요구한다() -> None:
    provider = next(iter(load_policies().chat.providers.values()))

    assert Capability.TOOLS in provider.required_capabilities()


def test_오케스트레이터는_도구_호출을_요구한다() -> None:
    profile = next(iter(load_policies().chat.profiles.values()))

    assert Capability.TOOLS in profile.orchestrator.required_capabilities()


def test_임베딩은_기동_대조_대상에_안_들어간다() -> None:
    """게이트웨이 모델 목록에 임베딩이 없어서, 넣으면 기동이 언제나 "없는 모델"로 막힙니다."""
    policies = load_policies()

    assert policies.gateway.embedding.model not in {spec.model for spec in policies.call_sites()}


def test_패키지_manifest_의_허용_provider_가_채워져_있다() -> None:
    """**비어 있으면 기동이 통째로 막힙니다.** 이 모델을 실제로 라우팅해 주는 곳입니다."""
    assert load_policies().gateway.allowed_providers == ("openai", "azure")

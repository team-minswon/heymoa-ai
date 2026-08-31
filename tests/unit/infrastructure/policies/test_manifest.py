"""최상단 manifest 가 자리별 정책과 운영 값을 한 덩어리로 합성하는가.

정책 파일 각각의 규칙(순환 거절·역할 겹침 거절)은 그쪽 테스트가 봅니다.
"""

from pathlib import Path

import pytest
from pydantic import ValidationError

from heymoa.application.policies.nodes import Capability, Effort
from heymoa.application.policies.runtime import StreamingPolicy
from heymoa.infrastructure.policies import loading
from heymoa.infrastructure.policies.loading import load_policies
from tests.paths import ROOT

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


_MANIFEST = (_PACKAGED / "heymoa.yml").read_text("utf-8")
"""**패키지에 담긴 것을 그대로 읽습니다.** 사본을 두면 절이 늘 때마다 여기가 낡습니다."""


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


def test_실시간_cycle_예산이_정책에서_온다() -> None:
    """데드라인이 cycle 전체를 자릅니다. 운영이 코드 없이 바꿔야 하는 값입니다."""
    lane = load_policies().lane

    assert (lane.cycle_deadline_seconds, lane.reconciliation_seconds) == (8.0, 1.0)


def test_실시간_재시도_한도가_정책에서_온다() -> None:
    assert load_policies().lane.max_republish_failures == 3


def test_표준_단위_기록_상한이_정책에서_온다() -> None:
    assert load_policies().lane.unit_record_seconds == 1.0


def test_색인_상한이_정책에서_온다() -> None:
    assert load_policies().indexing.timeout_seconds == 60.0


def test_되살리기가_볼_배치_수가_정책에서_온다() -> None:
    """상한이 없으면 축이 아니라 전역 재정렬이 됩니다. 운영이 코드 없이 재는 값입니다."""
    assert load_policies().indexing.revival_batches == 5


def test_프롬프트_대조_주기가_정책에서_온다() -> None:
    assert load_policies().prompt_fetch.audit_interval_seconds == 600


def test_실시간_lane_이_가져갈_풀_몫이_정책에서_온다() -> None:
    """설정이 풀보다 크면 상한이 아무것도 안 막습니다. 자를 기준이 여기 있습니다."""
    assert load_policies().database.live_pool_share == 3


def test_후보_피드_페이지와_배치가_정책에서_온다() -> None:
    feed = load_policies().candidate_feed

    assert (feed.page_limit, feed.max_pages, feed.embedding_batch) == (100, 5, 64)


def test_외부_도구_호출_상한이_정책에서_온다() -> None:
    assert load_policies().tools.http_timeout_seconds == 15.0


def test_keepalive_간격이_정책에서_온다() -> None:
    assert load_policies().streaming.keepalive_interval_seconds == 15.0


def test_계약_상한을_넘는_keepalive_는_거절한다() -> None:
    """**server 의 유휴 read timeout 이 60초입니다.** 계약이 15초 이하로 못박은 값이라,
    넘겨 두면 대기 중 스트림이 끊깁니다."""
    with pytest.raises(ValidationError):
        StreamingPolicy(keepalive_interval_seconds=15.1)


def test_짝_검사용_manifest_가_같은_모양을_지킨다(tmp_path: Path) -> None:
    """**사본이라 절이 늘면 낡습니다.** 낡은 것은 짝을 돌릴 때에야 기동 실패로 드러나서,
    여기서 먼저 붉어야 합니다."""
    for name in ("profiles.yml", "sections.yml", "live.yml", "prompts.yml"):
        (tmp_path / name).write_text((_PACKAGED / name).read_text("utf-8"), encoding="utf-8")
    manifest = tmp_path / "pair.yml"
    manifest.write_text((ROOT / "infra" / "policies" / "pair.yml").read_text("utf-8"), "utf-8")

    assert load_policies(manifest).lane.max_concurrency > 0

"""최상단 manifest 가 자리별 정책과 운영 값을 한 덩어리로 합성하는가.

정책 파일 각각의 규칙(순환 거절·역할 겹침 거절)은 그쪽 테스트가 봅니다.
"""

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from heymoa.application.policies.nodes import Capability
from heymoa.infrastructure.policies import loading
from heymoa.infrastructure.policies.loading import load_policies
from tests.paths import ROOT

_PACKAGED = Path(loading.__file__).parent


def test_패키지에_담긴_manifest_가_자리별_정책까지_읽힌다() -> None:
    policies = load_policies()

    assert policies.chat.providers and policies.prompt_fallbacks


def test_manifest_경로를_주면_그_파일을_읽는다(tmp_path: Path) -> None:
    """배포 환경별로 갈릴 값이 생겼을 때 다른 파일을 가리키는 자리입니다."""
    for name in (
        "profiles.yml",
        "live.yml",
        "meeting-analysis.yml",
        "project-analysis.yml",
        "knowledge-graph.yml",
        "relations.yml",
        "prompts.yml",
    ):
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


def test_실시간_분류는_추론_기능을_요구한다() -> None:
    """강도 인자를 싣습니다. 요구를 비우면 기동은 통과하고 첫 호출이 거절됩니다."""
    assert Capability.REASONING in load_policies().live.context.required_capabilities()


def test_실시간_분류는_구조화_출력을_요구한다() -> None:
    assert Capability.STRUCTURED_OUTPUTS in load_policies().live.context.required_capabilities()


def test_임베딩은_아무_기능도_요구하지_않는다() -> None:
    """게이트웨이 모델 목록에 임베딩이 없어서 대조할 능력이 없습니다."""
    assert load_policies().gateway.embedding.required_capabilities() == frozenset()


_MANIFEST = (_PACKAGED / "heymoa.yml").read_text("utf-8")
"""**패키지에 담긴 것을 그대로 읽습니다.** 사본을 두면 절이 늘 때마다 여기가 낡습니다."""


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


def test_실시간_호출_마감과_배달_상한이_정책에서_온다() -> None:
    """마감은 호출에만 걸립니다. 지연 목표 15 초는 지표라 여기 없습니다."""
    lane = load_policies().lane

    assert (
        lane.model_timeout_seconds,
        lane.judge_timeout_seconds,
        lane.delivery_limit,
        lane.reprocess_backoff_seconds,
        lane.reprocess_backoff_max_seconds,
        lane.embedding_batch,
        lane.embedding_timeout_seconds,
    ) == (60.0, 10.0, 3, 30.0, 1800.0, 64, 10.0)


def test_열린_시도의_회수_나이는_한_cycle_의_호출_마감을_다_덮는다() -> None:
    """cycle 보다 먼저 오래됐다고 보면 살아 있는 태스크의 시도를 남이 회수합니다."""
    lane = load_policies().lane

    assert lane.attempt_stale_seconds > lane.model_timeout_seconds + lane.judge_timeout_seconds


def test_판정은_켜져_있다() -> None:
    """판정은 회의 본문 전송을 정한 뒤라 켭니다."""
    assert load_policies().lane.judge_enabled is True


def test_표준_단위_기록_상한이_정책에서_온다() -> None:
    assert load_policies().lane.unit_record_seconds == 1.0


def test_색인_상한이_정책에서_온다() -> None:
    assert load_policies().indexing.timeout_seconds == 60.0


def test_되살리기가_볼_배치_수가_정책에서_온다() -> None:
    """상한이 없으면 축이 아니라 전역 재정렬이 됩니다. 운영이 코드 없이 재는 값입니다."""
    assert load_policies().indexing.revival_batches == 5


def test_프롬프트_대조_주기가_정책에서_온다() -> None:
    assert load_policies().prompt_fetch.audit_interval_seconds == 600


def test_일반_풀_크기가_정책에서_온다() -> None:
    database = load_policies().database
    assert (database.pool_size, database.max_overflow) == (4, 12)


def test_실시간_동시_실행_상한이_정책에서_온다() -> None:
    assert load_policies().lane.max_concurrency == 32


def test_외부_도구_호출_상한이_정책에서_온다() -> None:
    assert load_policies().tools.http_timeout_seconds == 15.0


def test_지식_그래프_예산이_정책에서_온다() -> None:
    """어느 상한에 잘렸는지가 종료 사유로 남으므로, 상한은 운영이 코드 없이 옮기는 값입니다."""
    budget = load_policies().knowledge_graph

    assert (budget.max_depth, budget.max_reads, budget.page_limit) == (3, 12, 50)


def test_짝_검사용_manifest_가_같은_모양을_지킨다(tmp_path: Path) -> None:
    """**사본이라 절이 늘면 낡습니다.** 낡은 것은 짝을 돌릴 때에야 기동 실패로 드러나서,
    여기서 먼저 붉어야 합니다."""
    for name in (
        "profiles.yml",
        "live.yml",
        "meeting-analysis.yml",
        "project-analysis.yml",
        "knowledge-graph.yml",
        "relations.yml",
        "prompts.yml",
    ):
        (tmp_path / name).write_text((_PACKAGED / name).read_text("utf-8"), encoding="utf-8")
    manifest = tmp_path / "pair.yml"
    manifest.write_text((ROOT / "infra" / "policies" / "pair.yml").read_text("utf-8"), "utf-8")

    assert load_policies(manifest).lane.max_concurrency > 0


def _beside(tmp_path: Path) -> None:
    """자리별 정책 파일을 manifest 옆에 깔아 둡니다."""
    for name in (
        "profiles.yml",
        "live.yml",
        "meeting-analysis.yml",
        "project-analysis.yml",
        "knowledge-graph.yml",
        "relations.yml",
        "prompts.yml",
    ):
        (tmp_path / name).write_text((_PACKAGED / name).read_text("utf-8"), encoding="utf-8")


def test_없는_manifest_경로는_기동을_막는다(tmp_path: Path) -> None:
    """**패키지에 담긴 것으로 조용히 돌면 안 됩니다.** 오타 하나로 배포가 시험용
    정책이 아니라 이미지 기본값으로 도는데, 로그에는 아무것도 안 남습니다."""
    with pytest.raises(FileNotFoundError):
        load_policies(tmp_path / "없는파일.yml")


def test_디렉터리를_가리키면_기동을_막는다(tmp_path: Path) -> None:
    """마운트 경로를 파일이 아니라 폴더로 넘기는 실수가 흔합니다."""
    with pytest.raises(IsADirectoryError):
        load_policies(tmp_path)


@pytest.mark.parametrize("section", ["indexing", "tools"])
def test_manifest_에_절이_빠지면_기동을_막는다(tmp_path: Path, section: str) -> None:
    """**빠진 값이 기본값으로 도는 것이 가장 나쁩니다.** 운영이 바꾼 줄 아는 값으로
    안 도는데 아무 데도 안 남습니다."""
    _beside(tmp_path)
    manifest = tmp_path / "heymoa.yml"
    manifest.write_text(_without(_MANIFEST, section), encoding="utf-8")

    with pytest.raises(ValidationError):
        load_policies(manifest)


def _without(manifest: str, section: str) -> str:
    """최상위 절 하나를 통째로 지웁니다. 다음 최상위 키가 나올 때까지가 그 절입니다."""
    kept: list[str] = []
    dropping = False
    for line in manifest.splitlines(keepends=True):
        if line.startswith(f"{section}:"):
            dropping = True
        elif dropping and line[:1].isalpha():
            dropping = False
        if not dropping:
            kept.append(line)
    return "".join(kept)


def test_manifest_에_값_하나가_빠져도_기동을_막는다(tmp_path: Path) -> None:
    """절은 있는데 줄 하나가 없는 쪽이 더 흔합니다. 절을 늘린 배포가 옛 파일을 씁니다."""
    _beside(tmp_path)
    manifest = tmp_path / "heymoa.yml"
    manifest.write_text(
        "".join(
            line for line in _MANIFEST.splitlines(keepends=True) if "revival_batches" not in line
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValidationError):
        load_policies(manifest)


def test_manifest_에_자리별_정책_파일_줄이_빠지면_기동을_막는다(tmp_path: Path) -> None:
    """**자리별 파일 이름이 빠지면 그 예산만 통째로 사라집니다.** 절을 늘린 배포가 옛
    manifest 를 쓰는 경우이고, 기본값으로 조용히 돌면 아무 데도 안 남습니다."""
    _beside(tmp_path)
    manifest = tmp_path / "heymoa.yml"
    manifest.write_text(
        "".join(
            line for line in _MANIFEST.splitlines(keepends=True) if "knowledge_graph:" not in line
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValidationError):
        load_policies(manifest)


PAIR_ONLY = {("live", "max_concurrency"), ("live", "judge_enabled")}
"""짝 검사가 일부러 다르게 두는 값입니다. 나머지가 갈리면 짝이 다른 설정으로 도는 것입니다.

판정자는 가짜 모델에 decisions 엔드포인트가 없어 짝에서 끕니다.
"""


def test_짝_검사용_manifest_는_일부러_다른_값_말고는_배포와_같다() -> None:
    """**절이 있고 파싱되는 것만으로는 모자랍니다.** 값이 갈리면 짝 검사가 배포와
    다른 설정을 통과시키고, 그 차이는 아무 데도 안 남습니다."""
    packaged = yaml.safe_load((_PACKAGED / "heymoa.yml").read_text("utf-8"))
    pair = yaml.safe_load((ROOT / "infra" / "policies" / "pair.yml").read_text("utf-8"))
    for section, key in PAIR_ONLY:
        pair[section][key] = packaged[section][key]

    assert pair == packaged


def test_선별_값이_live_yml_에서_온다() -> None:
    """리트리버 가중치·RRF 상수·후보 수는 재생으로 재서 바꾸는 값이라 코드가 아니라 정책에 있습니다."""
    retrieval = load_policies().live.retrieval

    assert (retrieval.rrf_k, retrieval.max_shortlist_items, retrieval.semantic_weight) == (
        60,
        12,
        1.0,
    )


def test_채팅_동시_턴_상한이_정책에서_온다() -> None:
    assert load_policies().chat_admission.max_running_turns == 12


def test_채팅_입장_대기와_재시도_안내가_정책에서_온다() -> None:
    """모델 기본값(대기 0)과 yml(0.3)이 다르다. yml 이 빠지면 기다리지 않고 바로 거절한다."""
    admission = load_policies().chat_admission

    assert (admission.wait_seconds, admission.retry_after_seconds) == (0.3, 10)


def test_일반_풀은_정책_값_그대로_읽힌다() -> None:
    database = load_policies().database

    assert (database.pool_size, database.max_overflow) == (4, 12)

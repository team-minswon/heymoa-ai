"""실험 실행 전 거절 조건을 한 판정 행렬로 검증합니다.

250줄을 넘지만 모든 조건이 같은 작업공간·정의·문제 목록을 대조하므로 한 파일에서 누락을 확인합니다.
"""

import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as parquet
import pytest
import yaml
from scripts.migration.catalog import with_body_shas, write_card, write_index
from scripts.migration.store import write_sessions

from benchmarks.cassette.store import Mode
from benchmarks.datasets.card import Format, load_card
from benchmarks.datasets.loading import load_sessions
from benchmarks.experiment import preflight
from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.preflight import (
    NotReadyError,
    PaidRun,
    Workspace,
    problems_of,
    require_ready,
)
from benchmarks.grading.models.rubric import judge_resources
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.policies.loading import Policies, load_policies
from tests.paths import DATASETS, ROOT

EXAMPLE = ROOT / "benchmarks" / "experiment" / "examples" / "live-prompt.yaml"
_MINIMUM = 1
"""표본 하한을 보지 않는 검사에서 하한에 걸리지 않게 둔 값입니다."""


def _experiment(**overrides: object) -> Experiment:
    """기본을 탐색으로 둡니다. 비교는 조건 덮어쓰기가 아직 안 붙어 따로 막힙니다."""
    overrides.setdefault("kind", "probe")
    return Experiment.model_validate(
        dict(yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))) | overrides
    )


def _git(*args: str, cwd: Path | None = None) -> None:
    subprocess.run(  # noqa: S603, S607
        ["git", *args],
        check=True,
        cwd=cwd,
        env={
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t",
            "PATH": "/usr/bin:/bin",
        },
    )


def _clean_repo(tmp_path: Path) -> Path:
    """커밋이 하나 있는 깨끗한 트리입니다. 트리 검사만 떼어 보려고 만듭니다."""
    _git("init", "-q", str(tmp_path))
    _git("commit", "-q", "--allow-empty", "-m", "x", cwd=tmp_path)
    return tmp_path


def _workspace(tmp_path: Path, *, cassettes: Path | None = None) -> Workspace:
    return Workspace(
        repo=_clean_repo(tmp_path / "repo"),
        datasets=DATASETS,
        cassettes=cassettes or (tmp_path / "cassettes"),
        results=tmp_path / "results",
        definitions=EXAMPLE.parent,
    )


def _with_cassette(tmp_path: Path) -> Path:
    folder = tmp_path / "cassettes"
    folder.mkdir(parents=True)
    (folder / "k.json").write_text("{}", encoding="utf-8")
    return folder


def test_카세트가_있으면_걸리는_것이_없다(tmp_path: Path) -> None:
    experiment = _experiment()
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    assert problems_of(experiment, workspace, minimum_samples=_MINIMUM) == ()


def test_판정_기준의_표본_수가_설정의_하한보다_낮으면_막는다(tmp_path: Path) -> None:
    experiment = _experiment()
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    assert experiment.criteria is not None
    with pytest.raises(NotReadyError, match="표본 하한"):
        require_ready(experiment, workspace, minimum_samples=experiment.criteria.n_min + 1)


def test_재생인데_카세트가_없으면_막는다(tmp_path: Path) -> None:
    with pytest.raises(NotReadyError, match="카세트"):
        require_ready(_experiment(), _workspace(tmp_path), minimum_samples=_MINIMUM)


def test_없는_데이터셋은_막는다(tmp_path: Path) -> None:
    experiment = _experiment(dataset="없는-데이터셋")
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    with pytest.raises(NotReadyError, match="데이터셋 카드"):
        require_ready(experiment, workspace, minimum_samples=_MINIMUM)


def test_미커밋_변경이_있으면_막는다(tmp_path: Path) -> None:
    experiment = _experiment()
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    (workspace.repo / "새파일").write_text("x", encoding="utf-8")
    with pytest.raises(NotReadyError, match="미커밋"):
        require_ready(experiment, workspace, minimum_samples=_MINIMUM)


def _chat_with_index() -> Experiment:
    return _experiment(
        needs_index=True,
        workflow="chat",
        dataset="synthetic-chat-scope-cases-26",
        conditions=[{"name": "baseline"}],
    )


def test_색인_DB_가_있으면_검색이_걸린_채팅_실험이_뜬다(tmp_path: Path) -> None:
    workspace = replace(
        _workspace(tmp_path, cassettes=_with_cassette(tmp_path)), index_database="postgresql://x"
    )
    assert problems_of(_chat_with_index(), workspace, minimum_samples=_MINIMUM) == ()


def test_색인_DB_가_없으면_검색이_걸린_실험을_막는다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    with pytest.raises(NotReadyError, match="BENCHMARK_INDEX_DATABASE_URL"):
        require_ready(_chat_with_index(), workspace, minimum_samples=_MINIMUM)


def test_채팅이_아닌_실험은_검색이_걸리면_막는다(tmp_path: Path) -> None:
    workspace = replace(
        _workspace(tmp_path, cassettes=_with_cassette(tmp_path)), index_database="postgresql://x"
    )
    with pytest.raises(NotReadyError, match="채팅"):
        require_ready(_experiment(needs_index=True), workspace, minimum_samples=_MINIMUM)


def _comparison_with(overrides: dict[str, object]) -> Experiment:
    return _experiment(
        kind="comparison",
        conditions=[{"name": "baseline"}, {"name": "candidate", "overrides": overrides}],
    )


def test_유효한_덮어쓰기가_있는_비교는_돈다(tmp_path: Path) -> None:
    experiment = _experiment(kind="comparison")
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    assert problems_of(experiment, workspace, minimum_samples=_MINIMUM) == ()


def test_정책에_없는_덮어쓰기_경로는_막는다(tmp_path: Path) -> None:
    experiment = _comparison_with({"live.context.effortt": "low"})
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    with pytest.raises(NotReadyError, match="effortt"):
        require_ready(experiment, workspace, minimum_samples=_MINIMUM)


def test_정책_검증을_못_넘는_덮어쓰기는_막는다(tmp_path: Path) -> None:
    experiment = _comparison_with({"live.context.effort": "huge"})
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    with pytest.raises(NotReadyError, match="검증"):
        require_ready(experiment, workspace, minimum_samples=_MINIMUM)


def test_탐색은_덮어쓰기가_있어도_돈다(tmp_path: Path) -> None:
    experiment = _experiment(kind="probe")
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    assert problems_of(experiment, workspace, minimum_samples=_MINIMUM) == ()


def _paid(
    tmp_path: Path, models: tuple[str, ...] = ("openai/gpt-5.6-luna", "openai/gpt-6-luna")
) -> PaidRun:
    pricing = tmp_path / "pricing.yaml"
    entries = "".join(
        f"  {model}:\n"
        "    input_per_million: '1'\n"
        "    cached_input_per_million: '0.1'\n"
        "    output_per_million: '2'\n"
        "    cache_write_per_million: '1'\n"
        for model in models
    )
    pricing.write_text(
        "as_of: '2026-09-12'\nsource_url: https://example.test/pricing\nmodels:\n" + entries,
        encoding="utf-8",
    )
    return PaidRun(pricing=pricing, ledger=tmp_path / "ledger.jsonl")


def test_승인_없이_녹음은_막는다(tmp_path: Path) -> None:
    experiment = _experiment(mode=Mode.RECORD, max_usd="1")
    with pytest.raises(NotReadyError, match="--paid"):
        require_ready(experiment, _workspace(tmp_path), minimum_samples=_MINIMUM)


def test_승인_없이_실황도_막는다(tmp_path: Path) -> None:
    experiment = _experiment(mode=Mode.LIVE, max_usd="1")
    with pytest.raises(NotReadyError, match="--paid"):
        require_ready(experiment, _workspace(tmp_path), minimum_samples=_MINIMUM)


def test_상한_없는_유료_실행은_막는다(tmp_path: Path) -> None:
    workspace = replace(_workspace(tmp_path), paid=_paid(tmp_path))
    with pytest.raises(NotReadyError, match="max_usd"):
        require_ready(_experiment(mode=Mode.RECORD), workspace, minimum_samples=_MINIMUM)


def test_단가_스냅숏이_없으면_막는다(tmp_path: Path) -> None:
    paid = PaidRun(pricing=tmp_path / "없는.yaml", ledger=tmp_path / "ledger.jsonl")
    workspace = replace(_workspace(tmp_path), paid=paid)
    with pytest.raises(NotReadyError, match="단가 스냅숏이 없습니다"):
        require_ready(
            _experiment(mode=Mode.RECORD, max_usd="1"), workspace, minimum_samples=_MINIMUM
        )


def test_단가표에_없는_모델은_막는다(tmp_path: Path) -> None:
    workspace = replace(_workspace(tmp_path), paid=_paid(tmp_path, models=("다른/모델",)))
    with pytest.raises(NotReadyError, match="단가표에 없는 모델"):
        require_ready(
            _experiment(mode=Mode.RECORD, max_usd="1"), workspace, minimum_samples=_MINIMUM
        )


def test_승인과_상한과_단가가_있으면_녹음이_뜬다(tmp_path: Path) -> None:
    workspace = replace(_workspace(tmp_path), paid=_paid(tmp_path))
    assert (
        problems_of(_experiment(mode=Mode.RECORD, max_usd="1"), workspace, minimum_samples=_MINIMUM)
        == ()
    )


def test_재생은_승인이_없어도_뜬다(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    assert problems_of(_experiment(), workspace, minimum_samples=_MINIMUM) == ()


def test_탐색_실험의_틀린_덮어쓰기도_막는다(tmp_path: Path) -> None:
    experiment = _experiment(
        conditions=[
            {"name": "baseline"},
            {"name": "candidate", "overrides": {"live.context.effortt": "low"}},
        ]
    )
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    with pytest.raises(NotReadyError, match="effortt"):
        require_ready(experiment, workspace, minimum_samples=_MINIMUM)


def test_조건마다_걸린_덮어쓰기를_전부_보고한다(tmp_path: Path) -> None:
    typo = {"live.context.effortt": "low"}
    experiment = _experiment(
        conditions=[{"name": "a", "overrides": typo}, {"name": "b", "overrides": typo}]
    )
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    assert len(problems_of(experiment, workspace, minimum_samples=_MINIMUM)) == 2


def test_주입한_정책에만_있는_프롬프트의_덮어쓰기는_막지_않는다(tmp_path: Path) -> None:
    deployed = load_policies()
    custom = replace(
        deployed, prompt_fallbacks={**deployed.prompt_fallbacks, "live/custom": "지시"}
    )
    experiment = _experiment(
        conditions=[
            {"name": "baseline"},
            {"name": "candidate", "overrides": {"prompt_fallbacks.live/custom": "다른 지시"}},
        ]
    )
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    assert problems_of(experiment, workspace, custom, minimum_samples=_MINIMUM) == ()


def test_전사가_없는_데이터셋은_막는다(tmp_path: Path) -> None:
    datasets = tmp_path / "datasets"
    (datasets / "cards").mkdir(parents=True)
    shutil.copy(DATASETS / "cards" / "synthetic-meetings-2.yaml", datasets / "cards")
    workspace = replace(_workspace(tmp_path, cassettes=_with_cassette(tmp_path)), datasets=datasets)
    assert any(
        "전사가 없습니다" in problem
        for problem in problems_of(_experiment(), workspace, minimum_samples=_MINIMUM)
    )


def test_색인이_없는_데이터셋은_막는다(tmp_path: Path) -> None:
    """케이스 본문 지문과 데이터셋 지문을 색인에서 읽습니다. 없으면 무엇을 쟀는지 기록에 못 남깁니다."""
    datasets = tmp_path / "datasets"
    (datasets / "cards").mkdir(parents=True)
    shutil.copy(DATASETS / "cards" / "synthetic-meetings-2.yaml", datasets / "cards")
    shutil.copytree(
        DATASETS / "samples" / "synthetic-meetings-2", datasets / "samples" / "synthetic-meetings-2"
    )
    workspace = replace(_workspace(tmp_path, cassettes=_with_cassette(tmp_path)), datasets=datasets)
    assert any(
        "색인이 없습니다" in problem
        for problem in problems_of(_experiment(), workspace, minimum_samples=_MINIMUM)
    )


def test_샘플_본문이_색인과_다르면_케이스를_적어_막는다(tmp_path: Path) -> None:
    """색인의 지문만 믿으면 본문이 바뀐 실행이 같은 표본을 쟀다고 기록됩니다."""
    datasets = tmp_path / "datasets"
    name = "synthetic-meetings-2"
    (datasets / "cards").mkdir(parents=True)
    shutil.copy(DATASETS / "cards" / f"{name}.yaml", datasets / "cards")
    shutil.copytree(DATASETS / "samples" / name, datasets / "samples" / name)
    shutil.copytree(DATASETS / "index" / name, datasets / "index" / name)
    with (datasets / "samples" / name / "syn-pricing-01.json").open("a", encoding="utf-8") as file:
        file.write("\n")
    workspace = replace(_workspace(tmp_path, cassettes=_with_cassette(tmp_path)), datasets=datasets)
    with pytest.raises(NotReadyError, match="content_sha.*syn-pricing-01"):
        require_ready(_experiment(), workspace, minimum_samples=_MINIMUM)


def _store_dataset(tmp_path: Path) -> Path:
    """샘플 세션을 store 본문으로 옮기고 색인에 `body_sha` 를 채운 데이터셋 뿌리입니다."""
    datasets = tmp_path / "datasets"
    card = load_card("synthetic-meetings-2", root=DATASETS).model_copy(
        update={"format": Format.PARQUET}
    )
    sessions = load_sessions(card, root=DATASETS).sessions
    write_card(card, datasets)
    write_sessions(sessions, datasets / "store" / card.name)
    rows: list[dict[str, object]] = [
        {"unit_id": each.session_id, "content_sha": "원천"} for each in sessions
    ]
    write_index(card, with_body_shas(rows, sessions), datasets)
    return datasets


def test_store_본문이_색인의_body_sha_와_다르면_세션을_적어_막는다(tmp_path: Path) -> None:
    """변환 전 원천의 지문만 믿으면 store 본문이 바뀐 실행이 같은 표본을 쟀다고 기록됩니다."""
    datasets = _store_dataset(tmp_path)
    utterances = datasets / "store" / "synthetic-meetings-2" / "utterances.parquet"
    table = parquet.read_table(utterances).to_pylist()
    table[0]["text"] = "바뀐 발화"
    parquet.write_table(pa.Table.from_pylist(table), utterances)
    workspace = replace(_workspace(tmp_path, cassettes=_with_cassette(tmp_path)), datasets=datasets)
    with pytest.raises(NotReadyError, match=f"body_sha.*{table[0]['session_id']}"):
        require_ready(_experiment(), workspace, minimum_samples=_MINIMUM)


def test_분석_자리는_기준_기록을_병합_전_커밋에서_뜨라고_막는다(tmp_path: Path) -> None:
    experiment = _experiment(workflow="analysis", conditions=[{"name": "baseline"}])
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    with pytest.raises(NotReadyError, match="병합 전 커밋"):
        require_ready(experiment, workspace, minimum_samples=_MINIMUM)


def _prompt_problems(
    tmp_path: Path, prompts: dict[str, str], overrides: dict[str, object] | None = None
) -> tuple[str, ...]:
    """정의 폴더에 `prompts/live-v2.md` 를 두고, 후보 조건이 `prompts` 로 프롬프트 파일을 적은 실험입니다."""
    definitions = tmp_path / "definitions"
    (definitions / "prompts").mkdir(parents=True)
    (definitions / "prompts" / "live-v2.md").write_text("다른 지시", encoding="utf-8")
    (definitions / "prompts" / "empty.md").write_text("", encoding="utf-8")
    (tmp_path / "outside.md").write_text("밖의 지시", encoding="utf-8")
    experiment = _experiment(
        conditions=[
            {"name": "baseline"},
            {"name": "candidate", "prompts": prompts, "overrides": overrides or {}},
        ]
    )
    workspace = replace(
        _workspace(tmp_path, cassettes=_with_cassette(tmp_path)), definitions=definitions
    )
    return problems_of(experiment, workspace, minimum_samples=_MINIMUM)


def test_정의_옆의_프롬프트_파일은_막지_않는다(tmp_path: Path) -> None:
    assert _prompt_problems(tmp_path, {"live/context": "prompts/live-v2.md"}) == ()


def test_없는_프롬프트_파일은_막는다(tmp_path: Path) -> None:
    problems = _prompt_problems(tmp_path, {"live/context": "prompts/없는.md"})
    assert any("프롬프트 파일이 없습니다" in problem for problem in problems)


def test_정의_폴더_밖의_프롬프트_파일은_막는다(tmp_path: Path) -> None:
    problems = _prompt_problems(tmp_path, {"live/context": "../outside.md"})
    assert any("정의 폴더 밖" in problem for problem in problems)


def test_모르는_프롬프트_이름은_막는다(tmp_path: Path) -> None:
    problems = _prompt_problems(tmp_path, {"live/없는-이름": "prompts/live-v2.md"})
    assert any("모르는 프롬프트" in problem for problem in problems)


def test_빈_프롬프트_파일은_막는다(tmp_path: Path) -> None:
    problems = _prompt_problems(tmp_path, {"live/context": "prompts/empty.md"})
    assert any("비었습니다" in problem for problem in problems)


def test_같은_프롬프트를_파일과_인라인으로_둘_다_주면_막는다(tmp_path: Path) -> None:
    problems = _prompt_problems(
        tmp_path,
        {"live/context": "prompts/live-v2.md"},
        {"prompt_fallbacks.live/context": "인라인 지시"},
    )
    assert any("둘 다" in problem for problem in problems)


def test_채팅_자리는_띄운다(tmp_path: Path) -> None:
    experiment = _experiment(
        workflow="chat", dataset="synthetic-chat-scope-cases-26", conditions=[{"name": "baseline"}]
    )
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    assert problems_of(experiment, workspace, minimum_samples=_MINIMUM) == ()


def test_영어_묶음에_없는_지시문은_한국어로_채우지_않고_막는다(tmp_path: Path) -> None:
    english = replace(load_policies(), prompt_fallbacks={})
    experiment = _experiment(language="en")
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    problems = problems_of(experiment, workspace, english, minimum_samples=_MINIMUM)
    assert any("live/context" in problem for problem in problems)


def _english_judge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, rubrics: bool) -> None:
    """레포에 영어 판정 자원이 생겨도 깨지지 않게 판정 자원 자리를 임시 폴더로 돌립니다."""
    korean = judge_resources(Language.KO)
    english = tmp_path / "judge-en"
    (english / "rubrics").mkdir(parents=True)
    shutil.copy(korean / "judge.yaml", english / "judge.yaml")
    if rubrics:
        for name in ("live-batch", "scale"):
            shutil.copy(korean / "rubrics" / f"{name}.yaml", english / "rubrics")
    monkeypatch.setattr(preflight, "judge_resources", lambda _language: english)


def _english_live() -> Policies:
    korean = load_policies()
    return replace(
        korean,
        prompt_fallbacks={
            "live/context": korean.prompt_fallbacks["live/context"],
            "live/precision": korean.prompt_fallbacks["live/precision"],
        },
    )


def test_영어_실행은_채점할_루브릭이_없으면_막는다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _english_judge(tmp_path, monkeypatch, rubrics=False)
    experiment = _experiment(language="en")
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    problems = problems_of(experiment, workspace, _english_live(), minimum_samples=_MINIMUM)
    assert any("루브릭 live-batch" in problem for problem in problems)


def test_조건이_바꾼_지시문_이름도_영어_묶음에서_찾는다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _english_judge(tmp_path, monkeypatch, rubrics=True)
    renamed = {"live.context.prompt": "live/relate_inline"}
    experiment = _experiment(language="en", conditions=[{"name": "a", "overrides": renamed}])
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    problems = problems_of(experiment, workspace, _english_live(), minimum_samples=_MINIMUM)
    assert any("live/relate_inline" in problem for problem in problems)


def test_구독_학생은_조건의_모델_덮어쓰기를_막는다(tmp_path: Path) -> None:
    sol = {"live.context.model": "openai/gpt-6-sol"}
    experiment = _experiment(
        student="codex", mode="live", conditions=[{"name": "a", "overrides": sol}]
    )
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    problems = problems_of(experiment, workspace, minimum_samples=_MINIMUM)
    assert any("모델 덮어쓰기" in problem for problem in problems)


def test_영어_묶음에_실행이_부르는_지시문이_있으면_막지_않는다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _english_judge(tmp_path, monkeypatch, rubrics=True)
    korean = load_policies()
    english = replace(
        korean,
        prompt_fallbacks={
            "live/context": korean.prompt_fallbacks["live/context"],
            "live/precision": korean.prompt_fallbacks["live/precision"],
        },
    )
    experiment = _experiment(language="en")
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    assert problems_of(experiment, workspace, english, minimum_samples=_MINIMUM) == ()


def test_영어_회의_요약은_입력_문구가_없으면_막는다(tmp_path: Path) -> None:
    english = replace(load_policies(), phrases={})
    experiment = _experiment(language="en", workflow="meeting_summary")
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    problems = problems_of(experiment, workspace, english, minimum_samples=_MINIMUM)
    assert any("agenda/transcript" in problem for problem in problems)


def test_영어_실시간은_입력_문구가_없으면_막는다(tmp_path: Path) -> None:
    """실시간 문구가 빠진 언어는 실행을 띄운 뒤 조립에서 멈추므로 미리 막습니다."""
    english = replace(load_policies(), phrases={})
    experiment = _experiment(language="en")
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    problems = problems_of(experiment, workspace, english, minimum_samples=_MINIMUM)
    assert any("live/precision_window" in problem for problem in problems)


def test_구독_학생은_채팅을_돌_수_없다(tmp_path: Path) -> None:
    experiment = _experiment(student="codex", mode="live", workflow="chat")
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    problems = problems_of(experiment, workspace, minimum_samples=_MINIMUM)
    assert any("구독 학생으로 돌 수 없습니다" in problem for problem in problems)


def test_구독_학생은_재생_모드로_돌지_않는다(tmp_path: Path) -> None:
    experiment = _experiment(student="codex", mode="replay")
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    problems = problems_of(experiment, workspace, minimum_samples=_MINIMUM)
    assert any("live 모드로만" in problem for problem in problems)


def test_구독_학생은_과금_승인을_묻지_않는다(tmp_path: Path) -> None:
    experiment = _experiment(student="codex", mode="live")
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    problems = problems_of(experiment, workspace, minimum_samples=_MINIMUM)
    assert not any("--paid" in problem or "max_usd" in problem for problem in problems)


def _english_live_problems(tmp_path: Path, prompts: dict[str, str]) -> tuple[str, ...]:
    """실시간 지시문 둘이 빠진 영어 묶음에 정의 옆 파일로 주입한 영어 실험입니다."""
    english = load_policies(language=Language.EN)
    without_live = {
        name: text
        for name, text in english.prompt_fallbacks.items()
        if name not in {"live/context", "live/precision"}
    }
    definitions = tmp_path / "definitions"
    definitions.mkdir()
    (definitions / "context.md").write_text("context in English", encoding="utf-8")
    (definitions / "precision.md").write_text("precision in English", encoding="utf-8")
    experiment = _experiment(language="en", conditions=[{"name": "translated", "prompts": prompts}])
    workspace = replace(
        _workspace(tmp_path, cassettes=_with_cassette(tmp_path)), definitions=definitions
    )
    return problems_of(
        experiment,
        workspace,
        replace(english, prompt_fallbacks=without_live),
        minimum_samples=_MINIMUM,
    )


def test_영어_묶음에_없는_지시문도_주입하면_영어_실험이_뜬다(tmp_path: Path) -> None:
    problems = _english_live_problems(
        tmp_path, {"live/context": "context.md", "live/precision": "precision.md"}
    )

    assert problems == ()


def test_영어_실험에서_지시문_하나만_주입하면_빠진_것을_막는다(tmp_path: Path) -> None:
    problems = _english_live_problems(tmp_path, {"live/context": "context.md"})

    assert any("live/precision" in problem for problem in problems)


def test_영어_채팅은_도구_설명_문구가_없으면_막는다(tmp_path: Path) -> None:
    """도구 설명이 빠진 언어는 한국어 설명으로 물러서지 않고 미리 막습니다."""
    english = replace(load_policies(), phrases={})
    experiment = _experiment(language="en", workflow="chat")
    workspace = _workspace(tmp_path, cassettes=_with_cassette(tmp_path))
    problems = problems_of(experiment, workspace, english, minimum_samples=_MINIMUM)
    assert any("chat/tool/transcripts_search" in problem for problem in problems)

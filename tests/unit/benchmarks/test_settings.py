"""벤치마크 조정 값을 yml 에서 읽습니다. 모르는 키는 띄우기 전에 거절합니다."""

import hashlib
import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from benchmarks.settings import (
    DEFAULT_SETTINGS,
    BenchmarkEnv,
    BenchmarkSettings,
    JudgeSource,
    load_settings,
)


def test_기본_설정_파일을_읽는다() -> None:
    assert load_settings(DEFAULT_SETTINGS).experiment.minimum_samples > 0


def test_모르는_키는_거절한다(tmp_path: Path) -> None:
    raw = yaml.safe_load(DEFAULT_SETTINGS.read_text(encoding="utf-8"))
    raw["judge"]["modle"] = "오타"
    path = tmp_path / "settings.yml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ValidationError):
        load_settings(path)


def _with_annotators(tmp_path: Path, models: list[str]) -> Path:
    raw = yaml.safe_load(DEFAULT_SETTINGS.read_text(encoding="utf-8"))
    raw["annotation"]["models"] = models
    path = tmp_path / "settings.yml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    return path


def test_앵커_주석_모델_둘이_같은_계열이면_거절한다(tmp_path: Path) -> None:
    path = _with_annotators(tmp_path, ["openai/gpt-a", "openai/gpt-b"])
    with pytest.raises(ValidationError):
        load_settings(path)


def test_보관_접두사의_경로_조작을_거절한다(tmp_path: Path) -> None:
    raw = yaml.safe_load(DEFAULT_SETTINGS.read_text(encoding="utf-8"))
    raw["storage"]["lanes"] = "../lanes"
    path = tmp_path / "settings.yml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ValidationError):
        load_settings(path)


def test_앵커_주석_모델이_판정자와_같은_계열이면_거절한다(tmp_path: Path) -> None:
    judge = load_settings(DEFAULT_SETTINGS).judge.model
    path = _with_annotators(tmp_path, [judge, "anthropic/claude-x"])
    with pytest.raises(ValidationError):
        load_settings(path)


def test_기계별_값을_BENCHMARK_환경변수에서_읽는다(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BENCHMARK_RESULTS_BUCKET", "heymoa-benchmarks-test")

    assert BenchmarkEnv(_env_file=None).results_bucket == "heymoa-benchmarks-test"


def test_기계별_값을_env_파일에서_읽는다(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BENCHMARK_AWS_PROFILE", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("BENCHMARK_AWS_PROFILE=heymoa-sso\nLLM_API_KEY=x\n", encoding="utf-8")

    assert BenchmarkEnv(_env_file=env_file).aws_profile == "heymoa-sso"


def test_버킷을_비우면_원격_보관을_안_한다(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BENCHMARK_RESULTS_BUCKET", "  ")

    assert BenchmarkEnv(_env_file=None).is_remote_enabled is False


def test_버킷이_있으면_원격_보관을_한다(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BENCHMARK_RESULTS_BUCKET", "heymoa-benchmarks-test")

    assert BenchmarkEnv(_env_file=None).is_remote_enabled is True


def _codex_settings() -> BenchmarkSettings:
    return load_settings(DEFAULT_SETTINGS).model_copy(update={"judge_source": JudgeSource.CODEX})


def test_codex_출처면_등급_판정자는_codex_모델이다() -> None:
    settings = _codex_settings()
    assert settings.judge_in_use.model == settings.codex_judge.model


def test_codex_출처면_주장_판정자도_codex_모델이다() -> None:
    settings = _codex_settings()
    assert settings.claim_judge_in_use.model == settings.codex_judge.model


def test_codex_기본_모델은_제품_모델과_다르다() -> None:
    assert load_settings(DEFAULT_SETTINGS).codex_judge.model != "gpt-5.6-luna"


def test_게이트웨이_판정자_설정은_app600_binding_의_sha_와_같다() -> None:
    """후보 판정(app-600)이 판정자 설정 sha 를 묶어 둡니다. 칸을 더하면 동결 증거를 다시 채점할 수 없습니다."""
    values = load_settings(DEFAULT_SETTINGS).judge_in_use.model_dump(mode="json")
    encoded = json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(encoded.encode()).hexdigest() == (
        "5338be7303f802a1183f7a441e2cb1c5c8404b3f9da77a74c38b2f17b2872ce9"
    )

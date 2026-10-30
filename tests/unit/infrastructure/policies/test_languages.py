import shutil
from pathlib import Path

import pytest
import yaml

from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.policies import loading
from heymoa.infrastructure.policies.loading import load_languages


@pytest.fixture
def manifest(tmp_path: Path) -> Path:
    packaged = Path(loading.__file__).parent
    for file in packaged.glob("*.yml"):
        shutil.copy2(file, tmp_path / file.name)
    for name in ("prompts", "phrases"):
        shutil.copytree(packaged / name, tmp_path / name)
    return tmp_path / "heymoa.yml"


def _drop(file: Path, key: str) -> None:
    values = yaml.safe_load(file.read_text())
    del values[key]
    file.write_text(yaml.safe_dump(values, allow_unicode=True))


def test_패키지의_두_언어_묶음이_기동_검사를_통과합니다() -> None:
    assert set(load_languages()) == {Language.KO, Language.EN}


def test_영어_지시문이_하나_빠지면_기동을_막습니다(manifest: Path) -> None:
    _drop(manifest.parent / "prompts/en/live.yml", "live/context")
    with pytest.raises(ValueError, match="지시문 키"):
        load_languages(manifest)


def test_두_언어에_같은_필수_지시문이_빠져도_기동을_막습니다(manifest: Path) -> None:
    for language in Language:
        _drop(manifest.parent / f"prompts/{language}/analysis.yml", "meeting/assignments")
    with pytest.raises(ValueError, match="필수 지시문"):
        load_languages(manifest)


def test_영어_코드_문구가_하나_빠지면_기동을_막습니다(manifest: Path) -> None:
    _drop(manifest.parent / "phrases/en.yml", "code/meeting/input/title")
    with pytest.raises(ValueError, match="코드 문구"):
        load_languages(manifest)


def test_쓰지_않는_영어_코드_문구가_남아도_기동을_막습니다(manifest: Path) -> None:
    file = manifest.parent / "phrases/en.yml"
    file.write_text(file.read_text() + "\ncode/unused: Unused\n")
    with pytest.raises(ValueError, match="코드 문구"):
        load_languages(manifest)


def test_공통_문구가_한_언어에만_빠지면_기동을_막습니다(manifest: Path) -> None:
    _drop(manifest.parent / "phrases/en.yml", "summary/proposals")
    with pytest.raises(ValueError, match="공통 문구"):
        load_languages(manifest)


@pytest.mark.parametrize("path", ["prompts/en", "phrases/en.yml"])
def test_영어_폴더나_문구_파일이_없으면_기동을_막습니다(manifest: Path, path: str) -> None:
    target = manifest.parent / path
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    with pytest.raises(FileNotFoundError):
        load_languages(manifest)


def test_내용이_빈_영어_지시문도_기동을_막습니다(manifest: Path) -> None:
    file = manifest.parent / "prompts/en/analysis.yml"
    values = yaml.safe_load(file.read_text())
    values["meeting/assignments"] = " "
    file.write_text(yaml.safe_dump(values, allow_unicode=True))
    with pytest.raises(ValueError, match="비었습니다"):
        load_languages(manifest)


def test_한국어_진행_문구를_유지하고_영어_문구를_따로_읽습니다() -> None:
    bundles = load_languages()
    assert (
        bundles[Language.KO].chat.progress.model_dump(),
        bundles[Language.EN].chat.progress.model_dump(),
    ) == (
        {"reporting": "찾은 내용을 정리하고 있어요", "answering": "찾은 내용을 모았어요"},
        {"reporting": "I'm organizing what I found.", "answering": "I've gathered the findings."},
    )


def test_영어_묶음의_관계_라벨은_영어이고_한국어는_그대로입니다() -> None:
    bundles = load_languages()
    assert (
        bundles[Language.KO].relations.rule("DETAILS").label,
        bundles[Language.EN].relations.rule("DETAILS").label,
    ) == ("구체화", "Specifies")


def test_근거_관계_사유는_한국어를_유지하고_영어를_따로_읽습니다() -> None:
    bundles = load_languages()
    assert (
        bundles[Language.KO].relations.rule("SUPPORTS").evidence,
        bundles[Language.EN].relations.rule("SUPPORTS").evidence,
    ) == ("결정의 이유", "Reason for decision")


def test_영어_관계_라벨이_하나_빠지면_기동을_막습니다(manifest: Path) -> None:
    _drop(manifest.parent / "phrases/en.yml", "code/live/relation_label/updates")
    with pytest.raises(KeyError):
        load_languages(manifest)

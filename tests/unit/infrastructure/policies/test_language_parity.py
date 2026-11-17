"""두 언어의 문구 키가 어긋나면 기동이 실패합니다. 한쪽만 고친 배포는 뜨지 않습니다."""

import shutil
from importlib import resources
from pathlib import Path

import pytest

from heymoa.infrastructure.policies.loading import MANIFEST_FILE, load_languages

POLICIES = Path(str(resources.files("heymoa.infrastructure.policies")))


def _copy_without(tmp_path: Path, phrases_file: str, key: str) -> Path:
    shutil.copytree(
        POLICIES, tmp_path / "policies", ignore=shutil.ignore_patterns("*.py", "__pycache__")
    )
    target = tmp_path / "policies" / "phrases" / phrases_file
    lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
    target.write_text("".join(line for line in lines if not line.startswith(f"{key}:")), "utf-8")
    return tmp_path / "policies" / MANIFEST_FILE


def test_패키지의_두_언어는_키가_맞습니다() -> None:
    assert set(load_languages()) == {"ko", "en"}


@pytest.mark.parametrize(
    ("phrases_file", "key"),
    [("en.yml", "agenda/transcript"), ("en.yml", "code/chat/failure/no_answer")],
    ids=["공통 문구", "코드 문구"],
)
def test_영어에서_키_하나가_빠지면_기동이_실패합니다(
    tmp_path: Path, phrases_file: str, key: str
) -> None:
    with pytest.raises(ValueError, match="키가"):
        load_languages(_copy_without(tmp_path, phrases_file, key))

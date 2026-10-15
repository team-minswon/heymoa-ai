"""배포가 부르는 `scripts.*` 가 운영 이미지에 들어 있는가.

이미지는 `scripts/` 를 골라 복사합니다. 하나를 빠뜨리면 배포가 그 단계에서 `ModuleNotFoundError` 로 멈춥니다.
"""

import re

from tests.paths import ROOT


def test_every_script_the_deploy_runs_is_copied_into_the_image() -> None:
    deploy = (ROOT / ".github/workflows/deploy.yml").read_text(encoding="utf-8")
    dockerfile = (ROOT / "infra/Dockerfile").read_text(encoding="utf-8")
    called = set(re.findall(r"python -m scripts\.(\w+)", deploy))
    copied = set(re.findall(r"scripts/(\w+)\.py", dockerfile))
    assert called - copied == set()


def test_image_copies_only_scripts_that_exist() -> None:
    """지운 스크립트를 복사하면 이미지 빌드가 `COPY` 에서 멈춥니다."""
    dockerfile = (ROOT / "infra/Dockerfile").read_text(encoding="utf-8")
    copied = set(re.findall(r"scripts/(\w+)\.py", dockerfile))
    assert {name for name in copied if not (ROOT / "scripts" / f"{name}.py").exists()} == set()

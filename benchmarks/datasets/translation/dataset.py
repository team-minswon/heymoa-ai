"""샘플 데이터셋 하나를 케이스마다 번역해 새 이름의 카드·색인·샘플로 씁니다. 원본은 고치지 않습니다.

두 번 걸려 사람 검토로 넘어간 케이스는 셋에 넣지 않고 `translation-review/<새 이름>/` 에 지적과 함께 둡니다.
"""

import asyncio
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from benchmarks.datasets.card import load_card
from benchmarks.datasets.fingerprint import content_sha_of, dataset_fingerprint, load_index_rows
from benchmarks.datasets.translation.case import (
    CaseTranslation,
    TranslationPrompts,
    TranslationStatus,
    translate_case,
)
from benchmarks.grading.models.families import Ask

__all__ = ["TranslationRelease", "admit_reviewed", "translate_dataset"]

_EXPECT = "expect"


@dataclass(frozen=True, slots=True)
class TranslationRelease:
    """카드 설명에 남길 번역 버전의 내력입니다."""

    version: str
    prompts: str
    prompt: str = "translate"
    """번역 지시문 파일 이름입니다. 카드의 다시 만드는 명령에 적습니다."""


async def translate_dataset(
    ask: Ask,
    prompts: TranslationPrompts,
    root: Path,
    source: str,
    target: str,
    release: TranslationRelease,
    report: Callable[[str, CaseTranslation], None],
) -> dict[TranslationStatus, int]:
    """케이스마다 번역하고 상태별 수를 돌려줍니다. 셋에 든 케이스가 없으면 카드를 쓰지 않습니다.

    Raises:
        CardNotFoundError, FileNotFoundError: 원천 카드나 샘플이 없습니다.
        FileExistsError: 같은 이름의 번역 셋이 이미 있습니다. 탈락한 옛 케이스가 남지 않게 덮어쓰지 않습니다.
    """
    folder = root / "samples" / source
    load_card(source, root=root)
    names = sorted(path.stem for path in folder.glob("*.json"))
    if not names:
        raise FileNotFoundError(f"번역할 샘플이 없습니다: {folder}")
    if (root / "samples" / target).exists() or (root / "cards" / f"{target}.yaml").exists():
        raise FileExistsError(
            f"번역 셋이 이미 있습니다: {target}. 새 번역 버전은 새 이름으로 씁니다"
        )

    async def one(name: str) -> tuple[str, CaseTranslation]:
        try:
            translated = await translate_case(ask, prompts, _document(folder, name))
        except Exception as error:  # noqa: BLE001 — 케이스 하나의 실패는 그 케이스의 실패입니다
            translated = CaseTranslation(TranslationStatus.FAILED, None, (type(error).__name__,))
        report(name, translated)
        return name, translated

    results = dict(await asyncio.gather(*(one(name) for name in names)))
    done = {
        name: result.document
        for name, result in results.items()
        if result.status is TranslationStatus.DONE and result.document is not None
    }
    for name, result in results.items():
        if result.status is TranslationStatus.REVIEW:
            _write_review(root / "translation-review" / target, name, result)
    if done:
        _write_samples(root / "samples" / target, done)
        _write_index(root, source, target, sorted(done))
        _write_card(root, source, target, len(done), release)
    counts = dict.fromkeys(TranslationStatus, 0)
    for result in results.values():
        counts[result.status] += 1
    return counts


def admit_reviewed(root: Path, source: str, target: str, review: Path) -> int:
    """사람이 검토해 고친 케이스를 셋에 들이고 색인과 카드를 다시 씁니다. 들인 뒤의 셋 크기를 돌려줍니다.

    `review` 의 파일은 `translation-review/` 와 같은 모양(`problems`·`translation`)입니다.
    """
    documents = {
        path.stem: json.loads(path.read_text("utf-8"))["translation"]
        for path in sorted(review.glob("*.json"))
    }
    samples = root / "samples" / target
    _write_samples(samples, documents)
    names = sorted(path.stem for path in samples.glob("*.json"))
    _write_index(root, source, target, names)
    path = root / "cards" / f"{target}.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["size"] = len(names)
    raw["description"] = re.sub(r"- cases: \d+ /", f"- cases: {len(names)} /", raw["description"])
    path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=True), encoding="utf-8")
    return len(names)


def _document(folder: Path, name: str) -> dict[str, Any]:
    expect = folder / _EXPECT / f"{name}.json"
    return {
        "case": json.loads((folder / f"{name}.json").read_text("utf-8")),
        "expect": json.loads(expect.read_text("utf-8")) if expect.is_file() else None,
    }


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def _write_samples(folder: Path, documents: dict[str, dict[str, Any]]) -> None:
    (folder / _EXPECT).mkdir(parents=True, exist_ok=True)
    for name, document in documents.items():
        (folder / f"{name}.json").write_text(_dump(document["case"]), encoding="utf-8")
        if document["expect"] is not None:
            (folder / _EXPECT / f"{name}.json").write_text(
                _dump(document["expect"]), encoding="utf-8"
            )


def _write_review(folder: Path, name: str, result: CaseTranslation) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    body = {"problems": list(result.problems), "translation": result.document}
    (folder / f"{name}.json").write_text(_dump(body), encoding="utf-8")


def _write_index(root: Path, source: str, target: str, names: list[str]) -> None:
    rows = load_index_rows(load_card(source, root=root), root=root)
    samples = root / "samples" / target
    written = []
    for name in names:
        row = dict(rows[name]) | {"content_sha": content_sha_of(samples / f"{name}.json")}
        expect = samples / _EXPECT / f"{name}.json"
        if "expectation_sha256" in row and expect.is_file():
            row["expectation_sha256"] = content_sha_of(expect)
        written.append(row)
    unit = next((root / "index" / source).glob("*.jsonl")).name
    folder = root / "index" / target
    folder.mkdir(parents=True, exist_ok=True)
    (folder / unit).write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in written),
        encoding="utf-8",
    )


def _write_card(
    root: Path, source: str, target: str, size: int, release: TranslationRelease
) -> None:
    card = load_card(source, root=root)
    fingerprint = dataset_fingerprint(card, load_index_rows(card, root=root))
    raw = yaml.safe_load((root / "cards" / f"{source}.yaml").read_text(encoding="utf-8"))
    raw |= {
        "name": target,
        "size": size,
        "fetch": f"본문은 datasets/samples/{target} 에 커밋돼 있습니다. "
        f"`python -m benchmarks translate {source} {target} --version {release.version} "
        f"--prompt {release.prompt}` 로 다시 만듭니다",
        "description": (
            f"`{source}` 를 영어로 옮긴 번역 셋입니다. 원본의 설명은 원본 카드에 있습니다.\n"
            "- language: en\n"
            f"- translated_from: {source} ({fingerprint[:12]})\n"
            f"- translation: {release.version}\n"
            f"- translation_prompts: {release.prompts}\n"
            f"- cases: {size} / {card.size}\n"
        ),
    }
    (root / "cards" / f"{target}.yaml").write_text(
        yaml.safe_dump(raw, allow_unicode=True, sort_keys=True), encoding="utf-8"
    )

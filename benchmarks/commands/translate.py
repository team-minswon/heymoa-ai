"""`translate`: 샘플 데이터셋 하나를 영어 번역 셋으로 씁니다. 번역은 sol, 의미 대조는 Sonnet 이고 구독 경로라 과금되지 않습니다."""

import argparse
import asyncio
import hashlib
from pathlib import Path

from benchmarks.datasets.translation.case import (
    CaseTranslation,
    TranslationPrompts,
    TranslationStatus,
)
from benchmarks.datasets.translation.dataset import TranslationRelease, translate_dataset
from benchmarks.grading.models.families import SubscriptionFamilies
from benchmarks.settings import BenchmarkSettings
from benchmarks.storage.archive import ResultArchive

__all__ = ["add_translate"]

_CACHE = "dataset-translation"
_PROMPTS = Path(__file__).parents[1] / "datasets" / "translation" / "prompts"


def add_translate(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("source", help="번역할 샘플 데이터셋 카드 이름입니다")
    parser.add_argument("target", help="번역 셋 이름입니다(`-ko` → `-en`, 없으면 끝에 `-en`)")
    parser.add_argument("--version", required=True, help="번역 버전입니다(tr-v1 …)")
    parser.add_argument(
        "--prompt",
        default="translate",
        help="번역 지시문 파일 이름입니다. 채팅 케이스는 translate-chat 입니다",
    )
    parser.set_defaults(handler=_translate)


def _translate(
    args: argparse.Namespace, settings: BenchmarkSettings, _archive: ResultArchive
) -> int:
    prompts = TranslationPrompts(
        (_PROMPTS / f"{args.prompt}.md").read_text("utf-8"),
        (_PROMPTS / "meaning.md").read_text("utf-8"),
    )
    release = TranslationRelease(
        args.version,
        f"translate {_short(prompts.translate)} · meaning {_short(prompts.meaning)}",
        args.prompt,
    )
    families = SubscriptionFamilies(settings.unit_judges, _CACHE)
    try:
        counts = asyncio.run(
            translate_dataset(
                families.ask,
                prompts,
                settings.paths.datasets,
                args.source,
                args.target,
                release,
                _report,
            )
        )
    except (FileNotFoundError, FileExistsError) as error:
        print(error)
        return 2
    print(" · ".join(f"{status.value} {count}" for status, count in counts.items()))
    return 0 if counts[TranslationStatus.FAILED] == 0 else 1


def _report(name: str, result: CaseTranslation) -> None:
    if result.status is TranslationStatus.DONE:
        return
    print(f"{name}: {result.status.value} · " + " / ".join(result.problems))


def _short(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]

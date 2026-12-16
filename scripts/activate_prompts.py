"""한국어·영어 지시문 묶음을 ai DB 에 등록하고 활성화합니다. 배포가 마이그레이션 바로 뒤에 부릅니다.

실행: `uv run python -m scripts.activate_prompts --commit <배포 SHA>`
본문이 같은 이름은 아무것도 바뀌지 않으므로 여러 번 돌려도 됩니다. 실패하면 종료 코드가 0 이 아니고,
배포는 서비스를 바꾸기 전에 멈춥니다.
"""

import argparse
import asyncio
import sys
from collections.abc import Mapping, Sequence

from heymoa.application.services.prompt_version_service import PromptVersionService
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.config.settings import DatabaseSettings
from heymoa.infrastructure.observability.database import OtelTransactionMetrics
from heymoa.infrastructure.persistence.database.engine import create_engine
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.prompts.prompt_version_dao import PromptVersionDao
from heymoa.infrastructure.policies.loading import load_languages


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True, help="이력에 남길 배포 커밋 SHA")
    args = parser.parse_args(argv)

    bundles = load_languages()
    prompts = {
        **bundles[Language.KO].prompt_fallbacks,
        **{f"en:{name}": text for name, text in bundles[Language.EN].prompt_fallbacks.items()},
    }
    changed = asyncio.run(_activate(prompts, args.commit))
    for name in changed:
        print(f"활성화  {name}")
    print(f"프롬프트 {len(prompts)}개 중 {len(changed)}개의 활성 버전이 바뀌었습니다")
    return 0


async def _activate(prompts: Mapping[str, str], commit: str) -> Sequence[str]:
    database = TransactionRunner(create_engine(DatabaseSettings().url), OtelTransactionMetrics())
    try:
        return await PromptVersionService(PromptVersionDao(database)).activate_prompts(
            prompts, commit
        )
    finally:
        database.engine.dispose()


if __name__ == "__main__":
    sys.exit(main())

"""운영에 꼭 있어야 하는 설정이 다 있는지 봅니다. 배포가 마이그레이션 앞에서 부릅니다.

실행: `uv run python -m scripts.check_settings`
빠진 것이 있으면 환경변수 이름을 전부 찍고 종료 코드 `1`입니다. 네트워크에는 붙지 않습니다 —
값이 있는지만 보고, 붙을 수 있는지는 기동 검증과 마이그레이션이 봅니다.
"""

import dataclasses
import sys

from heymoa.infrastructure.config.settings import missing_in_prod
from heymoa.infrastructure.container.config import Settings


def main() -> int:
    settings = Settings.from_env()
    missing = missing_in_prod(*(getattr(settings, f.name) for f in dataclasses.fields(settings)))
    if not missing:
        print("필수 설정이 모두 있습니다")
        return 0
    print("운영에 필요한 설정이 빠졌습니다: " + ", ".join(missing))
    if "DATABASE_URL" in missing:
        print(
            "DATABASE_URL 은 RDS_SECRET_ID · DATABASE_URL_TEMPLATE 으로 조립됩니다. 그 둘도 보세요"
        )
    return 1


if __name__ == "__main__":
    sys.exit(main())

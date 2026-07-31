"""운영 설정을 AWS Secrets Manager에서 읽습니다. `APP_ENV=prod`일 때만 붙습니다.

시크릿 이름과 키 이름은 배포 계약입니다. 그래서 이 파일은 옛 패키지와 같은 모양이고,
다시 쓰지 않았습니다. 바꾸면 운영 compose와 시크릿을 같이 고쳐야 합니다.

**배포가 아니라 기동할 때마다 읽습니다.** RDS 마스터 비밀번호가 7일마다 회전해서,
환경변수로 박아두면 회전 뒤 재배포 말고는 손쓸 자리가 없습니다. 기동 때 읽으면
`docker restart` 하나로 회복됩니다.
"""

import json
import os
from functools import cache
from typing import Any
from urllib.parse import quote

from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

__all__ = ["AwsSecretsSource"]

# 시크릿의 이름이지 값이 아닙니다. 변수명에 SECRET이 있어서 S105가 잡습니다.
DEFAULT_APP_SECRET_ID = "heymoa/ai/prod"  # noqa: S105


@cache
def _load(secret_id: str) -> dict[str, str]:
    """시크릿 하나를 읽어 JSON으로 풉니다.

    **region을 명시해 넘깁니다.** botocore는 `AWS_DEFAULT_REGION`만 보고 `AWS_REGION`은
    안 보는데(1.43.56 확인), 운영 compose가 주는 것은 후자입니다. 명시하지 않으면
    `NoRegionError`로 기동과 마이그레이션이 둘 다 시작 전에 실패합니다.

    캐시는 설정이 영역별로 나뉘어 이 소스가 기동 한 번에 다섯 번 붙기 때문입니다.
    boto3 import가 함수 안에 있는 것은 `local`·`dev`가 이 경로를 안 타서입니다.
    """
    import boto3

    client = boto3.client("secretsmanager", region_name=os.environ.get("AWS_REGION") or None)
    response = client.get_secret_value(SecretId=secret_id)
    parsed: dict[str, str] = json.loads(response["SecretString"])
    return parsed


class AwsSecretsSource(PydanticBaseSettingsSource):
    """시크릿 둘(앱·RDS)을 읽어 설정 필드로 만듭니다.

    주소와 DB 이름은 비밀이 아니라 시크릿에 안 넣습니다 — 템플릿을 compose에 커밋하고
    회전하는 자격증명만 가져와 채웁니다.
    """

    def __init__(self, settings_cls: type[BaseSettings]) -> None:
        super().__init__(settings_cls)
        self._app_secret_id = os.environ.get("APP_SECRET_ID", DEFAULT_APP_SECRET_ID)
        self._rds_secret_id = os.environ.get("RDS_SECRET_ID", "")
        self._url_template = os.environ.get("DATABASE_URL_TEMPLATE", "")

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        # 값을 `__call__`에서 통째로 만듭니다. 추상 메서드라 정의만 둡니다.
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        # 빈 문자열은 넘기지 않습니다. 시크릿에 자리만 만들어둔 키가 기본값을 덮으면
        # Langfuse처럼 "키가 없으면 끈다"로 동작하는 설정이 켜진 것처럼 보입니다.
        values: dict[str, Any] = {
            key.upper(): value for key, value in _load(self._app_secret_id).items() if value != ""
        }

        if self._rds_secret_id and self._url_template:
            credentials = _load(self._rds_secret_id)
            # 비밀번호를 그대로 끼우면 안 됩니다. RDS가 만드는 값에는 `/`, `@`, `#`가
            # 들어갈 수 있고, 그러면 URL 파서가 호스트 경계를 엉뚱한 곳에서 끊습니다.
            values["DATABASE_URL"] = self._url_template.format(
                user=quote(credentials["username"], safe=""),
                password=quote(credentials["password"], safe=""),
            )

        return values

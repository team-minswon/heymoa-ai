"""운영 설정을 AWS Secrets Manager에서 읽습니다.

`APP_ENV=prod`일 때만 `Settings`에 붙습니다. 파일로 떨구지 않고 **기동할 때마다** 읽는
이유는 RDS 마스터 비밀번호가 7일마다 회전하기 때문입니다. 배포 시점에 읽어 환경변수로
박아두면 회전 뒤 재연결하는 순간 인증이 깨지고, 그때는 재배포 말고는 손쓸 자리가 없습니다.
기동할 때 읽으면 `docker restart` 하나로 회복됩니다.
"""

import json
import os
from functools import cache
from typing import Any
from urllib.parse import quote

from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

# 시크릿의 이름이지 값이 아닙니다. 변수명에 SECRET이 있어서 S105가 잡습니다.
DEFAULT_APP_SECRET_ID = "heymoa/ai/prod"  # noqa: S105


@cache
def _load(secret_id: str) -> dict[str, str]:
    """시크릿 하나를 읽어 JSON으로 풉니다.

    boto3를 함수 안에서 import하는 이유는 `local`·`dev`에서는 이 경로를 아예 타지 않기
    때문입니다. 모듈 최상단에 두면 쓰지도 않는 곳에서 import 비용을 냅니다.

    **캐시가 필요합니다.** 설정이 영역별로 나뉘어 있어서 이 소스가 기동 한 번에 다섯 번
    붙습니다. 캐시가 없으면 같은 시크릿을 다섯 번 읽습니다. 프로세스가 기동할 때 한 번
    읽는다는 성질은 그대로입니다 — 회전한 값은 재기동으로 받습니다.

    **region을 명시해 넘깁니다.** botocore는 region을 `AWS_DEFAULT_REGION`에서만 읽고
    `AWS_REGION`은 보지 않습니다(1.43.56의 조회 순서를 확인했습니다). 그런데 운영 compose가
    주는 것은 `AWS_REGION` 쪽이라, 명시하지 않으면 `NoRegionError`로 마이그레이션과 기동이
    **둘 다 시작 전에** 실패합니다. 값이 없으면 `None`을 넘겨 boto3의 평소 탐색에 맡깁니다.
    """
    import boto3

    client = boto3.client("secretsmanager", region_name=os.environ.get("AWS_REGION") or None)
    response = client.get_secret_value(SecretId=secret_id)
    parsed: dict[str, str] = json.loads(response["SecretString"])
    return parsed


class AwsSecretsSource(PydanticBaseSettingsSource):
    """시크릿 둘을 읽어 `Settings` 필드로 만듭니다.

    - 앱 시크릿(`APP_SECRET_ID`): 키를 환경변수 이름 그대로 씁니다 (필드 alias와 같습니다)
    - RDS 관리형 시크릿(`RDS_SECRET_ID`): 자격증명만 꺼내 `DATABASE_URL_TEMPLATE`에 채웁니다

    주소와 DB 이름을 시크릿에 넣지 않는 이유는 그것이 비밀이 아니기 때문입니다. 템플릿은
    compose에 커밋하고, 회전하는 자격증명만 시크릿에서 가져옵니다.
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

"""운영 설정을 AWS Secrets Manager 에서 읽습니다. `APP_ENV=prod` 일 때만 씁니다."""

import json
import os
from functools import cache
from typing import Any
from urllib.parse import quote

from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

__all__ = ["AwsSecretsSource"]

DEFAULT_APP_SECRET_ID = "heymoa/ai/prod"  # noqa: S105


@cache
def _load(secret_id: str) -> dict[str, str]:
    """시크릿 하나를 읽어 JSON 으로 풉니다."""
    import boto3

    client = boto3.client("secretsmanager", region_name=os.environ.get("AWS_REGION") or None)
    response = client.get_secret_value(SecretId=secret_id)
    parsed: dict[str, str] = json.loads(response["SecretString"])
    return parsed


class AwsSecretsSource(PydanticBaseSettingsSource):
    """앱 시크릿과 RDS 시크릿을 읽어 설정 필드를 채웁니다."""

    def __init__(self, settings_cls: type[BaseSettings]) -> None:
        super().__init__(settings_cls)
        self._app_secret_id = os.environ.get("APP_SECRET_ID", DEFAULT_APP_SECRET_ID)
        self._rds_secret_id = os.environ.get("RDS_SECRET_ID", "")
        self._url_template = os.environ.get("DATABASE_URL_TEMPLATE", "")

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        values: dict[str, Any] = {
            key.upper(): value for key, value in _load(self._app_secret_id).items() if value != ""
        }

        if self._rds_secret_id and self._url_template:
            credentials = _load(self._rds_secret_id)
            values["DATABASE_URL"] = self._url_template.format(
                user=quote(credentials["username"], safe=""),
                password=quote(credentials["password"], safe=""),
            )

        return values

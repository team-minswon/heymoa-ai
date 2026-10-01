"""회의 뒤 분석 출력의 항목 목록을 항목 하나씩 읽는 바탕입니다(APP-781).

모델 출력 한 벌이 통째로 검증되면 항목 하나가 스키마를 어겨도 호출 전체가 실패합니다. 그래서 목록
칸의 항목은 하나씩 검증해 어긴 것만 버리고, 버린 항목이 어느 칸이었는지 남깁니다. 봉투(칸이 빠지거나
남는 것, 스칼라 칸)는 그대로 엄격합니다. **항목이 있었는데 전부 어겼으면** 통째로 검증해 지금처럼
실패합니다 — 빈 결과를 성공으로 세지 않습니다. JSON schema 는 바뀌지 않습니다.
"""

from typing import Any, get_args, get_origin

from pydantic import (
    BaseModel,
    ModelWrapValidatorHandler,
    PrivateAttr,
    ValidationError,
    model_validator,
)

__all__ = ["ItemListOutput"]


class ItemListOutput(BaseModel):
    _rejected: tuple[str, ...] = PrivateAttr(default=())

    def rejected_fields(self) -> tuple[str, ...]:
        """버린 항목마다 그 항목이 있던 칸 이름 하나입니다."""
        return self._rejected

    @model_validator(mode="wrap")
    @classmethod
    def _validate_items_one_by_one(
        cls, data: Any, handler: ModelWrapValidatorHandler["ItemListOutput"]
    ) -> "ItemListOutput":
        if not isinstance(data, dict):
            return handler(data)
        kept_data = dict(data)
        rejected: list[str] = []
        kept = 0
        for name, item_type in _item_fields(cls):
            items = data.get(name)
            if not isinstance(items, list):
                continue
            valid = []
            for item in items:
                try:
                    valid.append(item_type.model_validate(item))
                except ValidationError:
                    rejected.append(name)
            kept += len(valid)
            kept_data[name] = valid
        if rejected and not kept:
            return handler(data)
        output = handler(kept_data)
        output._rejected = tuple(rejected)
        return output


def _item_fields(cls: type[BaseModel]) -> list[tuple[str, type[BaseModel]]]:
    """`list[모델]` 인 칸과 그 항목 모델입니다."""
    found = []
    for name, field in cls.model_fields.items():
        args = get_args(field.annotation)
        if get_origin(field.annotation) is list and args and _is_model(args[0]):
            found.append((name, args[0]))
    return found


def _is_model(value: object) -> bool:
    return isinstance(value, type) and issubclass(value, BaseModel)

"""회의 뒤 분석 출력의 목록 칸을 항목 하나씩 검증하는 바탕 모델입니다."""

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
        """버린 항목마다 그 항목이 있던 칸 이름입니다."""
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
    """`list[모델]` 인 칸과 그 항목 모델을 돌려줍니다."""
    found = []
    for name, field in cls.model_fields.items():
        args = get_args(field.annotation)
        if get_origin(field.annotation) is list and args and _is_model(args[0]):
            found.append((name, args[0]))
    return found


def _is_model(value: object) -> bool:
    return isinstance(value, type) and issubclass(value, BaseModel)

__all__ = ["JsonValue"]

type JsonValue = str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]

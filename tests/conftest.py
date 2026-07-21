"""테스트 계층을 디렉토리로 나누고 마커는 자동으로 붙인다.

`pytest tests/unit`도 되고 `-m "not e2e"`도 된다 — 둘 중 하나를 고르는 게 아니라 둘 다 쓴다.
"""

from pathlib import Path

import pytest

LAYERS = ("unit", "integration", "e2e")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        parts = Path(str(item.fspath)).parts
        for layer in LAYERS:
            if layer in parts:
                item.add_marker(getattr(pytest.mark, layer))
                break

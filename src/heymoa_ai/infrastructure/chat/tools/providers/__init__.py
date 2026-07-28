"""도구 묶음을 모읍니다. **연동 하나가 파일 하나입니다.**

새 provider를 붙일 때 이 폴더에 파일을 만들고 `SPECS`를 내놓으면 끝입니다.
import 목록도 등록 튜플도 없습니다.

```python
SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(name="notion.create_page", kind="write", credential="notion", build=build_create),
)
```

**수집이 암묵적이라 오타 하나로 도구가 조용히 사라집니다.** 그래서
`tests/unit/test_tool_providers.py`가 이 폴더의 모든 모듈이 `SPECS`를 내놓는지,
이름이 계약 형식인지, 모델 이름이 provider가 받는 형식인지를 검사합니다.
그 테스트가 이 설계의 조건입니다. 없으면 명시 목록으로 되돌려야 합니다.
"""

import importlib
import pkgutil

from heymoa_ai.infrastructure.chat.tools.spec import ToolSpec

__all__ = ["MODULES", "collect"]

MODULES: tuple[str, ...] = tuple(
    sorted(
        module.name for module in pkgutil.iter_modules(__path__) if not module.name.startswith("_")
    )
)
"""이 폴더의 provider 모듈 이름입니다. 검사 테스트가 이 목록을 훑습니다."""


def collect() -> tuple[ToolSpec, ...]:
    """모듈 이름 순서로 모읍니다. **순서가 결정적이어야** 모델에게 가는 도구 목록이
    실행마다 안 바뀌고, 프롬프트 캐시도 안 깨집니다."""
    specs: list[ToolSpec] = []
    for name in MODULES:
        module = importlib.import_module(f"{__name__}.{name}")
        specs.extend(getattr(module, "SPECS", ()))
    return tuple(specs)

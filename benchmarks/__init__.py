"""제품 코드를 직접 불러 실험을 돌리고 기록하는 실험 기반입니다.

제품 wheel에도 pytest 수집에도 들어가지 않습니다. 의존은 `benchmarks → heymoa` 한 방향이고
`pyproject.toml`의 import-linter 계약이 그것을 강제합니다.
"""

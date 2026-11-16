"""HTTP 표면. 버전이 붙는 계약은 `v1/`, 배포가 쓰는 것은 여기 직속입니다."""

from heymoa.presentation.api import health_router
from heymoa.presentation.api.v1 import LAB_ROUTERS
from heymoa.presentation.api.v1 import ROUTERS as V1_ROUTERS

HEALTH_ROUTERS = (health_router.router,)
ROUTERS = (*HEALTH_ROUTERS, *V1_ROUTERS)

__all__ = ["HEALTH_ROUTERS", "LAB_ROUTERS", "ROUTERS"]

"""HTTP 라우터 묶음입니다."""

from heymoa.presentation.api import health_router
from heymoa.presentation.api.v1 import LAB_ROUTERS
from heymoa.presentation.api.v1 import ROUTERS as V1_ROUTERS

HEALTH_ROUTERS = (health_router.router,)
ROUTERS = (*HEALTH_ROUTERS, *V1_ROUTERS)

__all__ = ["HEALTH_ROUTERS", "LAB_ROUTERS", "ROUTERS"]

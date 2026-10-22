"""프롬프트 버전. 조회는 어디서나, 후보 등록은 lab 에서만 열립니다. 활성화 경로는 없습니다 — 배포 태스크만 합니다."""

from fastapi import Depends

from heymoa.presentation.api.v1.router import internal_router
from heymoa.presentation.dependencies import PromptsDep, check_internal_token
from heymoa.presentation.schemas.prompts import (
    PromptCatalogResponse,
    RegisteredPromptResponse,
    RegisterPromptRequest,
)

__all__ = ["lab_router", "router"]

router = internal_router(tags=["Prompts"], dependencies=[Depends(check_internal_token)])
lab_router = internal_router(tags=["Prompts"], dependencies=[Depends(check_internal_token)])


@router.get(
    "/prompts",
    operation_id="listPrompts",
    summary="이름별 활성 버전·본문과 버전·활성화 이력",
    response_model=PromptCatalogResponse,
)
async def list_prompts(prompts: PromptsDep) -> PromptCatalogResponse:
    return PromptCatalogResponse.from_catalog(await prompts.load_catalog())


@lab_router.post(
    "/prompts",
    operation_id="registerPrompt",
    summary="lab 프롬프트 후보 등록. 활성 버전은 바꾸지 않는다",
    response_model=RegisteredPromptResponse,
)
async def register_prompt(
    payload: RegisterPromptRequest, prompts: PromptsDep
) -> RegisteredPromptResponse:
    version, created = await prompts.register_candidate(payload.name, payload.text)
    return RegisteredPromptResponse(name=version.name, version=version.version, created=created)

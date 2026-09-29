"""Candidate lane 이름을 실제 workflow adapter와 실행 의미에 연결합니다."""

import hashlib
import inspect
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.workflows.live import LiveAdapter
from benchmarks.experiment.workflows.port import WorkflowAdapter

__all__ = ["LaneIdentity", "LaneRegistration", "adapter_for", "identity_for", "register_lane"]


class LaneIdentity(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1)
    workflow: str = Field(min_length=1)
    adapter: str = Field(min_length=1)
    behavior: str = Field(min_length=1)
    implementation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    dispatch_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class LaneRegistration:
    workflow: Workflow
    adapter: WorkflowAdapter[Any]
    behavior: str


_LANES = {
    "live.s0": LaneRegistration(
        Workflow.LIVE,
        LiveAdapter(),
        "배포 정책을 그대로 쓰는 paired live 기준선",
    ),
    "live.s1": LaneRegistration(
        Workflow.LIVE,
        LiveAdapter(),
        "candidate compiled prompt를 쓰는 단일 structured live classification",
    ),
}


def register_lane(name: str, registration: LaneRegistration) -> None:
    """Lane 구현을 한 번 등록합니다. 이름 충돌은 실행 정체성을 흐리므로 거절합니다."""
    if name in _LANES:
        raise ValueError(f"candidate lane이 이미 등록됐습니다: {name}")
    _LANES[name] = registration


def adapter_for(name: str, workflow: Workflow) -> WorkflowAdapter[Any]:
    """등록한 lane과 workflow가 정확히 맞을 때만 adapter를 돌려줍니다."""
    lane = _LANES[name]
    if lane.workflow is not workflow:
        raise KeyError(f"{name}은 {workflow.value} workflow에 연결되지 않았습니다")
    return lane.adapter


def identity_for(name: str, workflow: Workflow) -> LaneIdentity:
    """Hash에 넣을 실제 adapter·dispatch 정체성입니다."""
    lane = _LANES[name]
    if lane.workflow is not workflow:
        raise KeyError(f"{name}은 {workflow.value} workflow에 연결되지 않았습니다")
    adapter_type = type(lane.adapter)
    source = inspect.getsourcefile(adapter_type)
    if source is None:
        raise ValueError(f"{adapter_type.__qualname__} 구현 파일을 찾지 못했습니다")
    adapter_path = Path(source)
    dispatch = hashlib.sha256()
    for dispatch_path in (Path(__file__), Path(__file__).with_name("runner.py")):
        dispatch.update(dispatch_path.read_bytes())
    return LaneIdentity(
        name=name,
        workflow=lane.workflow.value,
        adapter=f"{adapter_type.__module__}.{adapter_type.__qualname__}",
        behavior=lane.behavior,
        implementation_sha256=hashlib.sha256(adapter_path.read_bytes()).hexdigest(),
        dispatch_sha256=dispatch.hexdigest(),
    )

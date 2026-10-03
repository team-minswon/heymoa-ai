import asyncio
from itertools import count

import httpx
import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import Histogram, InMemoryMetricReader, NumberDataPoint, Sum

from heymoa.application.dto.project_knowledge import (
    KnowledgeItemReadDto,
    KnowledgeItemsReadDto,
    KnowledgeReadError,
)
from heymoa.infrastructure.observability.project_knowledge import (
    KnowledgeReadObserver,
    MeasuredProjectKnowledge,
)
from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge
from tests.unit.infrastructure.server.test_project_knowledge import (
    ITEM,
    PAGE,
    PROJECT,
    READER,
    fixture,
)


class Recorder:
    def __init__(self, broken: bool = False) -> None:
        self.calls: list[tuple[str, str, str | None, float]] = []
        self.broken = broken

    def record(
        self, operation: str, outcome: str, error_type: str | None, elapsed_ms: float
    ) -> None:
        self.calls.append((operation, outcome, error_type, elapsed_ms))
        if self.broken:
            raise OSError("metrics unavailable")


@pytest.mark.parametrize("broken", [False, True])
async def test_세_조회의_실제_반환과_시간은_관측_장애에도_보존됩니다(broken: bool) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        name = (
            "summary"
            if request.url.path.endswith("concept-summary")
            else "items"
            if request.url.path.endswith("items")
            else "item"
        )
        return httpx.Response(200, json=fixture(name))

    recorder = Recorder(broken)
    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(respond)
    ) as client:
        reader = MeasuredProjectKnowledge(
            HttpProjectKnowledge(client, "internal-test"),
            recorder,
            monotonic=count(0, 0.125).__next__,
        )
        items = await reader.read_items(READER, KnowledgeItemsReadDto(PROJECT, None, PAGE))
        item = await reader.read_item(READER, KnowledgeItemReadDto(PROJECT, ITEM, 4, PAGE, PAGE))
        summary = await reader.read_summary(READER, PROJECT, 4)
    assert (items.page.after, item.item.reference.id, summary.status, recorder.calls) == (
        ITEM,
        ITEM,
        "FAILED",
        [
            ("items", "success", None, 125.0),
            ("item", "success", None, 125.0),
            ("summary", "success", None, 125.0),
        ],
    )


@pytest.mark.parametrize("broken", [False, True])
@pytest.mark.parametrize(
    "fault,code",
    [
        ("version", "CONFLICT"),
        ("invalid", "INVALID_RESPONSE"),
        ("timeout", "UNAVAILABLE"),
        ("cancel", "CancelledError"),
    ],
)
async def test_HTTP_성공_뒤_검증_실패와_취소도_그대로_보고합니다(
    broken: bool, fault: str, code: str
) -> None:
    cancellation = asyncio.CancelledError("request cancelled")

    def respond(request: httpx.Request) -> httpx.Response:
        if fault == "timeout":
            raise httpx.ReadTimeout("private error detail", request=request)
        if fault == "cancel":
            raise cancellation
        payload = fixture("items")
        if fault == "version":
            payload["data"]["approvalVersion"] = 5
        else:
            del payload["data"]["items"]
        return httpx.Response(200, json=payload)

    recorder = Recorder(broken)
    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(respond)
    ) as client:
        reader = MeasuredProjectKnowledge(
            HttpProjectKnowledge(client, "internal-test"),
            recorder,
            monotonic=count(0, 0.125).__next__,
        )
        with pytest.raises((KnowledgeReadError, asyncio.CancelledError)) as caught:
            await reader.read_items(READER, KnowledgeItemsReadDto(PROJECT, 4, PAGE))
    actual = (
        caught.value.code
        if isinstance(caught.value, KnowledgeReadError)
        else type(caught.value).__name__
    )
    assert (
        actual,
        recorder.calls,
        caught.value is cancellation if fault == "cancel" else True,
    ) == (
        code,
        [("items", "cancelled" if fault == "cancel" else "failure", code, 125.0)],
        True,
    )


async def test_지표에도_충돌_분류와_소요_시간을_남깁니다() -> None:
    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader])
    payload = fixture("items")
    payload["data"]["approvalVersion"] = 5
    try:
        async with httpx.AsyncClient(
            base_url="https://server",
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)),
        ) as client:
            measured = MeasuredProjectKnowledge(
                HttpProjectKnowledge(client, "internal-test"),
                KnowledgeReadObserver(provider.get_meter("test")),
                monotonic=count(0, 0.125).__next__,
            )
            with pytest.raises(KnowledgeReadError):
                await measured.read_items(READER, KnowledgeItemsReadDto(PROJECT, 4, PAGE))
        data = reader.get_metrics_data()
        values = [
            (
                dict(point.attributes or {}),
                point.value if isinstance(point, NumberDataPoint) else point.sum,
            )
            for resource in (data.resource_metrics if data else ())
            for scope in resource.scope_metrics
            for metric in scope.metrics
            if isinstance(metric.data, (Sum, Histogram))
            for point in metric.data.data_points
        ]
        attributes = {"operation": "items", "outcome": "failure", "error_type": "CONFLICT"}
        assert values == [(attributes, 1), (attributes, 125.0)]
    finally:
        provider.shutdown()


@pytest.mark.parametrize("operation", ["items", "item", "summary"])
@pytest.mark.parametrize(
    "status,body,code",
    [
        (200, b"Service Unavailable", "INVALID_RESPONSE"),
        (500, b"<html>upstream error</html>", "UNAVAILABLE"),
        (502, b"", "UNAVAILABLE"),
        (503, b"Service Unavailable", "UNAVAILABLE"),
        (504, b'{"error":{"code":"OTHER_ERROR"}}', "UNAVAILABLE"),
    ],
)
async def test_세_조회가_HTTP_장애_본문과_무관하게_실패를_한번_보고합니다(
    operation: str, status: int, body: bytes, code: str
) -> None:
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(status, content=body)

    recorder = Recorder()
    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(respond)
    ) as client:
        reader = MeasuredProjectKnowledge(
            HttpProjectKnowledge(client, "internal-test"),
            recorder,
            monotonic=count(0, 0.125).__next__,
        )
        with pytest.raises(KnowledgeReadError) as caught:
            if operation == "items":
                await reader.read_items(READER, KnowledgeItemsReadDto(PROJECT, None, PAGE))
            elif operation == "item":
                await reader.read_item(
                    READER, KnowledgeItemReadDto(PROJECT, ITEM, None, PAGE, PAGE)
                )
            else:
                await reader.read_summary(READER, PROJECT)
    assert (caught.value.code, len(calls), recorder.calls) == (
        code,
        1,
        [(operation, "failure", code, 125.0)],
    )

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

app = FastAPI()
forwarded_puts = 0
injected_failures = 0


@app.get("/__proxy/state")
async def state() -> dict[str, int]:
    return {"forwardedPuts": forwarded_puts, "injectedFailures": injected_failures}


@app.api_route("/{path:path}", methods=["GET", "PUT"])
async def forward(path: str, request: Request) -> Response:
    global forwarded_puts, injected_failures
    async with httpx.AsyncClient(base_url="http://127.0.0.1:18080") as client:
        upstream = await client.request(
            request.method,
            f"/{path}",
            params=request.query_params,
            content=await request.body(),
            headers={
                name: value
                for name, value in request.headers.items()
                if name.lower() in {"content-type", "x-internal-token"}
            },
        )
    if request.method == "PUT":
        forwarded_puts += 1
        if injected_failures == 0 and upstream.status_code < 500:
            injected_failures += 1
            return JSONResponse(
                status_code=503,
                content={
                    "success": False,
                    "data": None,
                    "error": {
                        "code": "E2E_RESPONSE_LOST",
                        "message": "upstream commit 뒤 응답 유실을 재현합니다",
                        "details": None,
                    },
                },
            )
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type"),
    )

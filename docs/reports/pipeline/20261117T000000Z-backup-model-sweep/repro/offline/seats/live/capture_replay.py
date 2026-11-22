"""재생 실행의 모든 모델 호출(요청 본문·응답 본문)을 jsonl 로 남깁니다. 재생은 과금 없음, 녹음 모드면 빠진 호출만 과금.

usage (워크트리에서): CAPTURE_OUT=... uv run python capture_replay.py run <def> --mode replay ...
"""
import sys, os, json, runpy
sys.path.insert(0, os.getcwd())
from benchmarks.cassette import transport as T
OUT = os.environ["CAPTURE_OUT"]
orig = T._ReplayTransport.handle_async_request
async def handle(self, request):
    resp = await orig(self, request)
    with open(OUT, "a") as f:
        f.write(json.dumps({"path": request.url.path, "req": request.content.decode(), "resp": resp.content.decode(errors="replace")}, ensure_ascii=False) + "\n")
    return resp
T._ReplayTransport.handle_async_request = handle
orig_g = T._GatewayTransport.handle_async_request
async def handle_g(self, request):
    resp = await orig_g(self, request)
    with open(OUT, "a") as f:
        f.write(json.dumps({"path": request.url.path, "req": request.content.decode(), "resp": resp.content.decode(errors="replace"), "paid": True}, ensure_ascii=False) + "\n")
    return resp
T._GatewayTransport.handle_async_request = handle_g
sys.argv = ["benchmarks", *sys.argv[1:]]
runpy.run_module("benchmarks", run_name="__main__")

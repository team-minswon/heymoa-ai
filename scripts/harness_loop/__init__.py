"""하네스 바깥 루프 — Linear Todo 큐를 무인으로 소진하는 드라이버입니다.

실행: `uv run python -m scripts.harness_loop work` (무인, 큐→PR)
      `uv run python -m scripts.harness_loop land` (merge flow — 리뷰 통과 PR 자동, 하네스 PR만 사람 확인)
설계: docs/issues/APP-151-self-improving-harness-loop/spec.md
"""

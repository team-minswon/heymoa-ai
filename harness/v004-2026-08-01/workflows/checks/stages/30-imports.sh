#!/usr/bin/env bash
# wf:desc 레이어 의존 방향
# wf:on_fail 90-report
source "$WF_LIB"
uv run lint-imports --cache-dir .cache/import-linter

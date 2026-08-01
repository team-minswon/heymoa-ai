#!/usr/bin/env bash
# wf:desc 린트
# wf:on_fail 90-report
source "$WF_LIB"
uv run ruff check .

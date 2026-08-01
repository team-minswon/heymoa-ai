#!/usr/bin/env bash
# wf:desc 타입 (strict)
# wf:on_fail 90-report
source "$WF_LIB"
uv run mypy

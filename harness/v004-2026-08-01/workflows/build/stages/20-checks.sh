#!/usr/bin/env bash
# wf:desc 검사 넷
# wf:on_ok end
source "$WF_LIB"
uv run ruff check . &&
  uv run ruff format --check . &&
  uv run mypy &&
  uv run lint-imports --cache-dir .cache/import-linter &&
  uv run pytest -q

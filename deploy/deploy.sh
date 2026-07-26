#!/usr/bin/env bash
# EC2 heymoa-ai에서 도는 배포 스크립트입니다. CD가 SSM으로 이걸 부르고, 사람이 직접 돌려도 됩니다.
# 시크릿은 만지지 않습니다 — 앱이 기동할 때 Secrets Manager에서 직접 읽습니다.
set -Eeuo pipefail

readonly SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
readonly PROJECT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
readonly COMPOSE_FILE="${SCRIPT_DIR}/compose.yml"
readonly BRANCH="${DEPLOY_BRANCH:-dev}"

compose() { docker compose -f "${COMPOSE_FILE}" "$@"; }

for command_name in git docker; do
    if ! command -v "${command_name}" >/dev/null 2>&1; then
        echo "필요한 명령이 없습니다: ${command_name}" >&2
        exit 1
    fi
done

cd "${PROJECT_DIR}"

echo "== 코드를 받습니다 (${BRANCH})"
git fetch --prune origin "${BRANCH}"
git checkout "${BRANCH}"
git reset --hard "origin/${BRANCH}"
echo "   $(git rev-parse --short HEAD) $(git log -1 --format=%s)"

echo "== 이미지를 만듭니다"
# 빌드가 실패하면 여기서 멈춥니다. 기존 컨테이너는 계속 돕니다.
compose build app

echo "== 마이그레이션"
# `Dockerfile`의 CMD가 아니라 여기서 돌립니다. 인스턴스가 늘면 동시에 돌아 서로를 밟습니다.
compose run --rm --no-deps app alembic upgrade head

echo "== 컨테이너를 교체합니다"
compose up -d app

echo "== 헬스체크"
for attempt in $(seq 1 30); do
    if curl --fail --silent --max-time 3 http://127.0.0.1:8000/health >/dev/null; then
        echo "   정상 (${attempt}회째)"
        compose ps app
        exit 0
    fi
    sleep 2
done

echo "헬스체크가 60초 안에 통과하지 못했습니다. 최근 로그입니다." >&2
compose logs --tail 50 app >&2
exit 1

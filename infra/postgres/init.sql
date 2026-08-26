-- 새로 만든 DB에 확장 둘을 미리 답니다.
-- `CREATE EXTENSION`은 superuser가 필요한데, 관리형 Postgres에서는 앱 롤이 그 권한을
-- 안 갖는 경우가 있습니다. 로컬에서 그것을 못 밟으면 배포에서 처음 밟습니다.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

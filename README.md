# FastAPI Backend

## Features

- FastAPI project structure tree
- user module
  - id, username, **email**, **password**, role, is_active, created_at, updated_at
- admin dashboard => sqladmin
- authentication => JWT
- db migration => alembic
- CORS middleware

## Structured Tree

```sh
├── alembic     # 데이터베이스 마이그레이션 관리
├── alembic.ini
├── app
│   ├── api
│   │   ├── endpoints   # 각 기능(사용자, 제품, 결제)에 대한 모듈이 포함되어 있습니다.
│   │   │   ├── __init__.py
│   │   │   └── user
│   │   │       ├── auth.py
│   │   │       ├── functions.py
│   │   │       ├── __init__.py
│   │   │       └── user.py
│   │   ├── __init__.py
│   │   └── routers     # 각 라우터가 기능에 해당하는 FastAPI 라우터를 포함합니다.
│   │       ├── api.py
│   │       ├── __init__.py
│   │       └── user.py
│   ├── core    # 데이터베이스 관리, 종속성 등과 같은 핵심 기능을 포함합니다.
│   │   ├── database.py
│   │   ├── dependencies.py
│   │   ├── __init__.py
│   │   └── settings.py
│   ├── __init__.py
│   ├── main.py     # FastAPI 앱을 초기화하고 다양한 구성 요소를 결합합니다.
│   ├── models      # 사용자, 제품, 결제 등을 위한 데이터베이스 모델을 정의하는 모듈을 포함합니다.
│   │   ├── admin.py
│   │   ├── common.py
│   │   ├── __init__.py
│   │   └── user.py
│   ├── schemas   # 데이터 검증을 위한 Pydantic 모델
│   │   ├── __init__.py
│   │   └── user.py
│   └── utils       # 다양한 기능에 걸쳐 사용되는 유틸리티 기능을 포함할 수 있습니다.
├── project.toml # 프로젝트 종속성 목록.
```

**app/api/endpoints/**: 각 기능(사용자, 제품, 결제)에 대한 모듈을 포함합니다.

**app/api/routers/**: 각 라우터가 기능에 해당하는 FastAPI 라우터를 포함합니다.

**app/models/**: 사용자, 제품, 결제 등에 대한 데이터베이스 모델을 정의하는 모듈이 포함되어 있습니다.

**app/core/**: 데이터베이스 관리, 종속성 등과 같은 핵심 기능이 포함되어 있습니다.

**app/utils/**: 다양한 기능에 걸쳐 사용되는 유틸리티 기능을 포함할 수 있습니다.

**app/main.py**: FastAPI 앱을 초기화하고 다양한 구성 요소를 통합합니다.

**tests/**: 테스트 케이스를 보관합니다.

**alembic/**: 데이터베이스 마이그레이션을 관리합니다.

**docs/**: 문서 파일을 보관합니다.

**scripts/**: 유틸리티 스크립트가 포함되어 있습니다.

**requirements.txt**: 프로젝트 종속성을 나열합니다.

## 프로젝트 시작하기

# Setup

```bash
git clone https://github.com/MeMindLab/backend.git
cd backend
```

종속성을 설치하고 활성화할 가상 환경을 만듭니다.:

```sh
poetry install
poetry shell
```

### Requirements

- ![docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
- ![docker-compose](https://img.shields.io/badge/Docker_Compose-000000?logo=docsdotrs&logoColor=white)

### Step 0. 환경변수 설정

`.env.example`을 복사해 `.env`를 만들고 값을 채웁니다. `.env`가 없으면 서버가 시작되지 않습니다.

```bash
cp .env.example .env
```

- DB는 기본값 그대로 두면 docker-compose의 로컬 Postgres(`memind-postgres`)에 연결됩니다.
- 리포트·그림일기 기능은 `app/prompt/keyword.yaml`, `app/prompt/image.yaml` 프롬프트 파일이 필요합니다. 이 파일들은 git에 포함되어 있지 않으므로 별도로 받아 `app/prompt/`에 넣어 주세요.

### Step 1. 서버 실행

```bash
docker-compose up -d
```

> 로컬에서 이미 5432 포트를 쓰는 Postgres가 있으면 `memind-postgres` 컨테이너가 뜨지 않습니다. 기존 Postgres를 멈추거나 `docker-compose.yml`의 포트를 바꿔 주세요.

### Step 2. DB 테이블 생성

```bash
make migration_init
```

### 도커 쉘 들어가기

```bash
docker-compose exec -it fastapi /bin/bash
poetry shell
```

### 테스트 실행하기

테스트는 로컬 Postgres의 별도 DB `memind_test`를 씁니다. OpenAI 키와 비공개 프롬프트 파일(`keyword.yaml`, `image.yaml`)은 필요 없습니다.

```bash
# 테스트 DB 생성 (처음 한 번)
docker-compose exec memind-postgres psql -U dev -c "CREATE DATABASE memind_test;"

# 실행
poetry run pytest -q
```

- 테스트는 실행할 때마다 `memind_test`의 테이블을 지우고 다시 만듭니다. 개발 DB(`dev`)는 건드리지 않습니다.
- 테스트를 여러 개 동시에 실행하지 마세요. 같은 테스트 DB를 쓰기 때문에 서로의 데이터를 지웁니다.

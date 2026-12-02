.DEFAULT_GOAL := help

APP_VERSION ?= dev
GIT_SHA ?= $(shell git rev-parse --short=10 HEAD 2>/dev/null || echo unknown)

# ====================================================================================
# HELPERS
# ====================================================================================

.PHONY: help
help:
	@echo "Usage: make [target]"
	@echo ""
	@echo "Targets:"
	@echo "  up              - Start all services in detached mode"
	@echo "  up.malware      - Start services with malware profile (includes clamav)"
	@echo "  down            - Stop and remove all services"
	@echo "  build           - Build or rebuild services"
	@echo "  dist.bake       - Build production images for the host platform via docker buildx bake"
	@echo "  portal          - Build the static portal site"
	@echo "  logs            - Follow logs for all services"
	@echo "  reload.celery   - Restart Celery workers (celery_worker, video_worker)"
	@echo "  core.sh         - Attach a shell to the core container"
	@echo "  back.sh         - Attach a shell to the backend container"
	@echo "  front.sh        - Attach a shell to the frontend container"
	@echo "  portal.sh       - Attach a shell to the portal container"
	@echo "  mcp.sh          - Attach a shell to the mcp_server container"
	@echo "  clean           - Remove migrations, .pyc files, and database"
	@echo "  test            - Run backend tests with pytest"
	@echo "  test.bdd        - Run backend BDD tests with pytest"
	@echo "  test.front      - Run frontend linter and whitelisted tests"
	@echo "  lint.front      - Run frontend linter with eslint"
	@echo "  test.core       - Run core service tests with go test"
	@echo "  test.mcp        - Run mcp server tests with unittest"
	@echo "  lint.mcp        - Run mcp server static type checks with mypy"
	@echo "  test.portal     - Run portal unit tests with vitest"
	@echo "  test.e2e        - Run Playwright end-to-end tests"
	@echo "  lint.portal     - Run portal linter with eslint"
	@echo "  lint.type       - Run Python static type checks with mypy (optional: TARGET=...)"
	@echo "  lint.docs       - Validate feature docs template sections"
	@echo "  migrate         - Run database migrations"
	@echo "  superuser       - Create a superuser"
	@echo "  compile.po      - Compile translation catalogs (.po -> .mo)"
	@echo "  api.schema      - Generate OpenAPI schema at backend/docs/api/openapi.yaml"
	@echo "  api.schema.validate - Validate generated OpenAPI schema"


# ====================================================================================
# DOCKER COMMANDS
# ====================================================================================

.PHONY: up
up:
	COMPOSE_PROJECT_NAME=coneshare docker-compose up -d
	@COMPOSE_PROJECT_NAME=coneshare docker-compose exec -T backend python compile_po.py 2>/dev/null || true

.PHONY: up.malware
up.malware:
	COMPOSE_PROJECT_NAME=coneshare docker-compose --profile malware up -d
	@COMPOSE_PROJECT_NAME=coneshare docker-compose exec -T backend python compile_po.py 2>/dev/null || true

.PHONY: compile.po
compile.po:
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec -T backend python compile_po.py

.PHONY: down
down:
	docker-compose down

.PHONY: build
build:
	docker-compose build

.PHONY: dist
dist:
	@echo "--> Building core service image..."
	docker build -t coneshare-core:latest -f core/Dockerfile ./core
	@echo "--> Building frontend assets image..."
	docker build \
		--build-arg VITE_APP_VERSION=$(APP_VERSION) \
		--build-arg VITE_GIT_SHA=$(GIT_SHA) \
		-t coneshare-frontend:latest -f frontend/Dockerfile ./frontend
	@echo "--> Building remote MCP server image..."
	docker build -t coneshare-mcp:latest -f mcp-server/Dockerfile ./mcp-server
	@echo "--> Building final coneshare image..."
	docker build -t coneshare:latest -f backend/Dockerfile ./backend

.PHONY: dist.bake
dist.bake:
	@echo "--> Building production images via docker buildx bake (host platform)..."
	APP_VERSION=$(APP_VERSION) GIT_SHA=$(GIT_SHA) docker buildx bake \
		--file docker-bake.hcl \
		--set coneshare.platform= \
		--set mcp.platform= \
		--load \
		publish

.PHONY: logs
logs:
	docker-compose logs -f

.PHONY: reload.celery
reload.celery:
	@echo "Reloading Celery workers..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose restart celery_worker video_worker

.PHONY: core.sh
core.sh:
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec core sh

.PHONY: back.sh
back.sh:
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend bash

.PHONY: front.sh
front.sh:
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec frontend sh

.PHONY: portal.sh
portal.sh:
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec portal sh

.PHONY: mcp.sh
mcp.sh:
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec mcp_server sh


# ====================================================================================
# DEVELOPMENT COMMANDS
# ====================================================================================

.PHONY: clean
clean:
	@echo "Cleaning Python cache, migrations, and database..."
	find . -type f -name "*.py[co]" -delete
	find . -type d -name "__pycache__" -exec rm -rf {} +
	find ./backend -path "*/migrations/*.py" -not -name "__init__.py" -delete
	rm -f backend/db.sqlite3

.PHONY: test
test:
	@echo "Running Python static type checks with mypy..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend mypy
	@echo "Running backend tests..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend pytest

.PHONY: test.bdd
test.bdd:
	@echo "Running backend BDD tests..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend pytest bdd/

.PHONY: lint.front
lint.front:
	@echo "Running frontend linter..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec frontend npm run lint

.PHONY: test.front
test.front:
	@echo "Running frontend linter..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec frontend npm run lint
	@echo "Running frontend tests..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec frontend npm run test:whitelist

.PHONY: test.core
test.core:
	@echo "Running core service Go tests..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec core go test ./...

.PHONY: test.mcp
test.mcp:
	@echo "Running MCP server static type checks with mypy..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec -T mcp_server mypy
	@echo "Running MCP server tests..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec -T mcp_server python -m unittest discover -s tests

.PHONY: lint.mcp
lint.mcp:
	@echo "Running MCP server static type checks with mypy..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec -T mcp_server mypy

.PHONY: test.portal
test.portal:
	@echo "Running portal unit tests..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec portal npm run test:run

.PHONY: test.e2e
test.e2e:
	@echo "Running Playwright E2E tests..."
	cd e2e && npx playwright test

.PHONY: lint.portal
lint.portal:
	@echo "Running portal linter..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec portal npm run lint

.PHONY: lint.docs
lint.docs:
	@echo "Running feature docs checks..."
	./scripts/check-feature-docs.sh

.PHONY: lint.type
lint.type:
	@echo "Running Python static type checks with mypy..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend mypy $${TARGET:-$${MODULE:-}}

.PHONY: portal
portal:
	@echo "Building static portal site..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec portal npm run build

.PHONY: migrate
migrate:
	@echo "Running database migrations..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend python manage.py migrate

.PHONY: superuser
superuser:
	@echo "Creating a superuser..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend python manage.py createsuperuser

.PHONY: api.schema
api.schema:
	@echo "Generating OpenAPI schema..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend python manage.py spectacular --file /app/docs/api/openapi.yaml

.PHONY: api.schema.validate
api.schema.validate: api.schema
	@echo "Validating OpenAPI schema..."
	COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend python -m openapi_spec_validator /app/docs/api/openapi.yaml

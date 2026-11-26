.PHONY: up down test lint
up:    ; docker compose up -d --build
down:  ; docker compose down
test:  ; cd backend && pytest
lint:  ; cd backend && ruff check . && mypy src

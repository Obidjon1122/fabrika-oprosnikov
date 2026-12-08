# Фабрика опросников — команды для локального запуска (macOS / Linux).
# Windows: см. README (те же команды вручную) или Docker.

PY ?= python3
VENV = backend/.venv
PORT ?= 8010

.PHONY: setup run dev dev-api dev-web test e2e screenshots snapshot reset docker

setup:            ## зависимости backend + frontend + браузер для e2e
	$(PY) -m venv $(VENV)
	$(VENV)/bin/pip install -q -r backend/requirements-dev.txt
	cd frontend && npm ci --no-audit --no-fund
	cd frontend && npx playwright install chromium

run:              ## собрать frontend и запустить всё на http://127.0.0.1:$(PORT)
	cd frontend && npm run build
	cd backend && .venv/bin/uvicorn app.main:app --port $(PORT)

dev:              ## режим разработки: API с перезагрузкой + Vite на :5173
	$(MAKE) -j2 dev-api dev-web
dev-api:
	cd backend && .venv/bin/uvicorn app.main:app --port $(PORT) --reload
dev-web:
	cd frontend && npm run dev

test:             ## unit-тесты backend
	cd backend && .venv/bin/python -m pytest -q

e2e:              ## e2e smoke (Playwright; поднимает свой сервер на :8011 с пустой базой)
	cd frontend && npm run e2e

screenshots:      ## пересоздать docs/screenshots (живые данные)
	cd frontend && npm run screenshots

snapshot:         ## обновить офлайн-снимок реальных данных
	cd backend && .venv/bin/python -m scripts.make_snapshot --materials 6

reset:            ## удалить базу (темы, опросники, правки, игры, адаптация)
	rm -f backend/data/quiz.db backend/data/quiz.db-wal backend/data/quiz.db-shm

docker:           ## собрать и запустить в Docker на http://127.0.0.1:8010
	docker compose up --build

SHELL := /bin/bash

.PHONY: test lint check build integration ci agents benchmark docs governance coverage appimage android-apk

test:
	cd panel && uv run --locked python manage.py test saves --verbosity=2

lint:
	uv run --locked --project panel ruff check --config ruff.toml panel scripts
	bash -n scripts/*.sh

check:
	cd panel && SECRET_KEY="ci-test-secret-key-with-at-least-fifty-characters-0123456789" DEBUG=False ALLOWED_HOSTS="localhost,127.0.0.1" CSRF_TRUSTED_ORIGINS="http://localhost:8000" SESSION_COOKIE_SECURE=False CSRF_COOKIE_SECURE=False uv run --locked python manage.py makemigrations --check --dry-run
	cd panel && uv run --locked python -m compileall -q config saves
	cd panel && SECRET_KEY="ci-test-secret-key-with-at-least-fifty-characters-0123456789" DEBUG=False ALLOWED_HOSTS="localhost,127.0.0.1" CSRF_TRUSTED_ORIGINS="http://localhost:8000" SESSION_COOKIE_SECURE=False CSRF_COOKIE_SECURE=False uv run --locked python manage.py check --deploy
	cd panel && SECRET_KEY="ci-test-secret-key-with-at-least-fifty-characters-0123456789" DEBUG=False ALLOWED_HOSTS="localhost,127.0.0.1" CSRF_TRUSTED_ORIGINS="http://localhost:8000" SESSION_COOKIE_SECURE=False CSRF_COOKIE_SECURE=False uv run --locked python manage.py check_memcard_deploy --fail-on-critical

build:
	docker build -t memcard-panel:local ./panel

integration:
	uv run --locked --project panel python scripts/test-docker-integration.py

agents:
	python3 scripts/agents-release.py

benchmark:
	python3 scripts/benchmark-scan.py
	python3 scripts/benchmark-sqlite.py

docs:
	python3 scripts/check-docs.py

governance:
	python3 scripts/governance-check.py

coverage:
	cd panel && uv run --locked coverage erase
	cd panel && SECRET_KEY="ci-test-secret-key-with-at-least-fifty-characters-0123456789" DEBUG=False ALLOWED_HOSTS="localhost,127.0.0.1" CSRF_TRUSTED_ORIGINS="http://localhost:8000" SESSION_COOKIE_SECURE=False CSRF_COOKIE_SECURE=False uv run --locked coverage run --source=saves manage.py test saves --verbosity=1
	cd panel && uv run --locked coverage report --skip-covered
	cd panel && uv run --locked coverage html -d htmlcov
	cd panel && uv run --locked coverage xml -o coverage.xml
	python3 scripts/check-coverage.py

appimage:
	bash appimage/build.sh

android-apk:
	bash scripts/build-android-apk.sh

ci: lint check test build integration

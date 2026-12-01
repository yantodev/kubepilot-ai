.PHONY: install test lint run
install:
	python -m pip install -e ".[dev]"
test:
	pytest -q
lint:
	ruff check .
run:
	uvicorn kubepilot.main:app --app-dir app --reload

.PHONY: help install demo test lint format typecheck check eval

help:
	@grep -E '^[a-z]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

install:  ## Install billsniff and the development tools
	uv sync

demo:  ## Reconcile the sample event, without an AI model
	uv run billsniff demo

test:  ## Run the tests, without an AI model
	uv run pytest -m "not requires_model"

lint:  ## Check formatting and style
	uv run ruff format --check .
	uv run ruff check .

format:  ## Fix formatting and style
	uv run ruff format .
	uv run ruff check --fix .

typecheck:  ## Check types
	uv run mypy

check: lint typecheck test  ## Run everything CI runs

eval:  ## Score every evaluation case. Needs Ollama
	uv run python -m eval

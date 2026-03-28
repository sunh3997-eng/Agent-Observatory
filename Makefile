.DEFAULT_GOAL := help

.PHONY: help install dev-backend dev-dashboard dev docker-up docker-down docker-logs \
        sdk-install test lint clean

# ─── Colors ───────────────────────────────────────────────────────────────────
CYAN  := \033[0;36m
RESET := \033[0m

# ─── Targets ──────────────────────────────────────────────────────────────────

help: ## List all available targets with descriptions
	@printf "\n$(CYAN)Agent Observatory$(RESET) — available targets:\n\n"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  $(CYAN)%-18s$(RESET) %s\n", $$1, $$2}'
	@printf "\n"

install: sdk-install ## Install SDK, backend deps, and dashboard deps
	@echo "Installing backend dependencies..."
	pip install -r backend/requirements.txt
	@echo "Installing dashboard dependencies..."
	cd dashboard && npm install
	@echo "All dependencies installed."

sdk-install: ## Install the Python SDK with LangChain extras (editable)
	pip install -e "sdk/python[langchain]"

dev-backend: ## Run the FastAPI backend with uvicorn in reload mode
	uvicorn backend.main:app \
		--host 0.0.0.0 \
		--port 8000 \
		--reload \
		--log-level info

dev-dashboard: ## Run the Vite development server for the dashboard
	cd dashboard && npm run dev

dev: ## Run backend and dashboard concurrently (Ctrl-C stops both)
	@echo "Starting backend and dashboard in parallel. Press Ctrl-C to stop."
	@trap 'kill 0' INT; \
		$(MAKE) dev-backend & \
		$(MAKE) dev-dashboard & \
		wait

docker-up: ## Build images and start all services in detached mode
	docker compose up -d --build
	@echo "Services started. Dashboard: http://localhost:3000  API: http://localhost:8000"

docker-down: ## Stop and remove all containers
	docker compose down

docker-logs: ## Follow logs for all Docker Compose services
	docker compose logs -f

test: ## Run the pytest test suite for the backend
	pytest backend/ -v --tb=short

lint: ## Run ruff linter over backend/ and sdk/
	ruff check backend/ sdk/

clean: ## Remove compiled Python artifacts, node_modules, and build output
	@echo "Cleaning Python artifacts..."
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".ruff_cache" -exec rm -rf {} + 2>/dev/null || true
	@echo "Cleaning dashboard artifacts..."
	rm -rf dashboard/node_modules dashboard/dist dashboard/.vite
	@echo "Clean complete."

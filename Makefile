# Convenience targets. On Windows without make, run the commands directly.
.PHONY: up down logs test smoke migrate backup

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f api worker

test:
	docker compose run --rm api pytest

smoke:
	docker compose exec api python -m scripts.smoke

migrate:
	docker compose run --rm api alembic upgrade head

backup:
	mkdir -p backups
	docker compose exec -T postgres pg_dump -U invoices -d invoices -Fc > backups/invoices-$(shell date +%Y%m%d-%H%M%S).dump

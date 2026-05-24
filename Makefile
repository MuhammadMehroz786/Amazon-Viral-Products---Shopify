.PHONY: install run test deploy backup-db

install:
	python -m venv .venv && .venv/bin/pip install -r requirements.txt

run:
	.venv/bin/uvicorn app:app --host 127.0.0.1 --port $${PORT:-8090} --reload

test:
	.venv/bin/pytest -q

backup-db:
	mkdir -p data/backups && cp data/data.db data/backups/data-$$(date +%Y%m%d).db

deploy:
	git pull && .venv/bin/pip install -r requirements.txt && sudo systemctl restart amazon-shopify-automation

.PHONY: install run seed test lint check docker verify clean

PYTHON ?= python

install:  ## Install runtime + development dependencies
	$(PYTHON) -m pip install -r requirements-dev.txt

run:  ## Start the dev server on http://127.0.0.1:5000
	$(PYTHON) run.py

seed:  ## Fill an empty database with fake demo data
	$(PYTHON) seed_demo.py

test:  ## Run the test suite with coverage
	$(PYTHON) -m pytest --cov --cov-report=term-missing

lint:  ## Static analysis (ruff)
	$(PYTHON) -m ruff check .

check: lint test  ## Everything CI runs, locally

verify:  ## Check ledger integrity of the local database
	flask --app cryptobank verify-chain

docker:  ## Build the container image
	docker build -t cryptobank .

clean:  ## Remove caches and coverage output
	rm -rf .pytest_cache .ruff_cache .coverage coverage.xml htmlcov

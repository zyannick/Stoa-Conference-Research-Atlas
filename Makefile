PYTHON ?= python3
PYTHONPATH := src
EMBEDDING_MODEL ?= BAAI/bge-small-en-v1.5

.PHONY: help serve build build-tfidf build-neural enrich-cvpr refresh stats test lint typecheck clean

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

serve: ## Start the local web explorer (http://127.0.0.1:8766)
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m conference_atlas serve --open

build: ## Rebuild data/atlas.db offline (fast zero-dependency hash layout)
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m conference_atlas build --offline --layout hash

build-tfidf: ## Rebuild offline with CPU TF-IDF + SVD + UMAP + semantic k-NN
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m conference_atlas build --offline --layout tfidf-umap

build-neural: ## Rebuild offline with SentenceTransformers + UMAP + semantic k-NN
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m conference_atlas build --offline --layout neural-umap --embedding-model $(EMBEDDING_MODEL)

enrich-cvpr: ## Fetch and cache CVPR 2026 abstracts (arXiv + CVF HTML)
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m conference_atlas enrich-cvpr

refresh: ## Fetch fresh upstream feeds and rebuild data/atlas.db
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m conference_atlas build --online

stats: ## Print database counts and area breakdown
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m conference_atlas stats

test: ## Run the full unit and integration test suite
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m unittest discover -s tests -v

lint: ## Run ruff linter and formatting check
	ruff check src tests
	ruff format --check src tests

typecheck: ## Run strict mypy typechecking
	mypy src

clean: ## Remove generated caches and staging artifacts
	rm -rf .pytest_cache .mypy_cache .ruff_cache build dist *.egg-info
	find src tests -type d -name __pycache__ -exec rm -rf {} +
	rm -f data/*.part*

# Environnement de développement local (SQLite + données de démo)
PYTHON ?= python3
VENV   := venv
PY     := $(VENV)/bin/python
PORT   ?= 8000

.PHONY: install demo run check migrations test clean-db

$(PY):
	$(PYTHON) -m venv $(VENV)

install: $(PY) ## Crée le venv et installe les dépendances de dev
	PIP_USER=0 $(PY) -m pip install --upgrade pip
	PIP_USER=0 $(PY) -m pip install -r requirements-dev.txt

demo: ## (Ré)initialise db.sqlite3 avec des fausses données
	$(PY) manage.py migrate
	$(PY) manage.py seed_demo --flush

run: ## Lance le serveur de dev sur http://127.0.0.1:$(PORT)
	$(PY) manage.py runserver $(PORT)

check: ## Vérifications Django + migrations manquantes
	$(PY) manage.py check
	$(PY) manage.py makemigrations --check --dry-run

test:
	$(PY) manage.py test

clean-db:
	rm -f db.sqlite3

#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/home/razag/bookstore"
VENV_DIR="/home/razag/.virtualenvs/bookstore"

cd "$PROJECT_DIR"

# Atualiza somente a branch principal.
test "$(git branch --show-current)" = "main"
git pull --ff-only origin main

# Sincroniza as dependências de produção.
POETRY_VIRTUALENVS_CREATE=false "$VENV_DIR/bin/poetry" install --only main --no-root

# Atualiza o banco de dados e os arquivos estáticos.
"$VENV_DIR/bin/python" manage.py migrate --noinput
"$VENV_DIR/bin/python" manage.py collectstatic --noinput

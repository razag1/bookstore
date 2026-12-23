#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/home/razag/bookstore"
VENV_DIR="/home/razag/.virtualenvs/bookstore"

# O WSGI não executa a ativação do virtualenv do console.
export VIRTUAL_ENV="$VENV_DIR"
export GIT_TERMINAL_PROMPT=0

echo "bookstore: branch" >&2
cd "$PROJECT_DIR"

# Atualiza somente a branch principal.
test "$(/usr/bin/git branch --show-current)" = "main"
echo "bookstore: git_pull" >&2
/usr/bin/git pull --ff-only origin main

# Sincroniza as dependências de produção.
echo "bookstore: poetry" >&2
POETRY_VIRTUALENVS_CREATE=false "$VENV_DIR/bin/poetry" install --only main --no-root --no-interaction

# Atualiza o banco de dados e os arquivos estáticos.
echo "bookstore: migrate" >&2
"$VENV_DIR/bin/python" manage.py migrate --noinput
echo "bookstore: collectstatic" >&2
"$VENV_DIR/bin/python" manage.py collectstatic --noinput

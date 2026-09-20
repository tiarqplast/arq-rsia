#!/usr/bin/env bash
set -euo pipefail

# Ambiente separado: nunca altera as bibliotecas do serviço da API.
BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
VENV_TESTE="$BASE_DIR/.venv-test"
if [ ! -x "$VENV_TESTE/bin/python" ]; then
  python3 -m venv "$VENV_TESTE"
  "$VENV_TESTE/bin/python" -m pip install -r "$BASE_DIR/requirements-dev.txt"
fi
cd "$BASE_DIR/.."
PYTHON_DOTENV_DISABLED=1 "$VENV_TESTE/bin/python" -m pytest backend/tests "$@"

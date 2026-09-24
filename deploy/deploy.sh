#!/usr/bin/env bash
# Publica em PRODUÇÃO o que estiver em origin/main.
#
# Uso (no servidor, como root):  sudo /home/administrator/arq-rsia/deploy/deploy.sh [--migracoes-aplicadas]
#
# Fluxo esperado: desenvolver e testar em /home/administrator/arq-rsia-dev
# (branch develop), levar para main e dar push; só então rodar este script.
# Para no primeiro problema, sem tocar a produção antes dos testes passarem.
set -euo pipefail

PROD=/home/administrator/arq-rsia
TESTE=/tmp/arq-rsia-deploy-teste
USUARIO=administrator

# Via sudo, o git recusa repositórios de outro dono ("dubious ownership");
# libera só as duas pastas deste script, sem mexer na config global.
git() { command git -c safe.directory="$PROD" -c safe.directory="$TESTE" "$@"; }

cd "$PROD"
if [[ -n "$(git status --porcelain)" ]]; then
  echo "ERRO: há alterações não commitadas em $PROD — a produção não deve ser editada à mão." >&2
  git status --short >&2
  exit 1
fi
if [[ "$(git rev-parse --abbrev-ref HEAD)" != "main" ]]; then
  echo "ERRO: $PROD não está na branch main." >&2
  exit 1
fi

git fetch --quiet origin
ATUAL=$(git rev-parse HEAD)
NOVO=$(git rev-parse origin/main)
if [[ "$ATUAL" == "$NOVO" ]]; then
  echo "Produção já está na versão mais recente de origin/main ($(git log --oneline -1))."
  exit 0
fi

echo "== Commits que serão publicados =="
git log --oneline "$ATUAL..$NOVO"
ALTERADOS=$(git diff --name-only "$ATUAL" "$NOVO")

if grep -qx "backend/requirements.txt" <<<"$ALTERADOS"; then
  echo "ERRO: backend/requirements.txt mudou — instale as dependências novas no Python da produção antes do deploy." >&2
  exit 1
fi
if grep -qx "backend/app/models.py" <<<"$ALTERADOS" && [[ "${1:-}" != "--migracoes-aplicadas" ]]; then
  echo "ATENÇÃO: backend/app/models.py mudou. Aplique no Postgres de produção os ALTER TABLE documentados" >&2
  echo "no README (create_all não altera tabelas existentes) e rode de novo com --migracoes-aplicadas." >&2
  exit 1
fi

echo "== Testando a nova versão numa cópia temporária =="
rm -rf "$TESTE"
git worktree add --quiet --detach "$TESTE" "$NOVO"
trap 'git -C "$PROD" worktree remove --force "$TESTE" 2>/dev/null || true' EXIT
(cd "$TESTE/backend" && "$PROD/backend/.venv/bin/python" -m pytest -q -p no:cacheprovider) || {
  echo "ERRO: testes falharam — nada foi publicado." >&2
  exit 1
}

echo "== Backup do banco de produção =="
(cd "$PROD/backend" && sudo -u "$USUARIO" "$PROD/backend/.venv/bin/python" scripts/backup_postgres.py)

echo "== Publicando =="
git merge --quiet --ff-only "$NOVO"
chown -R "$USUARIO:$USUARIO" "$PROD"
systemctl restart arq-rsia-api.service arq-rsia-site.service
sleep 3

API=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8001/docs || true)
SITE=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8090/api/vagas || true)
if [[ "$API" != "200" || "$SITE" != "200" ]]; then
  echo "ERRO: serviços não responderam após o reinício (API=$API, site=$SITE)." >&2
  echo "Para voltar à versão anterior: git -C $PROD reset --hard $ATUAL && systemctl restart arq-rsia-api arq-rsia-site" >&2
  exit 1
fi
echo "Deploy concluído: $(git log --oneline -1)"

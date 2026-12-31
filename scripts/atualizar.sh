#!/usr/bin/env bash
# Atualiza incrementalmente todas as loterias.
# Uso: ./scripts/atualizar.sh
#
# Para agendar no cron (rodar todo dia às 21h30):
#   crontab -e
#   30 21 * * * /caminho/para/aposta_certa/scripts/atualizar.sh >> /caminho/para/aposta_certa/logs/cron.log 2>&1

set -euo pipefail
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
VENV="$PROJECT_DIR/venv/bin/python"
LOG_DIR="$PROJECT_DIR/logs"
DATA_DIR="$PROJECT_DIR/data"
LOCK_FILE="$DATA_DIR/.collector.lock"

mkdir -p "$LOG_DIR" "$DATA_DIR"
cd "$PROJECT_DIR"

exec 9>"$LOCK_FILE"
if ! flock -n 9; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Coleta já em andamento." >&2
    exit 0
fi

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Iniciando atualização automática..."
# --apenas-existentes: pula loterias sem dados na base, evitando downloads
# completos inesperados no cron. Para adicionar uma nova loteria, use
# "python main.py coletar <loteria>" manualmente uma vez.
"$VENV" "$PROJECT_DIR/main.py" coletar-todas --apenas-existentes
echo "[$(date '+%Y-%m-%d %H:%M:%S')] Atualização concluída."

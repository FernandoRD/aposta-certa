#!/usr/bin/env bash
# Atualiza incrementalmente todas as loterias.
# Uso: ./scripts/atualizar.sh
#
# Para agendar no cron (rodar todo dia às 21h30):
#   crontab -e
#   30 21 * * * /caminho/para/aposta_certa/scripts/atualizar.sh >> /caminho/para/aposta_certa/logs/cron.log 2>&1

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
VENV="$PROJECT_DIR/.venv/bin/python"
LOG_DIR="$PROJECT_DIR/logs"

mkdir -p "$LOG_DIR"

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Iniciando atualização automática..."
# --apenas-existentes: pula loterias sem dados na base, evitando downloads
# completos inesperados no cron. Para adicionar uma nova loteria, use
# "python main.py coletar <loteria>" manualmente uma vez.
"$VENV" "$PROJECT_DIR/main.py" coletar-todas --apenas-existentes
echo "[$(date '+%Y-%m-%d %H:%M:%S')] Atualização concluída."

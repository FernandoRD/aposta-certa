# Deploy via systemd (Debian 13 "trixie")

Units para rodar o **Aposta Certa** como serviço no Debian 13:

| Arquivo | Função |
| --- | --- |
| `aposta-certa.service` | Dashboard Streamlit (long-running, restart automático, sobe no boot) |
| `aposta-certa-update.service` | Atualização incremental das loterias (oneshot) |
| `aposta-certa-update.timer` | Agenda a atualização todo dia às 21h30 (substitui o cron) |

## Pré-requisitos

- Projeto em `/opt/aposta_certa` com o virtualenv em `/opt/aposta_certa/venv`.
- Dependências instaladas no venv: `pip install -r requirements.txt`.

Se o projeto/usuário forem outros, ajuste `User`, `Group`, `WorkingDirectory`,
`ExecStart` e `ReadWritePaths` nas units antes de instalar.

## Instalação (units de sistema)

```bash
sudo cp deploy/aposta-certa.service \
        deploy/aposta-certa-update.service \
        deploy/aposta-certa-update.timer \
        /etc/systemd/system/

sudo systemctl daemon-reload

# Dashboard: habilita no boot e inicia agora
sudo systemctl enable --now aposta-certa.service

# Atualização automática: habilita e inicia o timer (não o .service)
sudo systemctl enable --now aposta-certa-update.timer
```

## Operação

```bash
# Status e logs do dashboard
systemctl status aposta-certa.service
journalctl -u aposta-certa.service -f

# Disparar uma atualização manual agora
sudo systemctl start aposta-certa-update.service
journalctl -u aposta-certa-update.service -e

# Ver quando o timer roda de novo
systemctl list-timers aposta-certa-update.timer
```

O dashboard fica em `http://<host>` (porta 80, bind em `0.0.0.0`). O bind na porta
privilegiada 80 como usuário não-root é permitido pela `AmbientCapabilities=CAP_NET_BIND_SERVICE`
na unit. Para restringir ao localhost, troque `--server.address 0.0.0.0` por `127.0.0.1`.

## Alternativa: units de usuário (sem sudo)

Se preferir rodar sem root, copie para `~/.config/systemd/user/`, remova as linhas
`User=`/`Group=` e use `systemctl --user enable --now ...`. Para que rodem sem login
ativo: `sudo loginctl enable-linger fernando`.

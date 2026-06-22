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

As units rodam como **root** (sem `User=`/`Group=`), o que permite o bind direto na
porta 80. Se o caminho do projeto for outro, ajuste `WorkingDirectory`, `ExecStart` e
`ReadWritePaths`. Para rodar como usuário não-root, veja a seção no fim.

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

O dashboard fica em `http://<host>` (porta 80, bind em `0.0.0.0`). Como roda como root,
o bind na porta privilegiada 80 funciona sem capabilities extras. Para restringir ao
localhost, troque `--server.address 0.0.0.0` por `127.0.0.1`.

## Alternativa: rodar como usuário não-root

Para não rodar como root, adicione ao `[Service]` do `aposta-certa.service` um usuário
existente e a capability para a porta 80:

```ini
User=aposta
Group=aposta
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
```

Crie o usuário e dê posse do projeto:

```bash
sudo useradd --system --home /opt/aposta_certa --shell /usr/sbin/nologin aposta
sudo chown -R aposta:aposta /opt/aposta_certa
```

O serviço de atualização (`aposta-certa-update.service`) só precisa do `User=`/`Group=`.

# Deploy via systemd (Debian 13 "trixie")

Units para rodar o **Aposta Certa** como serviço no Debian 13 com usuário dedicado sem privilégios (`aposta`) e acesso externo via proxy reverso com TLS:

| Arquivo | Função |
| --- | --- |
| `aposta-certa.service` | Dashboard Streamlit em `127.0.0.1:8501` (long-running, restart automático, sobe no boot) |
| `aposta-certa-update.service` | Atualização incremental das loterias (oneshot) |
| `aposta-certa-update.timer` | Agenda a atualização todo dia às 21h30 (substitui o cron) |

## Pré-requisitos

- Projeto em `/opt/aposta_certa` com o virtualenv em `/opt/aposta_certa/venv`.
- Dependências instaladas no venv de forma reproduzível:
  ```bash
  /opt/aposta_certa/venv/bin/pip install -r /opt/aposta_certa/requirements.lock
  ```
  (ou `pip install -r requirements.txt` para instalar as versões compatíveis mais recentes).

As units rodam como usuário de sistema **`aposta`** (`User=aposta`, `Group=aposta`), com `ProtectSystem=strict`, `CapabilityBoundingSet=` (sem capabilities Linux) e escrita restrita a `/opt/aposta_certa/data`. Se o caminho do projeto for outro, ajuste `WorkingDirectory`, `ExecStart` e `ReadWritePaths`.

### Criar usuário dedicado e ajustar permissões

```bash
sudo useradd --system --no-create-home --shell /usr/sbin/nologin aposta
sudo mkdir -p /opt/aposta_certa/data
sudo chown -R root:root /opt/aposta_certa
sudo chown -R aposta:aposta /opt/aposta_certa/data
```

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

O dashboard escuta exclusivamente em `http://127.0.0.1:8501` e deve ser publicado através de um proxy reverso com TLS.

## Proxy reverso com TLS

O Streamlit utiliza WebSockets para comunicação em tempo real (`/_stcore/stream`), portanto o proxy reverso precisa encaminhar corretamente os cabeçalhos de upgrade.

### Exemplo com Nginx

```nginx
server {
    listen 443 ssl;
    http2 on;
    server_name aposta.exemplo.com;

    ssl_certificate     /etc/letsencrypt/live/aposta.exemplo.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/aposta.exemplo.com/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:8501;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        # Suporte a WebSocket (necessário para o Streamlit)
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 86400;
    }
}
```

### Exemplo com Caddy

```caddyfile
aposta.exemplo.com {
    reverse_proxy 127.0.0.1:8501
}
```

O Caddy gerencia automaticamente os certificados TLS (Let's Encrypt) e o encaminhamento de WebSockets.

## Habilitar a aba de gerenciamento (opcional)

Por segurança, a aba administrativa/de gerenciamento fica **desabilitada por padrão**. Para habilitá-la em ambientes confiáveis (preferencialmente protegidos por autenticação no proxy reverso), crie um drop-in do systemd:

```bash
sudo systemctl edit aposta-certa.service
```

Adicione o conteúdo abaixo e salve:

```ini
[Service]
Environment="APOSTA_ENABLE_ADMIN=1"
```

Em seguida, recarregue e reinicie o serviço:

```bash
sudo systemctl daemon-reload
sudo systemctl restart aposta-certa.service
```

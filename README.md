# Aposta Certa

Sistema de coleta histórica e análise estatística de loterias da Caixa Econômica Federal.

> **Aviso:** Loterias são eventos independentes — cada sorteio não tem memória dos anteriores.
> As análises identificam padrões estatísticos históricos; não predizem o futuro com vantagem sobre o acaso.

---

## Recursos

- Coleta automatizada de todos os concursos via API pública da Caixa
- Armazenamento em SQLite local, sem dependências externas de servidor
- 11 abas de análise no dashboard Streamlit + Plotly
- Gerador de jogos com 5 filtros estatísticos (paridade, soma, consecutivos, quadrantes, finais)
- Backtest de estratégias, extrapolação por 6 métodos, correlações, sazonalidade
- Qui-quadrado de uniformidade e z-score por número
- Análise de valor esperado e curva de break-even por jackpot
- Conferidor de apostas contra o histórico completo
- Teclado numérico próprio (componente Streamlit) para digitar as dezenas a analisar
- Tema visual dark com paleta unificada e cor de marca por loteria

---

## Instalação

```bash
git clone <repo>
cd aposta_certa
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

**Dependências principais:** `httpx`, `tqdm`, `streamlit`, `plotly`, `numpy`

> **Streamlit ≥ 1.61 é obrigatório.** O teclado numérico usa a API de componentes
> `st.components.v2`, que não existe em versões anteriores — com Streamlit antigo o
> dashboard falha ao iniciar.

---

## Uso rápido

```bash
source venv/bin/activate

# Ver status das loterias no banco
python main.py status

# Coletar histórico completo de uma loteria (~15-20 min para Mega-Sena)
python main.py coletar megasena

# Atualizar apenas concursos novos
python main.py coletar megasena --incremental

# Atualizar todas as loterias incrementalmente
python main.py coletar-todas

# Abrir dashboard
streamlit run dashboard.py
# → http://localhost:8501
```

---

## Dashboard — 11 abas

| Aba | Descrição |
| --- | --- |
| 📊 Frequência | Ranking de dezenas, evolução por período, top/bot 10 |
| ⏳ Atraso (Gaps) | Números atrasados, estatísticas de gap por número |
| 📐 Distribuição | Paridade, soma, décadas, consecutivos |
| 🔗 Correlações | Top pares por lift, trios mais frequentes |
| 🎲 Gerar Jogos | 5 estratégias + 5 filtros estatísticos, slider de dezenas |
| 🗺️ Mapa de Pares | Heatmap 60×60 de co-ocorrências, repetições entre sorteios |
| 📅 Sazonalidade | Frequência por mês e dia da semana, números mais sazonais |
| 🔬 Avançado | Backtest, extrapolação (6 métodos), qui-quadrado, valor esperado |
| 🎯 Conferidor | Verificar seu jogo contra o histórico completo |
| 🔍 Concurso | Análise detalhada de um concurso específico |
| ⚙️ Gerenciar | Coleta incremental/completa, limpeza, console ao vivo |

---

## Gerador de jogos

O gerador aplica **5 filtros estatísticos** em cada jogo (até 1.000 tentativas por jogo):

| Filtro | Regra |
| --- | --- |
| Soma | Soma das dezenas dentro de `média ± 1.2 × desvio` histórico |
| Paridade | Relação par/ímpar entre as 3 combinações mais comuns |
| Consecutivos | No máximo um par de números em sequência (sem 3+) |
| Quadrantes | Dezenas cobrindo ≥ 3 dos 4 quadrantes do volante |
| Finais | No máximo 2 dezenas com o mesmo dígito final |

**Quadrantes do volante (grade 10×6, 15 números cada):**

```text
Q1 (01-05 / 11-15 / 21-25) │ Q2 (06-10 / 16-20 / 26-30)
──────────────────────────────────────────────────────
Q3 (31-35 / 41-45 / 51-55) │ Q4 (36-40 / 46-50 / 56-60)
```

**Estratégias:** `balanceado` (50% quentes + 25% atrasados + 25% frios) | `quente` | `frio` | `atrasado` | `aleatorio`

---

## Teclado de dezenas

Onde o usuário informa dezenas para analisar, a entrada é um **teclado numérico** com
layout de numpad físico (`0` dupla-largura, Enter alto, `⌫` e `C`), em vez de menu suspenso.

- **Tamanho fixo (268 px)** — idêntico em qualquer coluna onde é montado
- **Sem rerun ao teclar** — o dígito em digitação vive no componente; só a lista de
  dezenas escolhidas volta para o Python
- **Sanitização** — recusa fora de faixa e repetição, respeita o limite de dezenas e
  descarta seleções que ficaram inválidas ao trocar de loteria (faixas diferentes)
- **Teclado físico** — dígitos, `Backspace`, `Enter` e `Esc` funcionam quando focado

Usado em: Frequência, Atraso (Gaps), Sazonalidade (mês e dia da semana) e Conferidor.
Com limite de 1 dezena (Gaps), inserir **substitui** a dezena escolhida.

---

## Loterias suportadas

| Chave | Nome | Dezenas (min–máx) | Concursos (Jun/2026) |
| --- | --- | --- | --- |
| `megasena` | Mega-Sena | 6–20 | 3021 |
| `lotofacil` | Lotofácil | 15–20 | 3716 |
| `quina` | Quina | 5–15 | 7050 |
| `lotomania` | Lotomania | 50–50 | 2939 |
| `duplasena` | Dupla Sena | 6–15 | 2972 |
| `timemania` | Timemania | 10–10 | 2406 |
| `diadesorte` | Dia de Sorte | 7–15 | 1228 |
| `supersete` | Super Sete | 7–7 | 862 |

---

## Atualização automática (cron)

```bash
crontab -e
# Exemplo: todo dia às 21h30 (após os sorteios)
30 21 * * * /caminho/aposta_certa/scripts/atualizar.sh >> /caminho/logs/cron.log 2>&1
```

O script usa `--apenas-existentes` — só atualiza loterias que já têm dados no banco.

Para rodar como serviço (dashboard + atualização agendada) em produção, há units
systemd prontas em `deploy/` — veja [deploy/README.md](deploy/README.md).

---

## Estrutura

```text
aposta_certa/
├── collector/       → api.py, models.py, storage.py
├── analysis/        → 14 módulos de análise estatística
├── scripts/         → atualizar.sh (cron)
├── deploy/          → units systemd (dashboard + timer de atualização)
├── data/            → loterias.db (SQLite)
├── assets/          → logo.svg
├── .streamlit/      → config.toml (tema dark)
├── dashboard.py     → Interface Streamlit (11 abas)
├── main.py          → CLI de coleta
└── requirements.txt
```

Referência técnica completa em [TECHNICAL_REFERENCE.md](TECHNICAL_REFERENCE.md).

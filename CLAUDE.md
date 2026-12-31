# Aposta Certa

Coleta histórica e análise estatística de loterias da Caixa Econômica Federal.

## Stack

- Python 3.14, venv em `venv/`
- SQLite em `data/loterias.db`
- Streamlit **≥ 1.61** + Plotly (dashboard) — o teclado usa `st.components.v2`,
  que não existe antes disso; não baixe esse piso em `requirements.txt`
- NumPy (extrapolação) + Pandas (tabelas no dashboard)
- Dependências travadas em `requirements.lock`
- Testes com `unittest` em `tests/` (29 testes) + CI em `.github/workflows/ci.yml`

## Comandos essenciais

```bash
source venv/bin/activate
python main.py status                                    # ver base de dados
python main.py coletar megasena --incremental            # atualizar uma loteria
python main.py coletar-todas                             # atualizar todas (incremental)
python main.py coletar-todas --loterias megasena quina   # atualizar subset
python main.py coletar-todas --completo --loterias quina # apagar e re-baixar completo
streamlit run dashboard.py                               # dashboard → localhost:8501
```

## Estrutura

```text
collector/          → api.py (_validar_loteria), models.py (+ LOTERIAS_LIMITES, LOTERIAS_FAIXA_NUMEROS),
                      storage.py (WAL, init_db, + limpar_loteria)
analysis/           → base.py, frequency.py, gaps.py, distribution.py,
                      correlation.py, generator.py, heatmap.py,
                      repeticoes.py, sazonal.py, backtest.py, extrapolacao.py,
                      conferidor.py, chisquare.py, valor_esperado.py
deploy/             → units systemd endurecidas (service + timer) + README de deploy
tests/              → test_collector.py, test_analysis.py, test_dashboard.py (29 testes unittest)
.github/workflows/  → ci.yml
assets/             → logo.svg (st.logo na sidebar)
.streamlit/         → config.toml (tema dark + segurança)
dashboard.py        → 11 abas Streamlit
main.py             → CLI (coletar, coletar-todas, status) com lock fcntl.flock
requirements.lock   → lockfile de dependências
```

## Estado atual

- Mega-Sena: 3021 concursos coletados (completo até Jun/2026)
- Dashboard funcional com 11 abas (inclui Conferidor, Concurso e Gerenciar)
- `analysis/base.py` usa `lru_cache` — o gerenciador limpa o cache após coleta
- Gerador aplica 5 filtros estatísticos: soma, paridade, consecutivos, quadrantes, finais
- Gerador tem 5 estratégias: balanceado, quente, frio, atrasado, aleatorio
- Gerador suporta escolha de dezenas por jogo (slider min→max por loteria)
- Avançado tem 6 sub-abas de extrapolação por quantidade de dezenas escolhida
  (polinomial, LSQ, LOWESS, spline, robusta/Huber, média móvel + linear)
- Identidade visual no topo de `dashboard.py`: tema dark (`.streamlit/config.toml`),
  cor de marca por loteria (`LOTERIAS_CORES` → `COR_LOTERIA`), escalas curadas
  (`ESCALA_FREQ/QUENTE/DIV`), template Plotly único `"aposta"` e logo via `st.logo`
- `.streamlit/config.toml` endurecido: `address="127.0.0.1"`, `headless=true`,
  `runOnSave=false`, `enableCORS=true`, `enableXsrfProtection=true`,
  `showErrorDetails="none"`, `gatherUsageStats=false`
- Aba 11 (`Gerenciar`) desabilitada por padrão — habilitada apenas com
  `APOSTA_ENABLE_ADMIN=1` (`1`/`true`/`yes`)
- SQLite em modo WAL (`PRAGMA journal_mode=WAL`, `busy_timeout=30000`) com fechamento
  explícito de conexões; `main.py` usa lock `fcntl.flock` (`data/.collector.lock`)
- Entrada de dezenas é o teclado numérico `_teclado_numerico` (componente CCv2), usado
  em Frequência, Gaps, Sazonalidade (×2) e Conferidor — não há mais dropdown de dezenas
- Deploy em produção via systemd (`deploy/`): projeto em `/opt/aposta_certa`, roda como
  `User=aposta` (`ProtectSystem=strict`, `ReadWritePaths=/opt/aposta_certa/data`),
  dashboard em `127.0.0.1:8501` atrás de proxy reverso TLS, e atualização via
  `aposta-certa-update.timer` diário às 21h30 (`RandomizedDelaySec=300`)
- Suíte de testes em `tests/` (29 testes `unittest`) validada em `.github/workflows/ci.yml`

## Extrapolação (analysis/extrapolacao.py)

Dois enfoques:

- **Por posição** — `extrapolar_proximos()`: combina 6 métodos por mediana, fixo no tamanho
  natural do sorteio (1ª menor, 2ª menor, ...).
- **Por quantidade de dezenas escolhida** — `extrapolar(loteria, n_dezenas, metodo, ...)`:
  N pode ser qualquer valor de `LOTERIAS_LIMITES`. Constrói N séries via interpolação por
  quantis (`series_por_quantil`) e ajusta um modelo por série. Métodos em `METODOS`:
  `polinomial`, `lsq`, `lowess`, `spline`, `huber`, `mm_linear`. No LOWESS,
  `MAX_LOWESS_N = 1000` limita a janela para evitar custo quadrático. `_dezenas_unicas` garante N
  inteiros únicos na faixa; `_solve_pentadiagonal` é o solver O(n) da spline. Tudo em numpy
  puro (sem scipy/sklearn).

No dashboard, cada método tem uma sub-aba em Avançado, montada por `_render_aba_extrap`
(+ `_controles_extrap`, `_mostrar_extrap`), com descrição da técnica.

## Teclado de dezenas (dashboard.py)

Componente CCv2 inline `_TECLADO`, registrado **uma vez** no nível de módulo (~linha 794).
API: `_teclado_numerico(key_prefix, min_num, max_num, qtd_alvo=None, default=None) -> list[int]`.

Regras ao mexer nele:

- O buffer do dígito em digitação fica **no JS** — teclar não pode disparar rerun. Só
  mudança na lista chama `setStateValue("dezenas", ...)`.
- `min_num`/`max_num` vêm sempre do histórico. **Lotomania e Super Sete começam em 0** —
  nunca fixe 1 como mínimo.
- `_sanitizar_dezenas` roda no que desce e no que sobe; é o que evita dezena inválida
  chegando na análise ao trocar de loteria. `[]` é escolha legítima, não caia no `default`.
- Tamanho é fixo em px (`_TECLADO_LARGURA`, ~268 px) e deve ser igual em todos os módulos —
  não volte a usar `st.columns`/`st.button`, que esticam com o container.
- `qtd_alvo=1` faz o teclado **substituir** a dezena em vez de bloquear.
- Colunas que hospedam o teclado precisam de ≥ 268 px (por isso Sazonalidade usa `[2, 1]`).

## Filtros do gerador (analysis/generator.py)

Todos os jogos passam por `_valido()` antes de serem retornados (até 1.000 tentativas):

| Filtro | Função | Regra | Condição |
| --- | --- | --- | --- |
| Soma | `_soma_ok` | `abs(soma - média) ≤ desvio × 1.2` | Apenas no tamanho natural |
| Paridade | `_paridade_ok` | Par/ímpar entre as 3 combinações mais comuns | Apenas no tamanho natural |
| Consecutivos | `_consecutivos_ok` | Sem sequência de 3+ números seguidos | Ignorado se `> 20` dezenas |
| Quadrantes | `_quadrantes_ok` | Cobertura de ≥ 3 dos 4 quadrantes do volante | Sempre aplicado |
| Finais | `_finais_ok` | Máx 2 dezenas com o mesmo dígito final | Ignorado se `> 20` dezenas |

## Quadrantes do volante (grade 10×6)

```text
(n-1) % 10 + 1 = coluna (1–10)     (n-1) // 10 + 1 = linha (1–6)
Q1: col ≤ 5 e linha ≤ 3  →  01-05, 11-15, 21-25
Q2: col > 5 e linha ≤ 3  →  06-10, 16-20, 26-30
Q3: col ≤ 5 e linha > 3  →  31-35, 41-45, 51-55
Q4: col > 5 e linha > 3  →  36-40, 46-50, 56-60
```

## Documentação

- `TECHNICAL_REFERENCE.md` — referência completa de módulos, funções e schema
- `ROADMAP.md` — próximos passos priorizados

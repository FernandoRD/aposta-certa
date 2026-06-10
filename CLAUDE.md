# Aposta Certa

Coleta histórica e análise estatística de loterias da Caixa Econômica Federal.

## Stack

- Python 3.14, venv em `.venv/`
- SQLite em `data/loterias.db`
- Streamlit + Plotly (dashboard)
- NumPy (extrapolação)

## Comandos essenciais

```bash
source .venv/bin/activate
python main.py status                                    # ver base de dados
python main.py coletar megasena --incremental            # atualizar uma loteria
python main.py coletar-todas                             # atualizar todas (incremental)
python main.py coletar-todas --loterias megasena quina   # atualizar subset
python main.py coletar-todas --completo --loterias quina # apagar e re-baixar completo
streamlit run dashboard.py                               # dashboard → localhost:8501
```

## Estrutura

```text
collector/   → api.py, models.py (+ LOTERIAS_LIMITES), storage.py (+ limpar_loteria)
analysis/    → base.py, frequency.py, gaps.py, distribution.py,
               correlation.py, generator.py, heatmap.py,
               repeticoes.py, sazonal.py, backtest.py, extrapolacao.py,
               conferidor.py, chisquare.py, valor_esperado.py
scripts/     → atualizar.sh (cron de atualização automática)
dashboard.py → 11 abas Streamlit
main.py      → CLI (coletar, coletar-todas, status)
```

## Estado atual

- Mega-Sena: 3016 concursos coletados (completo até Jun/2026)
- Dashboard funcional com 11 abas (inclui Conferidor, Concurso e Gerenciar)
- `analysis/base.py` usa `lru_cache` — o gerenciador limpa o cache após coleta
- Gerador aplica 5 filtros estatísticos: soma, paridade, consecutivos, quadrantes, finais
- Gerador suporta escolha de dezenas por jogo (slider min→max por loteria)

## Filtros do gerador (analysis/generator.py)

Todos os jogos passam por `_valido()` antes de serem retornados (até 1.000 tentativas):

| Filtro | Função | Regra |
| --- | --- | --- |
| Soma | `_soma_ok` | `abs(soma - média) ≤ desvio × 1.2` |
| Paridade | `_paridade_ok` | Par/ímpar entre as 3 combinações mais comuns |
| Consecutivos | `_consecutivos_ok` | Sem sequência de 3+ números seguidos |
| Quadrantes | `_quadrantes_ok` | Cobertura de ≥ 3 dos 4 quadrantes do volante |
| Finais | `_finais_ok` | Máx 2 dezenas com o mesmo dígito final |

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

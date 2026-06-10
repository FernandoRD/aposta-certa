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
               conferidor.py
scripts/     → atualizar.sh (cron de atualização automática)
dashboard.py → 10 abas Streamlit
main.py      → CLI (coletar, coletar-todas, status)
```

## Estado atual

- Mega-Sena: 3016 concursos coletados (completo até Jun/2026)
- Dashboard funcional com 10 abas (inclui Conferidor e Gerenciar)
- `analysis/base.py` usa `lru_cache` — o gerenciador limpa o cache após coleta
- Gerador suporta escolha de dezenas por jogo (slider min→max por loteria)

## Documentação

- `TECHNICAL_REFERENCE.md` — referência completa de módulos, funções e schema
- `ROADMAP.md` — próximos passos priorizados

# Aposta Certa — Referência Técnica

## Visão Geral

Sistema de coleta histórica e análise estatística de loterias da Caixa Econômica Federal.
Oferece coleta automatizada via API pública, armazenamento em SQLite, módulos de análise
em Python e dashboard interativo em Streamlit.

> **Nota sobre previsibilidade:** Loterias são eventos independentes — cada sorteio não tem
> memória dos anteriores. As análises identificam padrões estatísticos históricos, não
> predizem o futuro com vantagem sobre o acaso.

---

## Estrutura do Projeto

```
aposta_certa/
├── collector/
│   ├── api.py          # Cliente HTTP da API da Caixa
│   ├── models.py       # Dataclass Sorteio + LOTERIAS_LIMITES + parser JSON
│   └── storage.py      # Leitura/escrita SQLite + limpar_loteria()
├── analysis/
│   ├── base.py         # Carregamento de dados (com cache LRU)
│   ├── frequency.py    # Frequência histórica de dezenas
│   ├── gaps.py         # Análise de atraso por número
│   ├── distribution.py # Paridade, soma, décadas, consecutivos
│   ├── correlation.py  # Co-ocorrência, lift de pares e trios
│   ├── generator.py    # Gerador de jogos por estratégia
│   ├── heatmap.py      # Matriz de co-ocorrência
│   ├── repeticoes.py   # Repetições entre sorteios consecutivos
│   ├── sazonal.py      # Padrões por mês e dia da semana
│   ├── backtest.py     # Simulação histórica de estratégias
│   ├── extrapolacao.py # Extrapolação por posição (6 métodos)
│   └── conferidor.py   # Conferência de jogos contra histórico
├── scripts/
│   └── atualizar.sh    # Script para cron (atualização automática)
├── data/
│   └── loterias.db     # Banco SQLite
├── dashboard.py        # Interface Streamlit (10 abas)
├── main.py             # CLI de coleta
└── requirements.txt
```

---

## Dependências

| Pacote | Versão mínima | Uso |
| --- | --- | --- |
| `httpx` | 0.27 | Cliente HTTP para a API da Caixa |
| `tqdm` | 4.66 | Barra de progresso na coleta |
| `streamlit` | 1.35 | Dashboard interativo |
| `plotly` | 5.22 | Gráficos interativos |
| `numpy` | 1.26 | Álgebra linear para extrapolação |

Instalação:
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

---

## Fonte de Dados

**API pública da Caixa Econômica Federal**

```
Base URL: https://servicebus2.caixa.gov.br/portaldeloterias/api
```

| Endpoint | Descrição |
| --- | --- |
| `GET /{loteria}/` | Último concurso disponível |
| `GET /{loteria}/{numero}` | Concurso específico |

Retorna 404 para concursos inexistentes. A API não tem autenticação mas requer
`Origin: https://loterias.caixa.gov.br` no header para evitar bloqueio.

### Loterias suportadas

| Chave | Nome | Mín dezenas | Máx dezenas | Total (Jun/2026) |
| --- | --- | --- | --- | --- |
| `megasena` | Mega-Sena | 6 | 20 | 3016 |
| `lotofacil` | Lotofácil | 15 | 20 | 3706 |
| `quina` | Quina | 5 | 15 | 7046 |
| `lotomania` | Lotomania | 50 | 50 | 2934 |
| `duplasena` | Dupla Sena | 6 | 15 | 2967 |
| `timemania` | Timemania | 10 | 10 | 2401 |
| `diadesorte` | Dia de Sorte | 7 | 15 | 1223 |
| `supersete` | Super Sete | 7 | 7 | 857 |

Os limites oficiais ficam em `collector/models.py` como `LOTERIAS_LIMITES: dict[str, tuple[int, int]]`.

---

## Banco de Dados

Arquivo SQLite em `data/loterias.db`.

### Tabela `sorteios`

| Coluna | Tipo | Descrição |
| --- | --- | --- |
| `id` | INTEGER PK | Auto-incremento |
| `loteria` | TEXT | Chave da loteria (ex: `megasena`) |
| `concurso` | INTEGER | Número do concurso |
| `data` | TEXT | Data no formato ISO 8601 (`YYYY-MM-DD`) |
| `dezenas` | TEXT | Dezenas em ordem crescente, separadas por vírgula |
| `dezenas_ordem_sorteio` | TEXT | Dezenas na ordem em que foram sorteadas |
| `acumulado` | INTEGER | 1 se acumulou, 0 se houve ganhador |
| `valor_acumulado` | REAL | Valor acumulado para o próximo concurso (R$) |
| `valor_premio_principal` | REAL | Prêmio do 1º prêmio (R$) |
| `ganhadores_principal` | INTEGER | Número de ganhadores do 1º prêmio |
| `local` | TEXT | Local do sorteio |
| `cidade_uf` | TEXT | Cidade/UF do sorteio |

Índices: `(loteria, concurso)` UNIQUE, `(loteria, data)`.

---

## CLI de Coleta

```bash
# Coletar histórico completo de uma loteria
python main.py coletar megasena

# Coletar apenas concursos novos
python main.py coletar megasena --incremental

# Coletar intervalo específico
python main.py coletar megasena --inicio 1000 --fim 2000

# Atualizar todas as loterias incrementalmente
python main.py coletar-todas

# Atualizar subset de loterias
python main.py coletar-todas --loterias megasena quina lotofacil

# Apagar dados existentes e refazer download completo
python main.py coletar-todas --completo --loterias megasena

# Atualizar apenas loterias que já têm dados (seguro para cron)
python main.py coletar-todas --apenas-existentes

# Ver status de todas as loterias
python main.py status

# Ver status de uma loteria específica
python main.py status megasena
```

**Delay entre requisições:** 300ms (respeitando o servidor da Caixa).
**Tempo estimado para coleta completa da Mega-Sena:** ~15–20 min.

### Atualização automática (cron)

O script `scripts/atualizar.sh` usa `--apenas-existentes` para atualizar só loterias
com dados na base, evitando downloads completos inesperados. Para agendar:

```bash
crontab -e
# Exemplo: todo dia às 21h30
30 21 * * * /path/to/aposta_certa/scripts/atualizar.sh >> /path/to/aposta_certa/logs/cron.log 2>&1
```

---

## Módulos de Análise

### `analysis/base.py`

Ponto de entrada para todos os módulos. Usa `lru_cache` para evitar múltiplas
leituras ao banco na mesma sessão.

```python
from analysis.base import carregar_sorteios

sorteios = carregar_sorteios("megasena")
# Retorna list[dict] com campos: concurso, data, dezenas, acumulado, ...
```

---

### `analysis/frequency.py`

```python
from analysis.frequency import ranking_dezenas, dezenas_quentes, dezenas_frias, frequencia_por_periodo

# Ranking completo: list[tuple[numero, contagem, percentual]]
ranking = ranking_dezenas("megasena")
ranking = ranking_dezenas("megasena", ultimos_n=500)  # janela recente

# Top N mais/menos sorteados
quentes = dezenas_quentes("megasena", top_n=10)
frias   = dezenas_frias("megasena", top_n=10)

# Frequência por períodos de 100 concursos
periodos = frequencia_por_periodo("megasena", janela=100)
# Retorna dict{label: dict{numero: contagem}}
```

**Resultado da Mega-Sena (3016 concursos):**
- Mais sorteado: **10** (353 vezes, 11.7%)
- Menos sorteado: **26** (248 vezes, 8.22%)

---

### `analysis/gaps.py`

```python
from analysis.gaps import gaps_atuais, estatisticas_gap, numeros_atrasados, historico_gaps

# Gap atual de cada número (ordenado do maior para o menor)
gaps = gaps_atuais("megasena")
# Retorna list[dict{numero, gap, ultimo_concurso}]

# Estatísticas de gap de um número específico
stats = estatisticas_gap("megasena", numero=10)
# Retorna dict{gap_medio, gap_min, gap_max, desvio_padrao, total_aparicoes}

# Números atrasados além do esperado
atrasados = numeros_atrasados("megasena", fator=1.5)
# fator=1.5 → gap atual > 1.5x o gap médio histórico

# Histórico de intervalos de um número
intervalos = historico_gaps("megasena", numero=10)
# Retorna list[int] com os gaps entre aparições consecutivas
```

---

### `analysis/distribution.py`

```python
from analysis.distribution import (
    distribuicao_paridade, estatisticas_soma,
    distribuicao_faixas, distribuicao_consecutivos
)

# Frequência de combinações (pares, impares)
# Exemplo Mega-Sena: {(3,3): 927, (4,2): 735, (2,4): 724, ...}
par_dist = distribuicao_paridade("megasena")

# Estatísticas da soma das dezenas por sorteio
stats = estatisticas_soma("megasena")
# {media: 183.18, minimo: 66, maximo: 331, desvio_padrao: 39.97,
#  percentil_25: 155, percentil_75: 211}

# Distribuição por décadas (faixas customizáveis)
faixas = distribuicao_faixas("megasena")
faixas = distribuicao_faixas("megasena", faixas=[(1,20),(21,40),(41,60)])

# Frequência de pares consecutivos por sorteio
consec = distribuicao_consecutivos("megasena")
# {0: 1679, 1: 1061, 2: 248, 3: 27, 4: 1}
```

---

### `analysis/correlation.py`

```python
from analysis.correlation import pares_correlacionados, trios_frequentes

# Pares ordenados por lift (co-ocorrência observada / esperada)
pares = pares_correlacionados("megasena", min_sorteios=200)
# Retorna list[dict{par, observado, esperado, lift, pct_sorteios}]
# Lift > 1 → saem juntos mais que o acaso
# Lift < 1 → saem juntos menos que o acaso

# Trios mais frequentes (frequência absoluta)
trios = trios_frequentes("megasena", top_n=20)
# Retorna list[dict{trio, contagem, pct_sorteios}]
```

**Fórmula do lift:**
```
lift(A,B) = P(A∩B) / (P(A) × P(B))
         = freq_observada / freq_esperada
```

**Top pares da Mega-Sena:**
| Par | Observado | Esperado | Lift |
| --- | --- | --- | --- |
| (26, 54) | 35 | 25.57 | 1.369 |
| (1, 48) | 37 | 27.38 | 1.351 |
| (18, 31) | 36 | 26.83 | 1.342 |

---

### `analysis/generator.py`

```python
from analysis.generator import gerar_jogo, gerar_multiplos_jogos

# Gerar um jogo (tamanho respeita LOTERIAS_LIMITES)
jogo = gerar_jogo("megasena", tamanho=6, estrategia="balanceado")
jogo = gerar_jogo("megasena", tamanho=15, estrategia="balanceado")  # aposta maior

# Gerar múltiplos jogos únicos
jogos = gerar_multiplos_jogos("megasena", quantidade=5, tamanho=6, estrategia="balanceado")
```

**Estratégias disponíveis:**

| Estratégia | Composição |
| --- | --- |
| `balanceado` | ~50% dezenas quentes + ~25% atrasadas + ~25% frias |
| `quente` | Pool dos 20 números com maior frequência histórica |
| `atrasado` | Pool dos 20 números com maior gap atual |
| `aleatorio` | Seleção aleatória pura (baseline de comparação) |

O parâmetro `tamanho` aceita qualquer valor entre `LOTERIAS_LIMITES[loteria][0]` e
`LOTERIAS_LIMITES[loteria][1]`. O dashboard exibe um slider com esses limites.

---

### `analysis/heatmap.py`

```python
from analysis.heatmap import matriz_como_grade, matriz_coocorrencia

# Dicionário esparso de co-ocorrências
matriz = matriz_coocorrencia("megasena")
# Retorna dict{(a, b): contagem} com a < b

# Grade densa para visualização (Plotly Heatmap)
nums, grade = matriz_como_grade("megasena")
# nums: list[int] de todos os números
# grade: list[list[int]] onde grade[i][j] = co-ocorrências entre nums[i] e nums[j]
```

---

### `analysis/repeticoes.py`

```python
from analysis.repeticoes import (
    distribuicao_repeticoes, media_repeticoes,
    numeros_com_mais_repeticoes, serie_temporal_repeticoes
)

# Distribuição de repetições entre sorteios consecutivos
# Mega-Sena: {0: 1567, 1: 1174, 2: 248, 3: 24, 4: 1, 5: 1}
dist = distribuicao_repeticoes("megasena")

# Média: ~0.58 repetições por concurso na Mega-Sena
media = media_repeticoes("megasena")

# Números que mais aparecem como repetidos
mais_rep = numeros_com_mais_repeticoes("megasena", top_n=10)

# Média móvel ao longo do tempo (janela configurável)
serie = serie_temporal_repeticoes("megasena", janela=50)
```

---

### `analysis/sazonal.py`

```python
from analysis.sazonal import (
    frequencia_por_mes, frequencia_por_dia_semana,
    sorteios_por_mes, numeros_mais_sazonais
)

# Taxa de aparição por mês normalizada pelo volume de sorteios
por_mes = frequencia_por_mes("megasena")
# Retorna dict{mes_label: dict{numero: taxa}}

# Taxa por dia da semana
por_dia = frequencia_por_dia_semana("megasena")

# Números com maior variação sazonal (desvio padrão das taxas mensais)
sazonais = numeros_mais_sazonais("megasena", top_n=10)
# Retorna list[dict{numero, desvio_sazonal, media_taxa, mes_pico}]
```

---

### `analysis/backtest.py`

```python
from analysis.backtest import backtest

resultado = backtest(
    loteria="megasena",
    estrategia="balanceado",    # balanceado | quente | atrasado | aleatorio
    janela_historico=200,        # sorteios anteriores usados para gerar cada jogo
    ultimos_n_concursos=100,     # quantos concursos testar
    seed=42,
)

# Resultado
resultado["estrategia_stats"]["media"]   # média de acertos da estratégia
resultado["aleatorio_stats"]["media"]    # média de acertos do baseline aleatório
resultado["vantagem"]                    # diferença (estratégia - aleatório)
resultado["detalhes"]                    # list por concurso: jogo, real, acertos
```

**Resultado típico (Mega-Sena, 100 concursos, balanceado):**
- Estratégia: **0.59 acertos/jogo**
- Aleatório: **0.55 acertos/jogo**
- Vantagem: **+0.04** (marginal — confirma que a previsibilidade é próxima do acaso)

---

### `analysis/extrapolacao.py`

Trata a série histórica de cada posição (1ª menor, 2ª menor, ...) como sequência
temporal e aplica 6 métodos de regressão/extrapolação.

```python
from analysis.extrapolacao import extrapolar_proximos, validar_extrapolacao

# Extrapola o próximo valor por posição
resultado = extrapolar_proximos("megasena", ultimos_n=500)
# Retorna list[dict] por posição:
# {posicao, metodos: {nome: valor}, mediana, sugestao, media_historica, desvio_historico}

# Valida o MAE histórico de cada método
mae = validar_extrapolacao("megasena", ultimos_n_treino=400, ultimos_n_teste=50)
```

**Métodos implementados:**

| Método | Função | MAE (Mega-Sena) |
| --- | --- | --- |
| Regressão Linear | `y = ax + b` ajustado por OLS | **6.79** |
| Regressão Polinomial | Grau 3, ajustado por OLS | 6.86 |
| Média Móvel (10) | Média dos últimos 10 valores | 7.07 |
| Suavização Exponencial | α = 0.3 | 7.38 |
| Autorregressão AR(5) | OLS nos últimos 5 lags | 7.44 |
| FFT (5 harmônicos) | Reconstrução por harmônicos dominantes | 31.75 |

A **sugestão final** é a mediana entre todos os métodos (exclui outliers do FFT).
O FFT apresenta MAE alto porque oscilações harmônicas amplificam com dados aleatórios.

**Sugestão atual por posição (últimos 500 sorteios):**

| Posição | 1ª | 2ª | 3ª | 4ª | 5ª | 6ª |
| --- | --- | --- | --- | --- | --- | --- |
| Sugestão | 10 | 18 | 26 | 35 | 45 | 54 |
| Média histórica | 8.3 | 17.6 | 26.3 | 35.1 | 43.7 | 52.4 |

---

## Dashboard

Iniciando:
```bash
source .venv/bin/activate
streamlit run dashboard.py
# Acesse: http://localhost:8501
```

### Abas disponíveis

| Aba | Conteúdo |
| --- | --- |
| 📊 Frequência | Ranking de dezenas, evolução por período, tabelas top/bot 10 |
| ⏳ Atraso (Gaps) | Gap atual por número, atrasados acima da média, estatísticas individuais |
| 📐 Distribuição | Paridade, histograma de somas, décadas, consecutivos |
| 🔗 Correlações | Top 30 pares por lift, tabela, trios mais frequentes |
| 🎲 Gerar Jogos | 4 estratégias, slider de dezenas (min→max por loteria), indicador de soma |
| 🗺️ Mapa de Pares | Heatmap 60×60, distribuição de repetições, média móvel |
| 📅 Sazonalidade | Frequência por mês e dia da semana, números mais sazonais |
| 🔬 Avançado | Backtest configurável + extrapolação com validação por MAE |
| 🎯 Conferidor | Input de jogo → acertos por concurso histórico, distribuição, tabela filtrável |
| ⚙️ Gerenciar | Status de todas as loterias, coleta incremental/completa, limpar dados, console ao vivo |

---

### `analysis/conferidor.py`

```python
from analysis.conferidor import conferir_jogo, estatisticas_conferencia

# Verificar um jogo contra os últimos 100 concursos
resultados = conferir_jogo("megasena", [5, 10, 23, 37, 42, 53], ultimos_n=100)
# Retorna list[dict] ordenada do mais recente para o mais antigo:
# {concurso, data, dezenas, acertos: list[int], n_acertos: int}

# Estatísticas agregadas
stats = estatisticas_conferencia(resultados, tamanho_jogo=6)
# {total_concursos, media_acertos, melhor_resultado: dict, distribuicao: {n: count}}
```

---

### Controles globais (sidebar)

- **Loteria:** seletor das loterias com dados coletados
- **Últimos N concursos:** slider para filtrar a janela de análise (afeta todas as abas)

---

## Funções de Storage

Além de `salvar_sorteio` / `salvar_sorteios` / `ultimo_concurso_salvo` / `contar_concursos`:

```python
from collector.storage import limpar_loteria

# Remove todos os sorteios de uma loteria; retorna número de linhas apagadas
removidos = limpar_loteria("megasena")
```

Após `limpar_loteria`, chame `_carregar_sorteios_cached.cache_clear()` para invalidar
o cache LRU — o dashboard faz isso automaticamente via aba Gerenciar.

---

## Cache e Performance

`carregar_sorteios` usa `functools.lru_cache(maxsize=16)` internamente.
Na primeira chamada por loteria, carrega todos os registros do SQLite.
Chamadas subsequentes (mesma sessão Python) retornam o resultado em cache.

| Operação | Tempo (Mega-Sena, 3016 concursos) |
| --- | --- |
| `carregar_sorteios` (1ª vez) | ~80ms |
| `carregar_sorteios` (cache) | <1ms |
| `gerar_multiplos_jogos` | ~110ms |
| `backtest` (100 concursos) | <100ms |
| `extrapolar_proximos` (500 sorteios) | ~50ms |
| `matriz_como_grade` | ~200ms |

Para invalidar o cache após nova coleta incremental, reinicie o processo Python
ou o servidor Streamlit.

---

## Fluxo de Dados

```
API Caixa (HTTPS)
    │
    ▼
collector/api.py          ← parse_sorteio() → Sorteio dataclass
    │
    ▼
collector/storage.py      ← salvar_sorteio() → SQLite
    │
    ▼
analysis/base.py          ← carregar_sorteios() + lru_cache
    │
    ├── frequency.py
    ├── gaps.py
    ├── distribution.py
    ├── correlation.py
    ├── heatmap.py
    ├── repeticoes.py
    ├── sazonal.py
    ├── backtest.py
    ├── extrapolacao.py
    └── generator.py
            │
            ▼
        dashboard.py      ← Streamlit + Plotly
```

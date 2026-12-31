# Aposta Certa — Referência Técnica

## Visão Geral

Sistema de coleta histórica e análise estatística de loterias da Caixa Econômica Federal.
Oferece coleta automatizada via API pública, armazenamento em SQLite, 14 módulos de análise
em Python e dashboard interativo em Streamlit com 11 abas.

> **Nota sobre previsibilidade:** Loterias são eventos independentes — cada sorteio não tem
> memória dos anteriores. As análises identificam padrões estatísticos históricos, não
> predizem o futuro com vantagem sobre o acaso.

---

## Estrutura do Projeto

```text
aposta_certa/
├── collector/
│   ├── api.py          # Cliente HTTP da API da Caixa (_validar_loteria, concurso >= 1)
│   ├── models.py       # Dataclass Sorteio + LOTERIAS_LIMITES + LOTERIAS_FAIXA_NUMEROS + parse_sorteio()
│   └── storage.py      # Leitura/escrita SQLite (WAL, init_db()) + limpar_loteria()
├── analysis/
│   ├── base.py         # Carregamento de dados (cache LRU + contextlib.closing)
│   ├── frequency.py    # Frequência histórica de dezenas
│   ├── gaps.py         # Análise de atraso por número
│   ├── distribution.py # Paridade, soma, décadas, consecutivos, quadrantes, finais
│   ├── correlation.py  # Co-ocorrência, lift de pares e trios
│   ├── generator.py    # Gerador com 5 filtros estatísticos condicionais
│   ├── heatmap.py      # Matriz de co-ocorrência
│   ├── repeticoes.py   # Repetições entre sorteios consecutivos
│   ├── sazonal.py      # Padrões por mês e dia da semana
│   ├── backtest.py     # Simulação histórica de estratégias
│   ├── extrapolacao.py # Extrapolação por posição (6 métodos) + por quantidade de dezenas (6 métodos)
│   ├── conferidor.py   # Conferência de jogos contra histórico
│   ├── chisquare.py    # Qui-quadrado de uniformidade e z-score
│   └── valor_esperado.py # Probabilidades exatas e valor esperado por jackpot
├── deploy/
│   ├── aposta-certa.service         # Dashboard Streamlit (systemd, 127.0.0.1:8501, User=aposta)
│   ├── aposta-certa-update.service  # Atualização incremental (oneshot, User=aposta)
│   ├── aposta-certa-update.timer    # Agenda diária (21h30, RandomizedDelaySec=300)
│   └── README.md                    # Instruções de deploy no Debian 13
├── tests/
│   ├── test_collector.py  # Testes do coletor, modelos, API e storage
│   ├── test_analysis.py   # Testes dos módulos de análise e gerador
│   └── test_dashboard.py  # Testes de helpers, estado e segurança do dashboard
├── .github/workflows/
│   └── ci.yml          # Integração contínua (unittest)
├── data/
│   └── loterias.db     # Banco SQLite (WAL)
├── assets/
│   └── logo.svg        # Logo da marca (st.logo na sidebar)
├── .streamlit/
│   └── config.toml     # Tema dark e configurações de segurança do Streamlit
├── dashboard.py        # Interface Streamlit (11 abas)
├── main.py             # CLI de coleta (lock fcntl.flock)
├── requirements.txt    # Dependências diretas
└── requirements.lock   # Dependências travadas (lockfile)
```

---

## Dependências

| Pacote | Versão mínima | Uso |
| --- | --- | --- |
| `httpx` | 0.27 | Cliente HTTP para a API da Caixa |
| `tqdm` | 4.66 | Barra de progresso na coleta |
| `streamlit` | **1.61** | Dashboard interativo + componente do teclado (`st.components.v2`) |
| `plotly` | 5.22 | Gráficos interativos |
| `numpy` | 1.26 | Álgebra linear para extrapolação |
| `pandas` | 2.0 | Tabelas e manipulação de dados no dashboard |

> Versões transitivas travadas ficam em `requirements.lock`.

> O piso do Streamlit é **1.61**, não 1.35: `_TECLADO` é registrado no nível de módulo
> em `dashboard.py` via `st.components.v2.component`, e a montagem passa `width` em pixels.
> Nenhuma das duas APIs existe em versões anteriores — com Streamlit antigo o import falha.

Instalação:
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

---

## Fonte de Dados

**API pública da Caixa Econômica Federal**

```text
Base URL: https://servicebus2.caixa.gov.br/portaldeloterias/api
```

| Endpoint | Descrição |
| --- | --- |
| `GET /{loteria}/` | Último concurso disponível |
| `GET /{loteria}/{numero}` | Concurso específico |

Retorna 404 para concursos inexistentes. A API não tem autenticação mas exige
`Origin: https://loterias.caixa.gov.br` no header para evitar bloqueio.

### Campos do próximo concurso (não persistidos)

`GET /{loteria}/` traz também dados **voltados para o futuro**, referentes ao concurso
que ainda vai acontecer:

| Campo da API | Significado | Vai para o banco? |
| --- | --- | --- |
| `valorAcumuladoProximoConcurso` | Valor **acumulado** para o próximo concurso | Sim → `valor_acumulado` |
| `valorEstimadoProximoConcurso` | **Prêmio estimado** do próximo concurso | Não |
| `numeroConcursoProximo` | Número do próximo concurso | Não |
| `dataProximoConcurso` | Data do próximo concurso | Não |

Atenção à diferença: `valor_acumulado` (persistido) é o acumulado, **não** o prêmio
estimado — são valores distintos no mesmo payload (ex.: Mega-Sena 3040 tinha acumulado
R$ 133,2 mi e estimativa R$ 150,0 mi).

Os três últimos campos não são guardados de propósito: mudam a cada sorteio,
independentemente de quando foi a última coleta. Persistir a estimativa faria a interface
exibir um número velho sempre que o banco estivesse atrasado. Por isso são lidos ao vivo
por `info_proximo_concurso` (ver abaixo).

### `collector/api.py` — `info_proximo_concurso`

```python
from collector.api import info_proximo_concurso

info = info_proximo_concurso("megasena")
# {"concurso": 3041, "data": date(2026, 8, 6),
#  "valor_estimado": 150000000.0, "valor_acumulado": 133232979.58}
# → None se a API não responder
```

```python
info_proximo_concurso(
    loteria: str,
    client: Optional[httpx.Client] = None,
    timeout: float = 6.0,
) -> Optional[dict]
```

**Não usa o `_get` do módulo, de propósito.** `_get` faz 3 tentativas com backoff
exponencial (`2 ** attempt`) e `timeout=15` — no pior caso, dezenas de segundos. Como esta
função é chamada durante a renderização do dashboard, isso travaria a página inteira se a
Caixa estivesse lenta. Aqui é **uma única tentativa** com timeout curto, e qualquer exceção
devolve `None`.

Se `client` não for passado, a função cria e fecha o seu próprio (`make_client()`).

### Validação de entrada (`collector/models.py` e `collector/api.py`)

- **`LOTERIAS_FAIXA_NUMEROS`** (`collector/models.py`): define a faixa válida `(min_num, max_num)`
  dos números sorteados por loteria — `megasena: (1, 60)`, `lotofacil: (1, 25)`,
  `quina: (1, 80)`, `lotomania: (0, 100)`, `duplasena: (1, 50)`, `timemania: (1, 80)`,
  `diadesorte: (1, 31)`, `supersete: (0, 9)`.
- **`parse_sorteio(loteria, data)`**: validação estrita de payload — exige `dict`,
  `numero` inteiro `> 0` (rejeita `bool`), `dataApuracao` válida em `%d/%m/%Y`,
  `listaDezenas` não vazia com itens numéricos dentro da faixa de `LOTERIAS_FAIXA_NUMEROS`,
  e trata valores numéricos auxiliares com `_safe_int` / `_safe_float`.
- **`_validar_loteria(loteria)`** (`collector/api.py`): allowlist contra `LOTERIAS`;
  `buscar_concurso()` também rejeita `concurso` não inteiro, `bool` ou `< 1`.

### Loterias suportadas

| Chave | Nome | Mín dezenas | Máx dezenas | Total (Jun/2026) |
| --- | --- | --- | --- | --- |
| `megasena` | Mega-Sena | 6 | 20 | 3021 |
| `lotofacil` | Lotofácil | 15 | 20 | 3716 |
| `quina` | Quina | 5 | 15 | 7050 |
| `lotomania` | Lotomania | 50 | 50 | 2939 |
| `duplasena` | Dupla Sena | 6 | 15 | 2972 |
| `timemania` | Timemania | 10 | 10 | 2406 |
| `diadesorte` | Dia de Sorte | 7 | 15 | 1228 |
| `supersete` | Super Sete | 7 | 7 | 862 |

Os limites por loteria ficam em `collector/models.py` como `LOTERIAS_LIMITES: dict[str, tuple[int, int]]`.
O mapeamento chave → nome amigável fica em `LOTERIAS: dict[str, str]`.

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

# Atualizar apenas loterias que já têm dados (usado pelo timer systemd)
python main.py coletar-todas --apenas-existentes

# Ver status de todas as loterias
python main.py status

# Ver status de uma loteria específica
python main.py status megasena
```

**Delay entre requisições:** 300ms (respeitando o servidor da Caixa).
**Tempo estimado para coleta completa da Mega-Sena:** ~15–20 min.

### Garantias da CLI (`main.py`)

- **Lock inter-processo:** `_collector_lock()` usa `fcntl.flock(LOCK_EX | LOCK_NB)` sobre
  `data/.collector.lock`, evitando coletas concorrentes entre timer systemd, CLI manual e
  dashboard.
- **Validação de limites:** `cmd_coletar` exige `--inicio >= 1`, `--fim >= 1` e
  `--fim >= inicio` (falhando com código de saída diferente de zero em caso inválido).
- **Falha explícita:** em `coletar-todas`, se todas as loterias selecionadas falharem
  (`sucessos == 0`), a CLI encerra com `sys.exit(1)` para sinalizar erro ao systemd.

### Atualização automática e deploy via systemd (`deploy/`)

As units assumem o projeto em `/opt/aposta_certa` rodando como usuário dedicado sem
privilégios (`User=aposta`, `Group=aposta`), com o dashboard escutando apenas localmente
em `127.0.0.1:8501` (atrás de proxy reverso TLS):

| Unit | Tipo | Função |
| --- | --- | --- |
| `aposta-certa.service` | `simple` | Dashboard Streamlit em `127.0.0.1:8501`, restart automático, boot |
| `aposta-certa-update.service` | `oneshot` | `coletar-todas --apenas-existentes` (`TimeoutStartSec=30min`, logs no journald) |
| `aposta-certa-update.timer` | `timer` | `OnCalendar=*-*-* 21:30:00`, `Persistent=true`, `RandomizedDelaySec=300` |

Diretivas de endurecimento aplicadas nas units de serviço:

- `NoNewPrivileges=true`, `CapabilityBoundingSet=` (vazio), `UMask=0027`
- `ProtectSystem=strict`, `ProtectHome=true`, `ReadWritePaths=/opt/aposta_certa/data`
- `PrivateTmp=true`, `PrivateDevices=true`
- `ProtectKernelTunables=true`, `ProtectKernelModules=true`, `ProtectControlGroups=true`
- `LockPersonality=true`, `RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX`

Detalhes completos em `deploy/README.md`.

---

## Módulos de Análise

### `analysis/base.py`

Ponto de entrada para todos os módulos. Usa `lru_cache` para evitar múltiplas leituras ao
banco na mesma sessão.

```python
from analysis.base import carregar_sorteios, todos_numeros

sorteios = carregar_sorteios("megasena")
# list[dict] com campos: concurso, data, dezenas (list[int]), acumulado,
#   valor_acumulado, valor_premio_principal, ganhadores_principal

numeros = todos_numeros(sorteios)
# list[int] — todas as dezenas de todos os sorteios concatenadas
```

---

### `analysis/frequency.py`

```python
from analysis.frequency import ranking_dezenas, dezenas_quentes, dezenas_frias, frequencia_por_periodo

# Ranking completo: list[tuple[numero, contagem, percentual]]
ranking = ranking_dezenas("megasena")
ranking = ranking_dezenas("megasena", ultimos_n=500)  # janela recente

# Top N mais/menos sorteados
quentes = dezenas_quentes("megasena", top_n=10)   # list[int]
frias   = dezenas_frias("megasena", top_n=10)     # list[int]

# Frequência por períodos de 100 concursos
periodos = frequencia_por_periodo("megasena", janela=100)
# dict{label: dict{numero: contagem}}
```

**Resultado Mega-Sena (3021 concursos):**
- Mais sorteado: **10** (353 vezes, 11.68%)
- Menos sorteado: **26** (249 vezes, 8.24%)

---

### `analysis/gaps.py`

```python
from analysis.gaps import gaps_atuais, estatisticas_gap, numeros_atrasados, historico_gaps

# Gap atual de cada número (ordenado do maior para o menor)
gaps = gaps_atuais("megasena")
# list[dict{numero, gap, ultimo_concurso}]

# Estatísticas de gap de um número específico
stats = estatisticas_gap("megasena", numero=10)
# dict{gap_medio, gap_min, gap_max, desvio_padrao, total_aparicoes}

# Números atrasados além do esperado
atrasados = numeros_atrasados("megasena", fator=1.5)
# fator=1.5 → gap atual > 1.5× o gap médio histórico

# Histórico de intervalos de um número
intervalos = historico_gaps("megasena", numero=10)
# list[int] com os gaps entre aparições consecutivas
```

---

### `analysis/distribution.py`

```python
from analysis.distribution import (
    paridade, distribuicao_paridade,
    soma_dezenas, estatisticas_soma,
    faixas_dezenas, distribuicao_faixas,
    numeros_consecutivos, distribuicao_consecutivos,
    quadrante, distribuicao_quadrantes,
    distribuicao_finais,
)

# Par/ímpar de um sorteio
par, impar = paridade([5, 10, 23, 37, 42, 53])   # (3, 3)

# Frequência histórica de combinações (pares, ímpares)
# Mega-Sena: {(3,3): 927, (4,2): 735, (2,4): 724, ...}
dist_par = distribuicao_paridade("megasena")

# Estatísticas da soma das dezenas
stats = estatisticas_soma("megasena")
# {media: 183.18, minimo: 66, maximo: 331, desvio_padrao: 39.97,
#  percentil_25: 155, percentil_75: 211}

# Distribuição por décadas
faixas = distribuicao_faixas("megasena")
faixas = distribuicao_faixas("megasena", faixas=[(1,20),(21,40),(41,60)])

# Frequência de pares consecutivos por sorteio
# Mega-Sena: {0: 1679, 1: 1061, 2: 248, 3: 27, 4: 1}
consec = distribuicao_consecutivos("megasena")

# Quadrante de uma dezena no volante 10×6
q = quadrante(35)   # → 3  (colunas 1-5, linhas 4-6)

# Frequência de quantos quadrantes distintos por sorteio
dist_q = distribuicao_quadrantes("megasena")
# {4: 1423, 3: 1289, 2: 274, ...}

# Frequência do máximo de repetições de dígito final por sorteio
dist_f = distribuicao_finais("megasena")
# {2: 1842, 1: 734, 3: 358, ...}
```

**Quadrantes do volante (grade 10×6, 15 números cada):**

```text
col = (n-1) % 10 + 1      linha = (n-1) // 10 + 1
Q1: col ≤ 5, linha ≤ 3  →  01-05, 11-15, 21-25
Q2: col > 5, linha ≤ 3  →  06-10, 16-20, 26-30
Q3: col ≤ 5, linha > 3  →  31-35, 41-45, 51-55
Q4: col > 5, linha > 3  →  36-40, 46-50, 56-60
```

---

### `analysis/correlation.py`

```python
from analysis.correlation import pares_correlacionados, trios_frequentes

# Pares ordenados por lift (co-ocorrência observada / esperada)
pares = pares_correlacionados("megasena", min_sorteios=200)
# list[dict{par, observado, esperado, lift, pct_sorteios}]
# Lift > 1 → saem juntos mais que o acaso

# Trios mais frequentes
trios = trios_frequentes("megasena", top_n=20)
# list[dict{trio, contagem, pct_sorteios}]
```

**Fórmula do lift:**

```text
lift(A,B) = P(A∩B) / (P(A) × P(B)) = freq_observada / freq_esperada
```

---

### `analysis/generator.py`

```python
from analysis.generator import gerar_jogo, gerar_multiplos_jogos

jogo  = gerar_jogo("megasena", tamanho=6, estrategia="balanceado")
jogos = gerar_multiplos_jogos("megasena", quantidade=5, tamanho=6, estrategia="balanceado")
```

**Estratégias:**

| Estratégia | Composição |
| --- | --- |
| `balanceado` | ~50% dezenas quentes + ~25% atrasadas + ~25% frias |
| `quente` | Pool dos 20 números com maior frequência histórica |
| `frio` | Pool dos 20 números com menor frequência histórica |
| `atrasado` | Pool retornado por `numeros_atrasados(loteria, fator=1.2)` (se insuficiente para o tamanho pedido, recorre a todos os números) |
| `aleatorio` | Seleção aleatória pura (baseline de comparação) |

**Filtros aplicados (`_valido()` — até 1.000 tentativas por jogo):**

| Função | Regra | Condição |
| --- | --- | --- |
| `_soma_ok` | `abs(soma - média) ≤ desvio × 1.2` | Apenas no tamanho natural do sorteio |
| `_paridade_ok` | Par/ímpar entre as 3 combinações mais comuns históricas | Apenas no tamanho natural do sorteio |
| `_consecutivos_ok` | Sem sequência de 3+ números consecutivos | Ignorado se `len(dezenas) > 20` |
| `_quadrantes_ok` | Cobertura de ≥ 3 dos 4 quadrantes do volante | Sempre aplicado |
| `_finais_ok` | Máx 2 dezenas com o mesmo dígito final | Ignorado se `len(dezenas) > 20` |

O parâmetro `tamanho` aceita qualquer valor entre `LOTERIAS_LIMITES[loteria][0]` e
`LOTERIAS_LIMITES[loteria][1]`. Em `gerar_multiplos_jogos()`, a quantidade de jogos únicos
solicitada é limitada por `math.comb(len(pool), tamanho)`.

---

### `analysis/heatmap.py`

```python
from analysis.heatmap import matriz_coocorrencia, matriz_como_grade

# Dicionário esparso de co-ocorrências
matriz = matriz_coocorrencia("megasena")
# dict{(a, b): contagem} com a < b

# Grade densa para visualização (Plotly Heatmap)
nums, grade = matriz_como_grade("megasena")
# nums: list[int], grade: list[list[int]]
```

---

### `analysis/repeticoes.py`

```python
from analysis.repeticoes import (
    distribuicao_repeticoes, media_repeticoes,
    numeros_com_mais_repeticoes, serie_temporal_repeticoes,
)

# Mega-Sena: {0: 1567, 1: 1174, 2: 248, 3: 24, 4: 1, 5: 1}
dist = distribuicao_repeticoes("megasena")

# ~0.58 repetições por concurso na Mega-Sena
media = media_repeticoes("megasena")

mais_rep = numeros_com_mais_repeticoes("megasena", top_n=10)

# Média móvel ao longo do tempo
serie = serie_temporal_repeticoes("megasena", janela=50)
```

---

### `analysis/sazonal.py`

```python
from analysis.sazonal import (
    frequencia_por_mes, frequencia_por_dia_semana,
    sorteios_por_mes, numeros_mais_sazonais,
)

# Taxa de aparição por mês normalizada pelo volume de sorteios
por_mes = frequencia_por_mes("megasena")
# dict{mes_label: dict{numero: taxa}}

por_dia = frequencia_por_dia_semana("megasena")

# Números com maior variação sazonal
sazonais = numeros_mais_sazonais("megasena", top_n=10)
# list[dict{numero, desvio_sazonal, media_taxa, mes_pico}]
```

---

### `analysis/backtest.py`

```python
from analysis.backtest import backtest

resultado = backtest(
    loteria="megasena",
    estrategia="balanceado",
    janela_historico=200,       # sorteios anteriores usados para gerar cada jogo
    ultimos_n_concursos=100,    # quantos concursos testar
    seed=42,
)

resultado["estrategia_stats"]["media"]   # média de acertos da estratégia
resultado["aleatorio_stats"]["media"]    # baseline aleatório
resultado["vantagem"]                    # diferença (estratégia - aleatório)
resultado["detalhes"]                    # list por concurso: jogo, real, acertos
```

**Resultado típico (Mega-Sena, 100 concursos, balanceado):**
- Estratégia: **0.59 acertos/jogo** | Aleatório: **0.55 acertos/jogo** | Vantagem: **+0.04**

---

### `analysis/extrapolacao.py`

Dois enfoques de extrapolação sobre a série histórica:

**1. Por posição (`extrapolar_proximos`)** — trata cada posição do sorteio (1ª menor,
2ª menor, ...) como sequência temporal e combina 6 métodos via mediana.

```python
from analysis.extrapolacao import extrapolar_proximos, validar_extrapolacao

resultado = extrapolar_proximos("megasena", ultimos_n=500)
# list[dict] por posição:
# {posicao, metodos: {nome: valor}, mediana, sugestao, media_historica, desvio_historico}

mae = validar_extrapolacao("megasena", ultimos_n_treino=400, ultimos_n_teste=50)
```

| Método | MAE (Mega-Sena) |
| --- | --- |
| Regressão Linear | 6.79 |
| Regressão Polinomial (grau 3) | 6.86 |
| Média Móvel (10) | 7.07 |
| Suavização Exponencial (α=0.3) | 7.38 |
| Autorregressão AR(5) | 7.44 |
| FFT (5 harmônicos) | 31.75 |

A **sugestão final** é a mediana entre todos os métodos. O FFT apresenta MAE alto porque
oscilações harmônicas amplificam com dados aleatórios.

**2. Por quantidade de dezenas escolhida (`extrapolar`)** — permite escolher quantas
dezenas o jogo terá (qualquer N dentro de `LOTERIAS_LIMITES`). Constrói N séries via
**interpolação por quantis** (`series_por_quantil`): cada sorteio é tratado como amostra da
função quantil daquele concurso, interpolada em N percentis `(j+0.5)/N`. Quando
`N == tamanho do sorteio`, recupera exatamente as séries por posição.

```python
from analysis.extrapolacao import extrapolar, extrapolar_polinomial, METODOS

res = extrapolar("megasena", n_dezenas=10, metodo="spline", ultimos_n=500, lam=50.0)
# {posicoes: [{posicao, serie, ajuste, extrapolado, r2,
#              media_historica, desvio_historico, **extras}],
#  jogo_sugerido: list[int],  # N inteiros únicos, crescentes, dentro da faixa
#  n_dezenas, metodo, params, n_min, n_max, n_treino}

# Atalho retrocompatível (adiciona chave "grau"):
res = extrapolar_polinomial("megasena", n_dezenas=10, grau=3)
```

Cada método é uma função `fit(y, **params) -> (proximo, ajuste, extras)`, registrada em
`METODOS`:

| `metodo` | Função | Técnica | Parâmetro |
| --- | --- | --- | --- |
| `polinomial` | `_fit_polinomial` | Regressão polinomial (`polyfit`) | `grau` (3) |
| `lsq` | `_fit_lsq` | Mínimos quadrados (`lstsq`, base de Vandermonde) | `grau` (1) |
| `lowess` | `_fit_lowess` | Regressão local ponderada (tricúbica), janela contígua limitada a `MAX_LOWESS_N = 1000` | `frac` (0.3) |
| `spline` | `_fit_spline` | Suavizador de Whittaker (penalidade na 2ª diferença) | `lam` (50.0) |
| `huber` | `_fit_huber` | Regressão robusta de Huber (IRLS) | `delta` (1.35) |
| `mm_linear` | `_fit_mm_linear` | Média móvel + reta sobre o suavizado | `janela` (10) |

Helpers internos: `series_por_quantil` / `_series_quantil_raw` (séries por quantil),
`_dezenas_unicas` (força N inteiros únicos na faixa), `_solve_pentadiagonal` (Cholesky em
banda O(n) usado pela spline — evita o solve denso O(n³)). Tudo em **numpy puro**, sem
`scipy`/`statsmodels`/`sklearn`.

> Nas séries reais o R² fica próximo de 0: as séries por quantil são quase estacionárias,
> então todos os métodos convergem para perto da média histórica de cada quantil. São
> descritivos, não preditivos.

---

### `analysis/conferidor.py`

```python
from analysis.conferidor import conferir_jogo, estatisticas_conferencia

resultados = conferir_jogo("megasena", [5, 10, 23, 37, 42, 53], ultimos_n=100)
# list[dict] ordenada do mais recente ao mais antigo:
# {concurso, data, dezenas, acertos: list[int], n_acertos: int}

stats = estatisticas_conferencia(resultados, tamanho_jogo=6)
# {total_concursos, media_acertos, melhor_resultado: dict, distribuicao: {n: count}}
```

---

### `analysis/chisquare.py`

Teste formal de uniformidade e z-score por número. Não usa `scipy` — implementa
a aproximação de Wilson-Hilferty para o p-value.

```python
from analysis.chisquare import teste_uniformidade, zscore_numeros

# Qui-quadrado de uniformidade
# H0: todas as dezenas têm a mesma probabilidade (loteria justa)
resultado = teste_uniformidade("megasena")
# {chi2, graus_liberdade, p_valor, freq_esperada, n_numeros,
#  total_sorteios, total_dezenas, uniforme: bool}

resultado = teste_uniformidade("megasena", ultimos_n=500)  # janela recente

# Z-score por número (modelo binomial)
# |z| > 2 → atípico a 95%; |z| > 3 → atípico a 99.7%
zscores = zscore_numeros("megasena")
# list[dict{numero, frequencia, freq_esperada, zscore, nivel}]
# ordenada por |zscore| decrescente
```

**Interpretação do p-value:**
- `p ≥ 0.05` → não rejeita H0 → distribuição compatível com uniformidade
- `p < 0.05` → rejeita H0 → desvio estatisticamente significativo

---

### `analysis/valor_esperado.py`

Probabilidades exatas via distribuição hipergeométrica e análise de break-even por jackpot.

```python
from analysis.valor_esperado import (
    probabilidades_por_tier,
    jackpot_break_even,
    estatisticas_premio,
    historico_premio_principal,
    curva_ev_jackpot,
)

# Probabilidade exata de cada faixa de prêmio
tiers = probabilidades_por_tier("megasena")
# list[dict{acertos, probabilidade, odds, prob_pct}]

# Jackpot mínimo para E[retorno] >= custo da aposta (estimativa conservadora)
be = jackpot_break_even("megasena")  # ~ R$ 100 milhões

# Estatísticas históricas do prêmio principal
stats = estatisticas_premio("megasena")
# {custo_aposta, probabilidade_principal, odds_principal,
#  jackpot_break_even, premios_com_ganhador, acumulados_historicos, ev_medio_sena}

# Série histórica de prêmios por concurso
hist = historico_premio_principal("megasena")

# Curva de valor esperado em função do jackpot (para gráfico)
curva = curva_ev_jackpot("megasena", n_pontos=50)
# list[dict{jackpot, ev_sena}]
```

**Configuração por loteria** (`_CONFIG` em `valor_esperado.py`):

| Chave | pool | sorteadas | custo (R$) | tiers |
| --- | --- | --- | --- | --- |
| `megasena` | 60 | 6 | 5,00 | 6, 5, 4 |
| `lotofacil` | 25 | 15 | 3,00 | 15–11 |
| `quina` | 80 | 5 | 2,50 | 5, 4, 3, 2 |
| `lotomania` | 100 | 20 | 3,00 | 20–16, 0 |
| `duplasena` | 50 | 6 | 3,00 | 6, 5, 4, 3 |
| `timemania` | 80 | 7 | 5,00 | 7–3 |
| `diadesorte` | 31 | 7 | 2,50 | 7–4 |
| `supersete` | 10 | 7 | 2,50 | 7–3 |

---

## Dashboard

```bash
source venv/bin/activate
streamlit run dashboard.py
# Acesse: http://localhost:8501
```

### Abas

| Aba | Conteúdo |
| --- | --- |
| 📊 Frequência | Ranking de dezenas, evolução por período (teclado), tabelas top/bot 10 |
| ⏳ Atraso (Gaps) | Gap atual por número, atrasados acima da média, estatísticas individuais (teclado, seleção única) |
| 📐 Distribuição | Paridade, histograma de somas, décadas, consecutivos |
| 🔗 Correlações | Top 30 pares por lift, tabela, trios mais frequentes |
| 🎲 Gerar Jogos | 5 estratégias, slider de dezenas (min→max por loteria), 5 filtros estatísticos |
| 🗺️ Mapa de Pares | Heatmap 60×60, distribuição de repetições, média móvel |
| 📅 Sazonalidade | Frequência por mês e dia da semana (teclado), números mais sazonais |
| 🔬 Avançado | Backtest configurável, extrapolação (6 métodos + MAE), qui-quadrado, valor esperado |
| 🎯 Conferidor | Jogo digitado no teclado → acertos por concurso histórico, distribuição, tabela filtrável |
| 🔍 Concurso | Análise detalhada de um concurso específico (quentes/frias, repetições, soma, paridade) |
| ⚙️ Gerenciar | Status de todas as loterias, coleta incremental/completa, limpar dados, console ao vivo |

### Sub-abas de 🔬 Avançado

| Sub-aba | Módulo / chamada |
| --- | --- |
| 📈 Backtest de Estratégias | `analysis/backtest.py` |
| 🔭 Extrapolação por Posição | `extrapolar_proximos` (6 métodos + MAE) |
| 📊 Extrapolação Polinomial | `extrapolar(..., "polinomial")` |
| 📏 Mínimos Quadrados (LSQ) | `extrapolar(..., "lsq")` |
| 🌐 LOWESS / LOESS | `extrapolar(..., "lowess")` |
| 〰️ Spline Suavizante | `extrapolar(..., "spline")` |
| 🛡️ Regressão Robusta | `extrapolar(..., "huber")` |
| 📉 Média Móvel + Linear | `extrapolar(..., "mm_linear")` |
| 📐 Qualidade Estatística | `analysis/chisquare.py` |
| 💰 Valor Esperado | `analysis/valor_esperado.py` |

As 6 sub-abas de extrapolação por quantidade de dezenas compartilham os helpers
`_controles_extrap`, `_mostrar_extrap` e `_render_aba_extrap` (em `dashboard.py`) — cada uma
deixa o usuário escolher a quantidade de dezenas, a janela de treino e os parâmetros do
método, e traz uma breve descrição da técnica.

### Sub-abas de ⚙️ Gerenciar

> **Controle de acesso:** a aba **Gerenciar** é desabilitada por padrão e só habilita ações
> administrativas quando a variável de ambiente `APOSTA_ENABLE_ADMIN` está definida como
> `1`, `true` ou `yes` antes de iniciar o dashboard.

| Sub-aba | Função |
| --- | --- |
| Atualizar | Coleta incremental com console ao vivo |
| Refazer Download | Apaga e baixa tudo novamente (`--completo`, confirmação em 2 etapas via `confirm_refazer`) |
| Limpar Dados | Remove sorteios do banco (confirmação em 2 etapas via `confirm_limpar`) |

**Estado da coleta em background (`_get_bg_state`):**

Compartilhado entre reruns via `@st.cache_resource` (não usa `st.session_state`, pois
threads sem `ScriptRunContext` não conseguem acessá-lo). Retorna
`(threading.Lock(), {"collecting": False, "lines": collections.deque(maxlen=500), "returncode": None})`.

### Controles globais (sidebar)

- **Loteria:** seletor das loterias com dados coletados
- **Últimos N concursos:** slider para filtrar a janela de análise (afeta todas as abas)

Métricas exibidas:

| Métrica | Valor | Origem |
| --- | --- | --- |
| Concursos na base | contagem | `contar_concursos` (SQL) |
| Último concurso | número + **data** no `delta` | `ultimo_concurso_salvo` + `carregar_sorteios(...)[-1]["data"]` |
| Prêmio estimado do próximo | valor + concurso/data no `delta` | `info_proximo_concurso` (**API ao vivo**) |

As duas últimas usam `delta` do `st.metric` com `delta_color="off"` e `delta_arrow="off"`:
o `delta` serve de linha secundária cinza, sem a seta e a cor de variação que apareceriam
por padrão e não fariam sentido para uma data ou um número de concurso.

**Prêmio do próximo concurso** — `_proximo_concurso(loteria)` em `dashboard.py` envolve
`info_proximo_concurso` com `@st.cache_data(ttl=1800, show_spinner=False)`: uma consulta a
cada 30 min por loteria. Envolve tudo em `try/except` devolvendo `None`, e a métrica só é
renderizada se houver valor — **sem rede ou com a API fora, ela desaparece e o resto do
dashboard segue normal**. É o único ponto do dashboard que depende de rede em tempo de
renderização; ver a justificativa do timeout curto em `info_proximo_concurso`.

`_fmt_premio(valor)` escolhe a escala porque os prêmios variam muito entre loterias
(Dia de Sorte ~R$ 300 mil, Mega-Sena ~R$ 150 mi):

| Faixa | Formato | Exemplo |
| --- | --- | --- |
| `≥ 1e6` | `R$ X,Y mi` | `R$ 150,0 mi` |
| `< 1e6` | `R$ N mil` | `R$ 300 mil` |

### Teclado de dezenas (componente CCv2)

Entrada de dezenas para análise. Substitui os `st.multiselect`/`st.selectbox` que existiam
nesses pontos — um dropdown de até 100 opções era ruim de usar, e uma versão feita com
`st.columns` + `st.button` não atende ao requisito de tamanho fixo (botões nativos esticam
com o container) nem à resposta imediata (cada tecla causava um rerun).

Componente inline `st.components.v2.component("aposta_teclado_numerico", ...)`, registrado
**uma vez** no nível de módulo (linha ~794 de `dashboard.py`) — registrar dentro da função
de montagem re-registraria o nome a cada instância.

```python
_teclado_numerico(
    key_prefix: str,          # também é a key do componente
    min_num: int,
    max_num: int,
    qtd_alvo: int | None = None,   # None = seleção livre; 1 = seleção única (substitui)
    default: list[int] | None = None,
) -> list[int]                     # dezenas escolhidas, ordenadas e sanitizadas
```

**Divisão de responsabilidade**

| Camada | Responsabilidade |
| --- | --- |
| JS (componente) | Buffer do dígito em digitação, teclas, chips, mensagens de erro |
| Python | Fonte da verdade da lista de dezenas; sanitiza o que desce e o que sobe |

O buffer nunca chega ao Python: teclar não dispara rerun (~90 ms para dois dígitos, contra
~1 s por tecla na versão com `st.button`). Só mudanças na lista chamam
`setStateValue("dezenas", [...])`, o que reroda o script.

**`_sanitizar_dezenas(valores, min_num, max_num, qtd_alvo)`** roda nos dois sentidos —
mantém apenas inteiros únicos na faixa, ordenados, limitados a `qtd_alvo`. É o que impede
valor inválido de chegar em `conferir_jogo`/`estatisticas_gap` quando se troca de loteria
(ex.: dezena 55 selecionada na Mega-Sena some ao passar para a Lotofácil, que vai só até 25).
`[]` é preservado como escolha legítima (usuário limpou tudo); só cai no `default` quando o
componente ainda não tem estado nenhum.

**Geometria** — constantes `_TECLADO_TECLA_W/H`, `_TECLADO_GAP`, `_TECLADO_PAD` derivam
`_TECLADO_LARGURA`, passada como `width=` na montagem. Layout de numpad real via
`grid-template-areas`: `0` dupla-largura, Enter ocupando duas linhas, `⌫`/`C` como
modificadoras. Cores por variáveis `--st-*` (acompanha o tema, incluindo dentro do
shadow root de `isolate_styles=True`).

**Detalhes de implementação**

- Estado por instância num `WeakMap` indexado por `parentElement` — várias instâncias
  coexistem sem colidir (5 teclados montados na página).
- Handlers atribuídos por `onclick =` (idempotente entre renders, não acumula listener).
- `onkeydown` no elemento raiz com `tabindex`, não em `document`: o teclado físico só age
  no teclado focado, sem conflito entre instâncias.
- Chips construídos com `createElement` + `replaceChildren`, nunca sobrescrevendo o
  `innerHTML` da raiz (que carrega o HTML injetado pelo Streamlit).

**Pontos de uso**

| Aba | `key_prefix` | `qtd_alvo` |
| --- | --- | --- |
| 📊 Frequência (evolução por período) | `freq_acompanhar` | livre |
| ⏳ Atraso (Gaps) | `gap_num` | 1 (substitui) |
| 📅 Sazonalidade (por mês) | `sazonal_mes_nums` | livre |
| 📅 Sazonalidade (dia da semana) | `sazonal_dia_nums` | livre |
| 🎯 Conferidor | `conf_dezenas` | tamanho do sorteio |

> Na Sazonalidade as colunas são `[2, 1]` (não `[3, 1]`): com `[3, 1]` a coluna ficaria
> com ~235 px e cortaria o teclado de 268 px.

**Faixa por loteria — não presuma 1–60**

`min_num`/`max_num` vêm sempre das dezenas presentes no histórico, nunca fixos:

| Loteria | Faixa real | Dezenas por sorteio |
| --- | --- | --- |
| `megasena` | 1–60 | 6 |
| `lotofacil` | 1–25 | 15 |
| `quina` | 1–80 | 5 |
| `lotomania` | **0**–99 | 20 |
| `duplasena` | 1–50 | 6 |
| `timemania` | 1–80 | 7 |
| `diadesorte` | 1–31 | 7 |
| `supersete` | **0**–9 | 7 |

Lotomania e Super Sete começam em **0** — daí o teclado receber `min_num` em vez de assumir 1.

> **Limitação conhecida (Super Sete):** as 7 colunas podem repetir o mesmo dígito (ex.: `3`
> em duas colunas), mas o teclado exige dezenas distintas. É anterior ao teclado — o
> `st.multiselect` original tinha a mesma restrição — e o Conferidor não cobre esse caso.

### Identidade visual e configuração (`.streamlit/config.toml`)

Definida no topo de `dashboard.py` (logo após `st.set_page_config`) e em `.streamlit/config.toml`:

- `[theme]` — tema dark do Streamlit (`primaryColor`, fundos, fonte).
- `[server]` — `address = "127.0.0.1"`, `headless = true`, `runOnSave = false`,
  `enableCORS = true`, `enableXsrfProtection = true`.
- `[client]` — `showErrorDetails = "none"` (não expõe tracebacks na UI).
- `[browser]` — `gatherUsageStats = false`.
- `LOTERIAS_CORES` — cor de marca por loteria; `COR_LOTERIA` é a cor da loteria ativa
  (definida após o seletor) e tinge cabeçalho, destaques e linhas-chave dos gráficos.
- Escalas de cor curadas e reutilizadas: `ESCALA_FREQ` (frequências), `ESCALA_QUENTE`
  (atraso/atenção), `ESCALA_DIV` (acima/abaixo de referência).
- Cores fixas de série: `COR_REF`, `COR_HIST`, `COR_AJUSTE`, `COR_ALERTA`.
- Template Plotly único `"aposta"` (fundo transparente) registrado via `pio.templates.default`
  e `px.defaults` — todos os gráficos herdam sem configuração por chamada.
- `_PLOT_CONFIG` oculta a barra de ferramentas do Plotly; CSS leve estiliza os cartões de métrica.
- `st.logo("assets/logo.svg")` exibe a marca no topo da sidebar.

---

## Funções de Storage (`collector/storage.py`)

```python
from collector.storage import (
    init_db,
    salvar_sorteio, salvar_sorteios,
    ultimo_concurso_salvo, contar_concursos,
    limpar_loteria,
)

# Garante criação da tabela sorteios e índices
init_db()

# Remove todos os sorteios de uma loteria; retorna linhas apagadas
removidos = limpar_loteria("megasena")
```

As conexões em `collector/storage.py` usam `@contextmanager` (`_connect()`), com
`PRAGMA journal_mode=WAL;`, `PRAGMA busy_timeout=30000;`, commit/rollback transacional e
fechamento explícito (`conn.close()`). Em `analysis/base.py`, `_carregar_sorteios_cached()`
usa `contextlib.closing(sqlite3.connect(db_path))` para fechamento explícito das leituras.

Após `limpar_loteria`, o dashboard invalida o cache LRU automaticamente
(via `_carregar_sorteios_cached.cache_clear()`).

---

## Testes e CI

- Suíte em `tests/` com **29 testes** usando `unittest` (`test_collector.py`,
  `test_analysis.py`, `test_dashboard.py`).
- Pipeline de integração contínua em `.github/workflows/ci.yml`.

```bash
python -m unittest discover -s tests -v
```

---

## Cache e Performance

`carregar_sorteios` usa `functools.lru_cache(maxsize=16)` internamente.
Na primeira chamada por loteria, carrega todos os registros do SQLite.
Chamadas subsequentes na mesma sessão Python retornam em cache.

| Operação | Tempo (Mega-Sena, 3021 concursos) |
| --- | --- |
| `carregar_sorteios` (1ª vez) | ~80ms |
| `carregar_sorteios` (cache) | <1ms |
| `gerar_multiplos_jogos` | ~110ms |
| `backtest` (100 concursos) | <100ms |
| `extrapolar_proximos` (500 sorteios) | ~50ms |
| `extrapolar` spline/huber/mm (N=20, hist. completo) | <0.2s |
| `extrapolar` lowess (N=20, hist. completo ~3000) | ~2s |
| `matriz_como_grade` | ~200ms |
| `info_proximo_concurso` (rede, 1ª vez) | ~0.3–1s (teto de 6s) |
| `_proximo_concurso` (cache, ttl 30 min) | <1ms |

O cache do `_proximo_concurso` é `st.cache_data(ttl=1800)`, não `lru_cache`: precisa expirar
para a estimativa acompanhar os sorteios novos. É a única chamada de rede em tempo de
renderização — em caso de falha devolve `None` em vez de propagar a exceção.

---

## Fluxo de Dados

```text
API Caixa (HTTPS)
    │
    ├─────────────────────────────────────────────┐
    │                                             │  histórico (coleta)
    │  próximo concurso (ao vivo)                 ▼
    │                                    collector/api.py    ← parse_sorteio() → Sorteio
    │                                             │
    │                                             ▼
    │                                    collector/storage.py ← salvar_sorteio() → SQLite
    │                                             │
    │                                             ▼
    │                                    analysis/base.py     ← carregar_sorteios() + lru_cache
    │                                             │
    │                                             ├── frequency.py
    │                                             ├── gaps.py
    │                                             ├── distribution.py  ← paridade, soma, consecutivos,
    │                                             │                       quadrantes, finais
    │                                             ├── correlation.py
    │                                             ├── heatmap.py
    │                                             ├── repeticoes.py
    │                                             ├── sazonal.py
    │                                             ├── backtest.py
    │                                             ├── extrapolacao.py
    │                                             ├── conferidor.py
    │                                             ├── chisquare.py
    │                                             ├── valor_esperado.py
    │                                             └── generator.py     ← 5 filtros estatísticos
    │                                                      │
    ▼                                                      ▼
info_proximo_concurso() ──────────────────────────►  dashboard.py   ← Streamlit + Plotly (11 abas)
  (st.cache_data ttl 30min, não passa pelo banco)
```

Duas entradas de dados independentes: o **histórico** vem do SQLite (coletado pela CLI) e
alimenta todas as análises; o **prêmio do próximo concurso** vem direto da API para a
sidebar, sem tocar no banco. Por isso a estimativa fica correta mesmo com o banco atrasado.

# Aposta Certa — Próximos Passos

Sugestões organizadas por área e complexidade. Cada item é independente — pode ser implementado em qualquer ordem.

---

## 1. Coleta de Dados

### 1.1 Coletar todas as loterias
**Complexidade:** Baixa | **Valor:** Alto

A infraestrutura já suporta todas as loterias. Basta executar:
```bash
python main.py coletar lotofacil
python main.py coletar quina
python main.py coletar lotomania
# ...
```
Cada loteria tem dezenas por jogo e universo de números diferentes —
as análises já se adaptam automaticamente ao tamanho do sorteio.

---

### 1.2 Atualização automática agendada
**Complexidade:** Baixa | **Valor:** Alto | **Status:** ✅ Implementado

A atualização incremental diária está implementada via **systemd timer**:
- `deploy/aposta-certa-update.timer` — agenda a execução diária às 21h30 (após os sorteios)
- `deploy/aposta-certa-update.service` — executa a coleta incremental com `--apenas-existentes`

Consulte `deploy/README.md` para instruções de instalação e operação.

---

### 1.3 Exportação de dados
**Complexidade:** Baixa | **Valor:** Médio

Adicionar subcomando `exportar` ao CLI:
```bash
python main.py exportar megasena --formato csv
python main.py exportar megasena --formato json --inicio 2020-01-01
```

Útil para integração com Excel, Power BI ou análises externas.

---

### 1.4 Coleta de dados de prêmios completos
**Complexidade:** Média | **Valor:** Médio

A API retorna `listaRateioPremio` com todos os rateios (4 acertos, 5 acertos, 6 acertos).
Atualmente só o 1º prêmio é salvo. Armazenar o rateio completo permite:
- Análise de retorno esperado por número de acertos
- Cálculo do valor esperado de uma aposta em função do acumulado
- Comparação histórica de prêmios por faixa

---

## 2. Análises Estatísticas

### 2.1 Teste qui-quadrado de uniformidade
**Complexidade:** Baixa | **Valor:** Alto | **Status:** ✅ Implementado

Verifica formalmente se as dezenas seguem distribuição uniforme
ou se algum número desvia significativamente do esperado.

Implementado em Python puro usando `math.erfc` em `analysis/chisquare.py` (sem dependência de `scipy`):
- H0: todos os números têm a mesma probabilidade
- p-value < 0.05 → rejeitar uniformidade

Resultado esperado: **p alto** (sem desvio significativo), confirmando que a loteria é justa.
Se p for baixo, indica anomalia que merece investigação.

---

### 2.2 Análise de valor esperado
**Complexidade:** Média | **Valor:** Alto

Calcula o valor esperado de uma aposta simples em função do prêmio acumulado:

```
E[retorno] = Σ (P(k acertos) × prêmio(k acertos)) - custo_aposta
```

Quando o acumulado é suficientemente alto, o valor esperado pode ficar positivo.
Permite responder: *"A partir de qual valor acumulado a aposta 'vale a pena' matematicamente?"*

Atualmente, `analysis/valor_esperado.py` utiliza apenas a faixa principal de premiação (`premios[0]`). O armazenamento e o cálculo com o rateio completo de todas as faixas permanecem no item 1.4.

---

### 2.3 Detecção de anomalias com z-score
**Complexidade:** Baixa | **Valor:** Médio

Para cada número, calcular o z-score da frequência atual em relação à média esperada.
Números com `|z| > 2` ou `|z| > 3` são estatisticamente atípicos no período analisado.

```python
z = (freq_observada - freq_esperada) / desvio_padrao_esperado
```

---

### 2.4 Análise de clusters de sorteios
**Complexidade:** Média | **Valor:** Médio

Agrupar sorteios semelhantes usando K-Means ou DBSCAN nas dezenas sorteadas.
Responde: *"Existem 'perfis' de sorteio que se repetem?"*

Cada cluster representa um padrão: sorteios com números baixos, altos, distribuídos, etc.
Útil para visualizar como o espaço de sorteios está distribuído historicamente.

---

### 2.5 Modelo de Machine Learning supervisionado
**Complexidade:** Alta | **Valor:** Experimental

Treinar um modelo que, dado o histórico dos últimos N sorteios, tenta prever
quais números têm maior probabilidade de sair.

Abordagens possíveis:
- **Gradient Boosting (XGBoost/LightGBM):** para cada número, prever probabilidade de aparição
- **LSTM (rede neural recorrente):** modelar a sequência temporal por posição
- **Random Forest:** classificação binária por número (sai / não sai)

> **Expectativa realista:** o modelo provavelmente não vai superar o aleatório de forma consistente
> (loterias são eventos independentes). O valor está no exercício de modelagem
> e na comparação com os métodos estatísticos simples via backtest.

---

### 2.6 Análise de dezenas quentes/frias por janela deslizante
**Complexidade:** Baixa | **Valor:** Médio

Calcular e visualizar a "temperatura" de cada número ao longo do tempo,
usando uma janela deslizante de 50 ou 100 sorteios.
Permite ver quando um número "esquentou" ou "esfriou" recentemente
em relação à sua média histórica de longo prazo.

---

### 2.7 Sistemas de apostas com cobertura garantida (wheeling)
**Complexidade:** Média | **Valor:** Alto

Um *wheeling system* é um conjunto de jogos construído de forma que,
se K números específicos saírem, pelo menos um dos jogos gerados terá X acertos garantidos.

Exemplo: escolher 10 números e gerar jogos que garantam ao menos 4 acertos
se 6 dos 10 números saírem — com custo mínimo de apostas.

Algoritmos: covering design, busca heurística, ILP (programação linear inteira).

---

## 3. Dashboard

### 3.1 Comparação entre loterias
**Complexidade:** Média | **Valor:** Médio

Adicionar uma aba que exibe estatísticas lado a lado para duas loterias selecionadas.
Útil para comparar comportamento de distribuição, gaps médios e acumulação entre loterias diferentes.

---

### 3.2 Conferidor de apostas
**Complexidade:** Baixa | **Valor:** Alto

Input de um jogo do usuário → verificar contra os últimos N concursos,
mostrando quantos acertos em cada sorteio e o histórico de prêmios que teria recebido.

```
Seu jogo: [05, 10, 23, 37, 42, 53]
Concurso 3016: 2 acertos (10, 53)
Concurso 3015: 1 acerto (10)
...
```

---

### 3.3 Alertas de números atrasados
**Complexidade:** Baixa | **Valor:** Médio

Exibir notificação no dashboard quando algum número atingir um gap
que exceda X vezes o desvio padrão do seu gap médio histórico.
Configurável pelo usuário.

---

### 3.4 Exportar jogos gerados para PDF
**Complexidade:** Baixa | **Valor:** Médio

Botão "Exportar" na aba Gerar Jogos que produz um PDF formatado
com os jogos gerados, a estratégia utilizada e as estatísticas de referência.

Biblioteca: `reportlab` ou `weasyprint`.

---

### 3.5 Página de análise de um concurso específico
**Complexidade:** Média | **Valor:** Alto

Input de número do concurso → exibir:
- As dezenas sorteadas com destaque de quentes/frias/atrasadas no momento
- Quantas repetições do sorteio anterior
- Posição de cada dezena no ranking histórico
- Soma e avaliação de paridade
- Se havia acumulado e valor

---

### 3.6 Layout responsivo / mobile
**Complexidade:** Média | **Valor:** Médio

Streamlit tem suporte limitado a responsividade. Para melhorar a experiência mobile:
- Reorganizar colunas para empilhar em telas pequenas
- Reduzir tamanho padrão dos gráficos
- Adicionar `st.set_page_config(layout="centered")` para mobile

---

## 4. Infraestrutura

### 4.1 Docker + docker-compose
**Complexidade:** Baixa | **Valor:** Alto

Empacotar a aplicação em container para facilitar deploy e reprodutibilidade:

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
CMD ["streamlit", "run", "dashboard.py", "--server.port=8501"]
```

```yaml
# docker-compose.yml
services:
  app:
    build: .
    ports: ["8501:8501"]
    volumes: ["./data:/app/data"]
  collector:
    build: .
    command: python main.py coletar megasena --incremental
    volumes: ["./data:/app/data"]
```

---

### 4.2 API REST com FastAPI
**Complexidade:** Média | **Valor:** Alto

Expor as análises via HTTP para integração com outros sistemas ou apps mobile:

```
GET /api/sorteios/{loteria}?limit=10
GET /api/frequencia/{loteria}
GET /api/gaps/{loteria}
GET /api/gerar/{loteria}?estrategia=balanceado&quantidade=5
GET /api/extrapolacao/{loteria}
```

Permite construir um app mobile (Flutter/React Native) consumindo a mesma base de dados.

---

### 4.3 Testes automatizados
**Complexidade:** Média | **Valor:** Alto | **Status:** ✅ Implementado

Implementados via `unittest` (29 testes) com pipeline de CI em `.github/workflows/ci.yml`:

```text
tests/
├── test_collector.py   # testes do coletor e armazenamento
├── test_analysis.py    # testes dos módulos de análise estatística
└── test_dashboard.py   # testes de integração do dashboard
```

Execução local:
```bash
venv/bin/python -m unittest discover -s tests -v
```

---

### 4.4 Migração para PostgreSQL
**Complexidade:** Média | **Valor:** Médio

Para escalar para múltiplos usuários simultâneos ou deploy em servidor:
- Trocar SQLite por PostgreSQL
- Usar SQLAlchemy como ORM (abstrair o banco)
- Adicionar connection pooling

SQLite é adequado para uso local/single-user; PostgreSQL para produção.

---

### 4.5 Cache distribuído com Redis
**Complexidade:** Alta | **Valor:** Médio (apenas se escalar para multi-usuário)

Substituir o `lru_cache` em memória por Redis para compartilhar cache entre
múltiplas instâncias do Streamlit. Relevante apenas se houver deploy em produção
com múltiplos workers.

---

## 5. Prioridades Sugeridas

Organizando os itens por relação custo/benefício para as próximas implementações:

| Prioridade | Item | Status |
|---|---|---|
| ✅ Feito | 1.1 Coletar todas as loterias | `coletar-todas` + `--loterias` no CLI |
| ✅ Feito | 1.2 Atualização automática | `deploy/aposta-certa-update.timer` + `deploy/aposta-certa-update.service` + flag `--apenas-existentes` |
| ✅ Feito | 3.2 Conferidor de apostas | Aba 🎯 Conferidor no dashboard |
| ✅ Feito | Gerenciador de dados | Aba ⚙️ Gerenciar: status, coleta, limpar, refazer |
| ✅ Feito | Dezenas por jogo configuráveis | Slider min→max no gerador (limites oficiais por loteria) |
| ✅ Feito | 2.1 Teste qui-quadrado | `analysis/chisquare.py` — sub-aba "📐 Qualidade Estatística" em Avançado |
| ✅ Feito | 2.2 Valor esperado | `analysis/valor_esperado.py` (`premios[0]`) — sub-aba "💰 Valor Esperado" em Avançado |
| ✅ Feito | 2.3 Z-score por número | `zscore_numeros` em `analysis/chisquare.py` |
| ✅ Feito | 3.5 Análise por concurso | Aba "🔍 Concurso" no dashboard |
| ✅ Feito | 4.3 Testes automatizados | `tests/test_collector.py`, `tests/test_analysis.py`, `tests/test_dashboard.py` (29 testes via `unittest`) + CI |
| 🥉 Baixa | 4.1 Docker | Facilita deploy mas não agrega análise |
| 🥉 Baixa | 2.5 Machine Learning | Alto esforço, resultado provavelmente marginal |

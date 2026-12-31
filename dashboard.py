import collections
import copy
import os
import subprocess
import sys
import threading
from pathlib import Path

import streamlit as st
import plotly.graph_objects as go
import plotly.express as px
import plotly.io as pio
import pandas as pd

from collector.storage import contar_concursos, ultimo_concurso_salvo, limpar_loteria
from collector.api import info_proximo_concurso
from collector.models import LOTERIAS, LOTERIAS_LIMITES
from analysis.base import carregar_sorteios, _carregar_sorteios_cached
from analysis.frequency import ranking_dezenas, frequencia_por_periodo
from analysis.gaps import gaps_atuais, estatisticas_gap, numeros_atrasados
from analysis.distribution import (
    distribuicao_paridade,
    estatisticas_soma,
    distribuicao_faixas,
    distribuicao_consecutivos,
)
from analysis.correlation import pares_correlacionados, trios_frequentes
from analysis.generator import gerar_multiplos_jogos
from analysis.heatmap import matriz_como_grade
from analysis.repeticoes import (
    distribuicao_repeticoes,
    media_repeticoes,
    numeros_com_mais_repeticoes,
    serie_temporal_repeticoes,
)
from analysis.sazonal import (
    frequencia_por_mes,
    frequencia_por_dia_semana,
    sorteios_por_mes,
    sorteios_por_dia_semana,
    numeros_mais_sazonais,
)
from analysis.backtest import backtest
from analysis.extrapolacao import (
    extrapolar_proximos, validar_extrapolacao, extrapolar_polinomial, extrapolar,
)
from analysis.conferidor import conferir_jogo, estatisticas_conferencia
from analysis.chisquare import teste_uniformidade, zscore_numeros
from analysis.valor_esperado import (
    probabilidades_por_tier,
    estatisticas_premio,
    curva_ev_jackpot,
    _CONFIG as _EV_CONFIG,
)

st.set_page_config(
    page_title="Aposta Certa",
    page_icon="🎰",
    layout="wide",
)

# ── Identidade visual ─────────────────────────────────────────────────────────
# Cor de marca por loteria (tons inspirados nas identidades oficiais da Caixa).
LOTERIAS_CORES = {
    "megasena":   "#1bbf7a",
    "lotofacil":  "#b0319e",
    "quina":      "#4b3bd6",
    "lotomania":  "#f5821f",
    "duplasena":  "#c0392b",
    "timemania":  "#16b06a",
    "diadesorte": "#d39a2d",
    "supersete":  "#9bcb3c",
}

# Escalas de cor curadas, usadas de forma consistente em todos os gráficos.
ESCALA_FREQ = "Tealgrn"   # contagens/frequências (quanto mais escuro, maior)
ESCALA_QUENTE = "OrRd"    # atraso/atenção (gaps, MAE, desvios)
ESCALA_DIV = "RdYlGn"     # acima/abaixo de uma referência (lift, acertos)

# Cores fixas para séries pontuais.
COR_REF = "#8a93a6"       # médias, referências, série "aleatória"
COR_HIST = "#9db4d4"      # série histórica (pontos)
COR_AJUSTE = "#e8833a"    # linha de ajuste/modelo
COR_ALERTA = "#e0556b"    # break-even, ±3σ, limites críticos

_PLOT_CONFIG = {"displayModeBar": False}

# Template Plotly único: fundo transparente para fundir com o tema do Streamlit.
_tpl = copy.deepcopy(pio.templates["plotly_dark"])
_tpl.layout.paper_bgcolor = "rgba(0,0,0,0)"
_tpl.layout.plot_bgcolor = "rgba(0,0,0,0)"
_tpl.layout.font.family = "sans-serif"
_tpl.layout.font.color = "#cfd5e1"
_tpl.layout.colorway = ["#1bbf7a", "#4b3bd6", "#f5821f", "#b0319e", "#d39a2d", "#9bcb3c"]
_tpl.layout.margin = dict(l=50, r=24, t=56, b=44)
_tpl.layout.title.x = 0.0
_tpl.layout.title.font.size = 16
pio.templates["aposta"] = _tpl
pio.templates.default = "aposta"
px.defaults.template = "aposta"
px.defaults.color_continuous_scale = ESCALA_FREQ

# CSS leve: cartões de métrica e refinos de espaçamento.
st.markdown(
    """
    <style>
      [data-testid="stMetric"] {
        background: #171b23;
        border: 1px solid #262b36;
        border-radius: 12px;
        padding: 14px 16px;
      }
      [data-testid="stMetricLabel"] { opacity: .65; }
      [data-testid="stMetricValue"] { font-weight: 700; }
      .stTabs [data-baseweb="tab-list"] { gap: 4px; }
      .stTabs [data-baseweb="tab"] { border-radius: 8px 8px 0 0; }
      div[data-testid="stSidebarUserContent"] { padding-top: 8px; }
    </style>
    """,
    unsafe_allow_html=True,
)

# ── Coleta em background (estado compartilhado) ───────────────────────────────
# Usamos um dict Python puro protegido por Lock (persistido via cache_resource
# entre reruns do Streamlit) para comunicação com o thread de background.
# st.session_state não é acessível de threads sem ScriptRunContext.


@st.cache_resource
def _get_bg_state() -> tuple[threading.Lock, dict]:
    return threading.Lock(), {
        "collecting": False,
        "lines": collections.deque(maxlen=500),
        "returncode": None,
    }


_bg_lock, _bg = _get_bg_state()

# Inicializa apenas os estados de UI que pertencem ao session_state
if "confirm_limpar" not in st.session_state:
    st.session_state["confirm_limpar"] = None
if "confirm_refazer" not in st.session_state:
    st.session_state["confirm_refazer"] = None

_PYTHON = sys.executable
_MAIN = str(Path(__file__).parent / "main.py")
_LOGO = str(Path(__file__).parent / "assets" / "logo.svg")

# Logo da marca (topo da sidebar e do app).
try:
    st.logo(_LOGO, size="large")
except Exception:
    pass


def _admin_enabled() -> bool:
    return os.environ.get("APOSTA_ENABLE_ADMIN", "").strip().lower() in ("1", "true", "yes")


def _run_cmd(cmd: list[str]) -> bool:
    if "--loterias" in cmd:
        idx = cmd.index("--loterias")
        for arg in cmd[idx + 1:]:
            if arg not in LOTERIAS:
                raise ValueError(f"Loteria inválida: {arg!r}")

    bg_lock, bg = _bg_lock, _bg
    with bg_lock:
        if bg["collecting"]:
            return False
        bg["collecting"] = True
        bg["lines"].clear()
        bg["returncode"] = None

    def _worker():
        proc = None
        rc = None
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
                bufsize=1,
            )
            if proc.stdout is not None:
                for line in proc.stdout:
                    with bg_lock:
                        bg["lines"].append(line.rstrip())
            rc = proc.wait(timeout=10)
        except Exception as exc:
            with bg_lock:
                bg["lines"].append(f"[erro] {exc}")
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                    rc = proc.wait(timeout=5)
                except Exception:
                    try:
                        proc.kill()
                        rc = proc.wait(timeout=5)
                    except Exception:
                        rc = -1
            elif proc is not None:
                rc = proc.returncode
            else:
                rc = -1
        finally:
            if proc is not None and proc.stdout is not None:
                try:
                    proc.stdout.close()
                except Exception:
                    pass
            with bg_lock:
                bg["collecting"] = False
                bg["returncode"] = rc
                _carregar_sorteios_cached.cache_clear()

    threading.Thread(target=_worker, daemon=True).start()
    return True


def _collecting() -> bool:
    with _bg_lock:
        return bool(_bg["collecting"])

# ── Próximo concurso (dado ao vivo da API) ────────────────────────────────────


@st.cache_data(ttl=1800, show_spinner=False)
def _proximo_concurso(loteria: str) -> dict | None:
    """Prêmio estimado do próximo concurso. Vem da API, não do banco — o valor muda
    a cada sorteio, independente de quando foi a última coleta.

    Falha em silêncio (sem rede / API fora): a métrica só não aparece, o dashboard
    continua funcionando normalmente com os dados locais."""
    try:
        return info_proximo_concurso(loteria)
    except Exception:
        return None


def _fmt_premio(valor: float) -> str:
    """R$ 150,0 mi / R$ 300 mil — os prêmios vão de centenas de milhares a centenas
    de milhões, então a escala é escolhida pelo tamanho do valor."""
    if valor >= 1e6:
        return f"R$ {valor / 1e6:.1f} mi".replace(".", ",")
    return f"R$ {valor / 1e3:,.0f} mil".replace(",", ".")


# ── Sidebar ──────────────────────────────────────────────────────────────────

with st.sidebar:
    st.caption("Análise estatística de loterias da Caixa")

    loterias_disponiveis = {
        k: v for k, v in LOTERIAS.items() if contar_concursos(k) > 0
    }

    if not loterias_disponiveis:
        st.error("Nenhum dado coletado. Execute:\n```\npython main.py coletar megasena\n```")
        st.stop()

    loteria = st.selectbox(
        "Loteria",
        options=list(loterias_disponiveis.keys()),
        format_func=lambda k: loterias_disponiveis[k],
    )

    # Cor de marca da loteria ativa — usada como destaque em gráficos e cabeçalho.
    COR_LOTERIA = LOTERIAS_CORES.get(loteria, "#1bbf7a")

    total_concursos = contar_concursos(loteria)
    ultimo = ultimo_concurso_salvo(loteria)

    # Sorteios vêm ordenados por concurso, então o último da lista é o mais recente.
    sorteios_loteria = carregar_sorteios(loteria)
    data_ultimo = sorteios_loteria[-1]["data"] if sorteios_loteria else None

    st.metric("Concursos na base", total_concursos)
    st.metric(
        "Último concurso",
        ultimo,
        delta=data_ultimo.strftime("%d/%m/%Y") if data_ultimo else None,
        delta_color="off",
        delta_arrow="off",
    )

    prox = _proximo_concurso(loteria)
    if prox and prox["valor_estimado"]:
        legenda = []
        if prox["concurso"]:
            legenda.append(f"Concurso {prox['concurso']}")
        if prox["data"]:
            legenda.append(prox["data"].strftime("%d/%m/%Y"))
        st.metric(
            "Prêmio estimado do próximo",
            _fmt_premio(prox["valor_estimado"]),
            delta=" · ".join(legenda) or None,
            delta_color="off",
            delta_arrow="off",
            help="Estimativa oficial da Caixa para o próximo sorteio, consultada na API "
                 "em tempo real — não depende da última coleta do banco.",
        )

    st.divider()
    if total_concursos > 50:
        ultimos_n = st.slider(
            "Considerar apenas os últimos N concursos",
            min_value=50,
            max_value=total_concursos,
            value=total_concursos,
            step=50,
            help="Filtra a janela de análise. Use valores menores para capturar tendências recentes.",
        )
    else:
        ultimos_n = total_concursos

# ── Helpers de extrapolação (compartilhados pelas sub-abas) ───────────────────

_AVISO_EXTRAP = (
    "Loterias são independentes — estes ajustes descrevem a tendência da série "
    "histórica, não preveem o resultado. Use como referência complementar."
)


def _controles_extrap(key_prefix: str):
    """Controles comuns: quantidade de dezenas e janela de treino."""
    pmin, pmax = LOTERIAS_LIMITES.get(loteria, (6, 6))
    c1, c2 = st.columns(2)
    with c1:
        if pmin == pmax:
            n = pmin
            st.metric("Dezenas no jogo", n)
        else:
            n = st.slider(
                "Dezenas no jogo", pmin, pmax, pmin, key=f"{key_prefix}_n",
                help=f"Quantas dezenas o jogo terá. Mínimo {pmin}, máximo {pmax} (regra da Caixa).",
            )
    with c2:
        if total_concursos > 100:
            un = st.slider(
                "Últimos N sorteios", 100, total_concursos, min(500, total_concursos),
                step=100, key=f"{key_prefix}_un",
                help="Janela de histórico usada para ajustar cada modelo.",
            )
        else:
            un = total_concursos
            st.metric("Últimos N sorteios", un)
    return int(n), int(un)


def _mostrar_extrap(res: dict, key_prefix: str):
    """Renderiza jogo sugerido, tabela por posição e gráficos de uma extrapolação."""
    jogo = res["jogo_sugerido"]
    jogo_fmt = "  ".join(f"**{n:02d}**" for n in jogo)
    st.success(f"Jogo sugerido ({res['n_dezenas']} dezenas): {jogo_fmt}")
    st.caption(f"Soma: {sum(jogo)} · Treinado em {res['n_treino']} concursos")

    pos = res["posicoes"]
    df = pd.DataFrame([
        {
            "Posição": p["posicao"],
            "Extrapolado": p["extrapolado"],
            "Média histórica": p["media_historica"],
            "Desvio": p["desvio_historico"],
            "R²": p["r2"],
        }
        for p in pos
    ])
    st.dataframe(df, width='stretch', hide_index=True)

    st.markdown("**Valor extrapolado por posição**")
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=[p["posicao"] for p in pos], y=[p["extrapolado"] for p in pos],
        mode="lines+markers", name="Extrapolado", line=dict(width=3, color=COR_LOTERIA),
    ))
    fig.add_trace(go.Scatter(
        x=[p["posicao"] for p in pos], y=[p["media_historica"] for p in pos],
        mode="lines", name="Média histórica", line=dict(width=1, dash="dot", color=COR_REF),
    ))
    fig.update_layout(
        xaxis_title="Posição (quantil)", yaxis_title="Dezena", height=320,
        xaxis=dict(tickmode="linear", dtick=1),
    )
    st.plotly_chart(fig, width='stretch', config=_PLOT_CONFIG)

    st.markdown("**Ajuste por posição**")
    sel = st.selectbox(
        "Posição", [p["posicao"] for p in pos], key=f"{key_prefix}_sel",
        help="Veja a série temporal de uma posição com o modelo ajustado e o ponto extrapolado.",
    )
    p = pos[sel - 1]
    xh = list(range(len(p["serie"])))
    fd = go.Figure()
    fd.add_trace(go.Scatter(
        x=xh, y=p["serie"], mode="markers", name="Série histórica",
        marker=dict(size=4, color=COR_HIST),
    ))
    fd.add_trace(go.Scatter(
        x=xh, y=p["ajuste"], mode="lines", name="Ajuste", line=dict(width=2, color=COR_AJUSTE),
    ))
    fd.add_trace(go.Scatter(
        x=[len(p["serie"])], y=[p["extrapolado"]], mode="markers",
        name="Extrapolado", marker=dict(size=12, color=COR_LOTERIA, symbol="star"),
    ))
    fd.update_layout(
        xaxis_title="Índice do sorteio (janela de treino)", yaxis_title="Valor",
        height=320,
    )
    st.plotly_chart(fd, width='stretch', config=_PLOT_CONFIG)
    st.caption(f"R² do ajuste nesta posição: {p['r2']}")


def _render_aba_extrap(key, titulo, descricao, metodo, param_fn=None):
    """Monta uma sub-aba de extrapolação completa para `metodo`.

    `param_fn(key)` renderiza controles específicos do método e devolve um dict de
    parâmetros repassados a `extrapolar`."""
    st.subheader(titulo)
    st.markdown(descricao)

    n, un = _controles_extrap(key)
    params = param_fn(key) if param_fn else {}

    if st.button("Extrapolar", type="primary", key=f"btn_{key}"):
        st.session_state[f"res_{key}"] = (
            loteria, extrapolar(loteria, n, metodo, ultimos_n=un, **params)
        )

    cached = st.session_state.get(f"res_{key}")
    if cached and cached[0] == loteria:
        _mostrar_extrap(cached[1], key)
    elif cached:
        st.info("A loteria selecionada mudou — clique em **Extrapolar** novamente.")


# ── Teclado numérico (componente CCv2) ────────────────────────────────────────
# Teclado físico de dezenas, com tamanho fixo em pixels — idêntico em todos os
# módulos, independente da largura da coluna onde é montado. O buffer de dígitos
# vive no JS, então as teclas respondem sem rerun do Streamlit; só a lista de
# dezenas escolhidas volta para o Python (via estado do componente).

_TECLADO_TECLA_W = 56
_TECLADO_TECLA_H = 46
_TECLADO_GAP = 6
_TECLADO_PAD = 12
# 4 colunas de teclas + gaps + padding + bordas.
_TECLADO_GRID_W = 4 * _TECLADO_TECLA_W + 3 * _TECLADO_GAP
_TECLADO_LARGURA = _TECLADO_GRID_W + 2 * _TECLADO_PAD + 6

_TECLADO_HTML = """
<div class="kb" tabindex="0">
  <div class="kb-lcd">
    <span class="kb-display">--</span>
    <span class="kb-contador"></span>
  </div>
  <div class="kb-grid">
    <button type="button" data-k="7" style="grid-area:k7">7</button>
    <button type="button" data-k="8" style="grid-area:k8">8</button>
    <button type="button" data-k="9" style="grid-area:k9">9</button>
    <button type="button" data-k="bs" class="kb-mod" style="grid-area:kbs"
            title="Apagar último dígito">&#9003;</button>
    <button type="button" data-k="4" style="grid-area:k4">4</button>
    <button type="button" data-k="5" style="grid-area:k5">5</button>
    <button type="button" data-k="6" style="grid-area:k6">6</button>
    <button type="button" data-k="c" class="kb-mod" style="grid-area:kc"
            title="Limpar o dígito em digitação">C</button>
    <button type="button" data-k="1" style="grid-area:k1">1</button>
    <button type="button" data-k="2" style="grid-area:k2">2</button>
    <button type="button" data-k="3" style="grid-area:k3">3</button>
    <button type="button" data-k="ent" class="kb-ent" style="grid-area:kent"
            title="Inserir dezena"><span>&#9166;</span><small>inserir</small></button>
    <button type="button" data-k="0" style="grid-area:k0">0</button>
  </div>
  <div class="kb-erro"></div>
  <div class="kb-chips"></div>
  <button type="button" data-k="limpar" class="kb-limpar">Limpar tudo</button>
</div>
"""

_TECLADO_CSS = """
.kb {
  width: %(grid_w)dpx;
  padding: %(pad)dpx;
  box-sizing: content-box;
  background: var(--st-secondary-background-color);
  border: 1px solid var(--st-border-color);
  border-radius: 12px;
  font-family: var(--st-font);
  outline: none;
}
.kb:focus-visible { border-color: var(--st-primary-color); }

.kb-lcd {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  height: 38px;
  margin-bottom: %(gap)dpx;
  padding: 0 10px;
  box-sizing: border-box;
  background: var(--st-code-background-color);
  border: 1px solid var(--st-border-color);
  border-radius: 6px;
  box-shadow: inset 0 2px 4px rgba(0,0,0,.28);
}
.kb-display {
  font-family: var(--st-code-font);
  font-size: 22px;
  font-weight: 700;
  letter-spacing: 2px;
  line-height: 38px;
  color: var(--st-text-color);
}
.kb-contador {
  font-size: 11px;
  opacity: .65;
  color: var(--st-text-color);
}

.kb-grid {
  display: grid;
  grid-template-columns: repeat(4, %(key_w)dpx);
  grid-auto-rows: %(key_h)dpx;
  gap: %(gap)dpx;
  grid-template-areas:
    "k7 k8 k9 kbs"
    "k4 k5 k6 kc"
    "k1 k2 k3 kent"
    "k0 k0 k0 kent";
}

.kb-grid button {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 1px;
  font-family: var(--st-code-font);
  font-size: 18px;
  font-weight: 600;
  color: var(--st-text-color);
  cursor: pointer;
  border: 1px solid var(--st-border-color);
  border-radius: 7px;
  background:
    linear-gradient(180deg, rgba(255,255,255,.11), rgba(255,255,255,0) 60%%),
    var(--st-background-color);
  box-shadow: 0 3px 0 rgba(0,0,0,.34), 0 4px 6px rgba(0,0,0,.22);
  transition: transform .04s ease, box-shadow .04s ease, filter .12s ease;
  -webkit-user-select: none;
  user-select: none;
}
.kb-grid button:hover:not(:disabled) { filter: brightness(1.18); }
.kb-grid button:active:not(:disabled) {
  transform: translateY(3px);
  box-shadow: 0 0 0 rgba(0,0,0,.34), 0 1px 2px rgba(0,0,0,.22);
}
.kb-grid button:disabled {
  opacity: .38;
  cursor: not-allowed;
  box-shadow: none;
}
.kb-grid button.kb-mod {
  font-size: 15px;
  background:
    linear-gradient(180deg, rgba(255,255,255,.07), rgba(255,255,255,0) 60%%),
    var(--st-secondary-background-color);
}
.kb-grid button.kb-ent {
  color: #fff;
  border-color: transparent;
  background:
    linear-gradient(180deg, rgba(255,255,255,.20), rgba(255,255,255,0) 60%%),
    var(--st-primary-color);
}
.kb-grid button.kb-ent span { font-size: 20px; line-height: 1; }
.kb-grid button.kb-ent small {
  font-family: var(--st-font);
  font-size: 9px;
  font-weight: 600;
  letter-spacing: .4px;
  text-transform: uppercase;
  opacity: .9;
}

.kb-erro {
  min-height: 15px;
  margin-top: 6px;
  font-size: 11px;
  line-height: 15px;
  color: var(--st-red-color);
}

.kb-chips { display: flex; flex-wrap: wrap; gap: 4px; }
.kb-chips:not(:empty) { margin-top: 2px; }
.kb-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 6px;
  font-family: var(--st-code-font);
  font-size: 12px;
  font-weight: 700;
  color: var(--st-text-color);
  background: var(--st-background-color);
  border: 1px solid var(--st-border-color);
  border-radius: 5px;
}
.kb-chip button {
  padding: 0;
  font-size: 12px;
  line-height: 1;
  color: var(--st-text-color);
  cursor: pointer;
  background: none;
  border: 0;
  opacity: .6;
}
.kb-chip button:hover { opacity: 1; color: var(--st-red-color); }

.kb-limpar {
  width: 100%%;
  margin-top: 6px;
  padding: 4px 0;
  font-family: var(--st-font);
  font-size: 11px;
  color: var(--st-text-color);
  cursor: pointer;
  background: transparent;
  border: 1px solid var(--st-border-color);
  border-radius: 6px;
}
.kb-limpar:hover { border-color: var(--st-red-color); color: var(--st-red-color); }
.kb-limpar[hidden] { display: none; }
""" % {
    "grid_w": _TECLADO_GRID_W,
    "pad": _TECLADO_PAD,
    "gap": _TECLADO_GAP,
    "key_w": _TECLADO_TECLA_W,
    "key_h": _TECLADO_TECLA_H,
}

_TECLADO_JS = """
const estados = new WeakMap()

export default function (component) {
  const { data, parentElement, setStateValue } = component

  const raiz = parentElement.querySelector(".kb")
  if (!raiz) return

  const minNum = Number(data?.min ?? 1)
  const maxNum = Number(data?.max ?? 60)
  const alvo = data?.alvo == null ? null : Number(data.alvo)
  const maxDigitos = String(maxNum).length

  // O Python é a fonte da verdade da lista; o buffer é local do componente.
  let sel = Array.isArray(data?.dezenas) ? data.dezenas.map(Number) : []

  let estado = estados.get(parentElement)
  if (!estado) {
    estado = { buffer: "", erro: "" }
    estados.set(parentElement, estado)
  }

  const display = raiz.querySelector(".kb-display")
  const contador = raiz.querySelector(".kb-contador")
  const erroEl = raiz.querySelector(".kb-erro")
  const chipsEl = raiz.querySelector(".kb-chips")
  const limparEl = raiz.querySelector(".kb-limpar")

  const pad = (n) => String(n).padStart(2, "0")
  // Com alvo 1 o teclado troca a dezena escolhida em vez de bloquear.
  const bloqueado = () => alvo != null && alvo > 1 && sel.length >= alvo

  function publicar() {
    setStateValue("dezenas", sel.slice())
  }

  function desenhar() {
    display.textContent = estado.buffer === "" ? "--" : estado.buffer
    contador.textContent =
      alvo == null
        ? sel.length + " escolhida(s)"
        : sel.length + " de " + alvo
    erroEl.textContent = estado.erro

    raiz.querySelectorAll(".kb-grid button").forEach((b) => {
      const k = b.dataset.k
      const eDigito = /^[0-9]$/.test(k)
      b.disabled = bloqueado() && (eDigito || k === "ent")
    })

    chipsEl.replaceChildren()
    sel.forEach((n) => {
      const chip = document.createElement("span")
      chip.className = "kb-chip"
      chip.append(document.createTextNode(pad(n)))
      const x = document.createElement("button")
      x.type = "button"
      x.textContent = "\\u2715"
      x.title = "Remover " + pad(n)
      x.onclick = () => {
        sel = sel.filter((v) => v !== n)
        estado.erro = ""
        desenhar()
        publicar()
      }
      chip.append(x)
      chipsEl.append(chip)
    })
    limparEl.hidden = sel.length === 0
  }

  function digitar(d) {
    if (bloqueado()) return
    if (estado.buffer.length >= maxDigitos) return
    estado.buffer += d
    estado.erro = ""
    desenhar()
  }

  function inserir() {
    const buf = estado.buffer
    estado.buffer = ""
    if (buf === "") {
      estado.erro = ""
      desenhar()
      return
    }
    const n = parseInt(buf, 10)
    if (Number.isNaN(n) || n < minNum || n > maxNum) {
      estado.erro = "Digite um número entre " + minNum + " e " + maxNum + "."
      desenhar()
      return
    }
    if (sel.includes(n)) {
      estado.erro = pad(n) + " já foi selecionado."
      desenhar()
      return
    }
    if (alvo === 1) {
      sel = [n]           // seleção única: substitui
    } else if (bloqueado()) {
      estado.erro = "Você já selecionou " + alvo + " dezenas."
      desenhar()
      return
    } else {
      sel = sel.concat(n).sort((a, b) => a - b)
    }
    estado.erro = ""
    desenhar()
    publicar()
  }

  raiz.querySelectorAll(".kb-grid button").forEach((b) => {
    const k = b.dataset.k
    b.onclick = () => {
      if (/^[0-9]$/.test(k)) digitar(k)
      else if (k === "bs") { estado.buffer = estado.buffer.slice(0, -1); estado.erro = ""; desenhar() }
      else if (k === "c") { estado.buffer = ""; estado.erro = ""; desenhar() }
      else if (k === "ent") inserir()
    }
  })

  limparEl.onclick = () => {
    sel = []
    estado.buffer = ""
    estado.erro = ""
    desenhar()
    publicar()
  }

  // Teclado físico: só age quando este teclado está focado, para não haver
  // conflito entre as várias instâncias montadas na mesma página.
  raiz.onkeydown = (e) => {
    if (/^[0-9]$/.test(e.key)) { digitar(e.key); e.preventDefault() }
    else if (e.key === "Backspace") { estado.buffer = estado.buffer.slice(0, -1); estado.erro = ""; desenhar(); e.preventDefault() }
    else if (e.key === "Enter") { inserir(); e.preventDefault() }
    else if (e.key === "Escape" || e.key === "Delete") { estado.buffer = ""; estado.erro = ""; desenhar(); e.preventDefault() }
  }

  desenhar()

  return () => { estados.delete(parentElement) }
}
"""

_TECLADO = st.components.v2.component(
    "aposta_teclado_numerico",
    html=_TECLADO_HTML,
    css=_TECLADO_CSS,
    js=_TECLADO_JS,
)


def _sanitizar_dezenas(
    valores, min_num: int, max_num: int, qtd_alvo: int | None
) -> list[int]:
    """Mantém só inteiros únicos dentro da faixa, ordenados e limitados a `qtd_alvo`.
    Roda também no que volta do componente — a análise nunca recebe valor inválido
    (ex.: seleção antiga que sobrou ao trocar de loteria)."""
    limpo: list[int] = []
    for v in valores or []:
        try:
            n = int(v)
        except (TypeError, ValueError):
            continue
        if min_num <= n <= max_num and n not in limpo:
            limpo.append(n)
    limpo.sort()
    if qtd_alvo is not None:
        limpo = limpo[:qtd_alvo]
    return limpo


def _teclado_numerico(
    key_prefix: str,
    min_num: int,
    max_num: int,
    qtd_alvo: int | None = None,
    default: list[int] | None = None,
) -> list[int]:
    """Monta o teclado de dezenas e devolve as dezenas escolhidas, já sanitizadas.

    `qtd_alvo=None` é seleção livre; `qtd_alvo=1` faz o teclado substituir a dezena
    a cada inserção (seleção única)."""
    estado = st.session_state.get(key_prefix)
    if estado is None:
        guardadas = None
    elif isinstance(estado, dict):
        guardadas = estado.get("dezenas")
    else:
        guardadas = getattr(estado, "dezenas", None)

    # `[]` é escolha legítima do usuário (limpou tudo) — só cai no default se
    # o componente ainda não tem estado nenhum.
    if guardadas is None:
        guardadas = list(default) if default else []

    atual = _sanitizar_dezenas(guardadas, min_num, max_num, qtd_alvo)

    res = _TECLADO(
        key=key_prefix,
        data={"min": min_num, "max": max_num, "alvo": qtd_alvo, "dezenas": atual},
        width=_TECLADO_LARGURA,
        on_dezenas_change=lambda: None,
    )

    devolvidas = getattr(res, "dezenas", None)
    if devolvidas is None:
        devolvidas = atual
    return _sanitizar_dezenas(devolvidas, min_num, max_num, qtd_alvo)


# ── Cabeçalho principal ───────────────────────────────────────────────────────

st.markdown(
    f"""
    <div style="display:flex;align-items:center;gap:14px;
                border-left:5px solid {COR_LOTERIA};
                padding:4px 0 4px 16px;margin:0 0 10px 0;">
      <span style="font-size:34px;line-height:1;">🎰</span>
      <div>
        <div style="font-size:26px;font-weight:700;line-height:1.15;">Aposta Certa</div>
        <div style="opacity:.6;font-size:14px;">
          {loterias_disponiveis[loteria]} · {total_concursos} concursos · análise estatística
        </div>
      </div>
    </div>
    """,
    unsafe_allow_html=True,
)

# ── Tabs ─────────────────────────────────────────────────────────────────────

tab_freq, tab_gaps, tab_dist, tab_corr, tab_gen, tab_mapa, tab_sazonal, tab_avancado, tab_conf, tab_concurso, tab_ger = st.tabs([
    "📊 Frequência",
    "⏳ Atraso (Gaps)",
    "📐 Distribuição",
    "🔗 Correlações",
    "🎲 Gerar Jogos",
    "🗺️ Mapa de Pares",
    "📅 Sazonalidade",
    "🔬 Avançado",
    "🎯 Conferidor",
    "🔍 Concurso",
    "⚙️ Gerenciar",
])

# ── Tab 1: Frequência ─────────────────────────────────────────────────────────

with tab_freq:
    st.header("Frequência de Dezenas")

    ranking = ranking_dezenas(loteria, ultimos_n if ultimos_n < total_concursos else None)
    df = pd.DataFrame(ranking, columns=["numero", "contagem", "percentual"])
    df = df.sort_values("numero")

    fig = px.bar(
        df,
        x="numero",
        y="contagem",
        color="contagem",
        color_continuous_scale=ESCALA_FREQ,
        labels={"numero": "Número", "contagem": "Vezes sorteado"},
        title=f"Frequência de cada dezena — {loterias_disponiveis[loteria]} (últimos {ultimos_n} concursos)",
    )
    fig.update_layout(coloraxis_showscale=False, height=400)
    st.plotly_chart(fig, width='stretch', config=_PLOT_CONFIG)

    col1, col2 = st.columns(2)

    with col1:
        st.subheader("🔥 Top 10 mais sorteados")
        top10 = df.nlargest(10, "contagem")[["numero", "contagem", "percentual"]]
        top10.columns = ["Número", "Vezes", "% sorteios"]
        st.dataframe(top10.reset_index(drop=True), width='stretch')

    with col2:
        st.subheader("🧊 Top 10 menos sorteados")
        bot10 = df.nsmallest(10, "contagem")[["numero", "contagem", "percentual"]]
        bot10.columns = ["Número", "Vezes", "% sorteios"]
        st.dataframe(bot10.reset_index(drop=True), width='stretch')

    st.subheader("Evolução da frequência por período (janelas de 100 concursos)")
    periodos = frequencia_por_periodo(loteria, janela=100)
    todos_nums = sorted({n for s in carregar_sorteios(loteria) for n in s["dezenas"]})
    periodo_labels = list(periodos.keys())

    st.caption(
        "Digite números para acompanhar a frequência deles ao longo do tempo. "
        "Útil para ver se um número 'esfriou' em períodos recentes."
    )
    num_selecionados = _teclado_numerico(
        "freq_acompanhar", min(todos_nums), max(todos_nums),
        default=sorted(df.nlargest(5, "contagem")["numero"].tolist()),
    )

    if num_selecionados:
        fig2 = go.Figure()
        for num in num_selecionados:
            y = [periodos[p].get(num, 0) for p in periodo_labels]
            fig2.add_trace(go.Scatter(x=periodo_labels, y=y, mode="lines+markers", name=str(num)))
        fig2.update_layout(
            xaxis_title="Período (concursos)",
            yaxis_title="Aparições",
            height=350,
            xaxis_tickangle=-45,
        )
        st.plotly_chart(fig2, width='stretch', config=_PLOT_CONFIG)

# ── Tab 2: Gaps ───────────────────────────────────────────────────────────────

with tab_gaps:
    st.header("Atraso por Número (Gaps)")

    gaps = gaps_atuais(loteria)
    df_gaps = pd.DataFrame(gaps)

    fig = px.bar(
        df_gaps.sort_values("numero"),
        x="numero",
        y="gap",
        color="gap",
        color_continuous_scale=ESCALA_QUENTE,
        labels={"numero": "Número", "gap": "Concursos sem sair"},
        title="Gap atual de cada número",
    )
    fig.update_layout(coloraxis_showscale=False, height=400)
    st.plotly_chart(fig, width='stretch', config=_PLOT_CONFIG)

    col1, col2 = st.columns(2)

    with col1:
        st.subheader("⏰ Mais atrasados")
        atrasados = numeros_atrasados(loteria, fator=1.2)
        if atrasados:
            df_at = pd.DataFrame(atrasados)
            df_at.columns = ["Número", "Gap atual", "Gap médio", "Razão"]
            st.dataframe(df_at, width='stretch')
        else:
            st.info("Nenhum número com atraso acima de 1.2x o gap médio.")

    with col2:
        st.subheader("Estatísticas de gap por número")
        st.caption("Digite um número para ver o histórico completo de intervalos entre aparições.")
        nums_gap = sorted(df_gaps["numero"].tolist())
        gap_sel = _teclado_numerico(
            "gap_num", min(nums_gap), max(nums_gap),
            qtd_alvo=1, default=[nums_gap[0]],
        )
        if gap_sel:
            stats = estatisticas_gap(loteria, gap_sel[0])
            if stats:
                st.metric("Gap médio", f"{stats['gap_medio']:.1f} concursos")
                st.metric("Gap mínimo", stats["gap_min"])
                st.metric("Gap máximo", stats["gap_max"])
                st.metric("Desvio padrão", f"{stats['desvio_padrao']:.1f}")
                st.metric("Total de aparições", stats["total_aparicoes"])
        else:
            st.info("Digite um número para ver as estatísticas.")

# ── Tab 3: Distribuição ───────────────────────────────────────────────────────

with tab_dist:
    st.header("Distribuição dos Sorteios")

    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Paridade (Pares × Ímpares)")
        par_dist = distribuicao_paridade(loteria)
        labels = [f"{p}P / {i}I" for p, i in par_dist.keys()]
        values = list(par_dist.values())
        fig_par = px.pie(names=labels, values=values, title="Distribuição de pares e ímpares")
        fig_par.update_layout(height=350)
        st.plotly_chart(fig_par, width='stretch', config=_PLOT_CONFIG)

    with col2:
        st.subheader("Números Consecutivos por Sorteio")
        consec = distribuicao_consecutivos(loteria)
        df_consec = pd.DataFrame(
            [(k, v) for k, v in sorted(consec.items())],
            columns=["Consecutivos", "Frequência"],
        )
        fig_cons = px.bar(df_consec, x="Consecutivos", y="Frequência")
        fig_cons.update_layout(height=350)
        st.plotly_chart(fig_cons, width='stretch', config=_PLOT_CONFIG)

    st.subheader("Soma das Dezenas por Sorteio")
    stats_soma = estatisticas_soma(loteria)
    if stats_soma:
        sorteios = carregar_sorteios(loteria)
        somas = [sum(s["dezenas"]) for s in sorteios]

        fig_soma = px.histogram(
            x=somas,
            nbins=60,
            labels={"x": "Soma das dezenas", "y": "Frequência"},
            title="Histograma da soma das dezenas",
        )
        fig_soma.add_vline(x=stats_soma["media"], line_dash="dash", line_color=COR_REF,
                           annotation_text=f"Média: {stats_soma['media']}")
        fig_soma.add_vrect(
            x0=stats_soma["percentil_25"],
            x1=stats_soma["percentil_75"],
            fillcolor=COR_LOTERIA, opacity=0.12,
            annotation_text="50% central",
        )
        fig_soma.update_layout(height=380)
        st.plotly_chart(fig_soma, width='stretch', config=_PLOT_CONFIG)

        cols = st.columns(5)
        for col, (k, v) in zip(cols, stats_soma.items()):
            col.metric(k.replace("_", " ").title(), v)

    st.subheader("Distribuição por Décadas")
    faixas_dist = distribuicao_faixas(loteria)
    if faixas_dist:
        df_faixas = pd.DataFrame([
            {"Faixa": k, "Média por sorteio": v["media_por_sorteio"],
             "Mín": v["min"], "Máx": v["max"]}
            for k, v in faixas_dist.items()
        ])
        fig_faixas = px.bar(df_faixas, x="Faixa", y="Média por sorteio",
                            title="Média de números sorteados por faixa (décadas)")
        fig_faixas.update_layout(height=350)
        st.plotly_chart(fig_faixas, width='stretch', config=_PLOT_CONFIG)

# ── Tab 4: Correlações ────────────────────────────────────────────────────────

with tab_corr:
    st.header("Correlações entre Números")

    st.info(
        "**Lift > 1** indica que o par sai junto com frequência acima do esperado pelo acaso. "
        "Valores próximos de 1 indicam independência estatística."
    )

    col1, col2 = st.columns([2, 1])

    with col1:
        min_sorteios = min(200, total_concursos // 2)
        pares = pares_correlacionados(loteria, min_sorteios=min_sorteios)

        if pares:
            top_pares = pares[:30]
            df_pares = pd.DataFrame(top_pares)
            df_pares["par_label"] = df_pares["par"].apply(lambda p: f"{p[0]:02d}-{p[1]:02d}")

            fig_lift = px.bar(
                df_pares,
                x="par_label",
                y="lift",
                color="lift",
                color_continuous_scale=ESCALA_DIV,
                labels={"par_label": "Par", "lift": "Lift"},
                title="Top 30 pares com maior lift",
            )
            fig_lift.add_hline(y=1.0, line_dash="dash", line_color=COR_REF,
                               annotation_text="Independência (lift=1)")
            fig_lift.update_layout(coloraxis_showscale=False, height=400, xaxis_tickangle=-45)
            st.plotly_chart(fig_lift, width='stretch', config=_PLOT_CONFIG)
        else:
            st.warning(f"São necessários pelo menos {min_sorteios} concursos para análise de pares.")

    with col2:
        st.subheader("Tabela de pares")
        if pares:
            df_show = pd.DataFrame(pares[:20])
            df_show["par"] = df_show["par"].apply(lambda p: f"{p[0]}-{p[1]}")
            df_show = df_show[["par", "observado", "esperado", "lift"]]
            df_show.columns = ["Par", "Obs.", "Esp.", "Lift"]
            st.dataframe(df_show, width='stretch', height=400)

    st.subheader("Trios mais frequentes")
    trios = trios_frequentes(loteria, top_n=15)
    if trios:
        df_trios = pd.DataFrame(trios)
        df_trios["trio_label"] = df_trios["trio"].apply(lambda t: f"{t[0]:02d}-{t[1]:02d}-{t[2]:02d}")
        fig_trios = px.bar(
            df_trios,
            x="trio_label",
            y="contagem",
            labels={"trio_label": "Trio", "contagem": "Aparições"},
            title="Top 15 trios mais frequentes",
        )
        fig_trios.update_layout(height=350, xaxis_tickangle=-45)
        st.plotly_chart(fig_trios, width='stretch', config=_PLOT_CONFIG)

# ── Tab 5: Gerador ────────────────────────────────────────────────────────────

with tab_gen:
    st.header("Gerador de Jogos")

    st.info(
        "Os jogos são gerados com base nas análises estatísticas do histórico. "
        "Isso não garante acerto — loterias são aleatórias."
    )

    sorteios_ref = carregar_sorteios(loteria)
    min_dez, max_dez = LOTERIAS_LIMITES.get(loteria, (6, 6))

    col1, col2, col3 = st.columns(3)

    with col1:
        estrategia = st.selectbox(
            "Estratégia",
            options=["balanceado", "quente", "frio", "atrasado", "aleatorio"],
            format_func=lambda x: {
                "balanceado": "⚖️ Balanceado (quente + atrasado + frio)",
                "quente": "🔥 Quentes (maior frequência histórica)",
                "frio": "🧊 Frios (menor frequência histórica)",
                "atrasado": "⏳ Atrasados (gap acima da média)",
                "aleatorio": "🎲 Aleatório puro (baseline)",
            }[x],
            help=(
                "Balanceado: mistura números quentes, atrasados e neutros — recomendado. "
                "Quente: prioriza os mais frequentes no período selecionado. "
                "Frio: prioriza os menos frequentes no período selecionado. "
                "Atrasado: prioriza números com gap acima da média histórica. "
                "Aleatório: sem filtro — use como referência de comparação."
            ),
        )
    with col2:
        quantidade = st.number_input(
            "Quantidade de jogos",
            min_value=1,
            max_value=20,
            value=5,
            help="Número de jogos diferentes a gerar. Cada jogo usa a mesma estratégia com seleção aleatória entre os candidatos.",
        )
    with col3:
        if min_dez == max_dez:
            tamanho_jogo = min_dez
            st.metric("Dezenas por jogo", tamanho_jogo)
        else:
            tamanho_jogo = st.slider(
                "Dezenas por jogo",
                min_value=min_dez,
                max_value=max_dez,
                value=min_dez,
                help=f"Mínimo: {min_dez} | Máximo: {max_dez} (regra oficial da Caixa)",
            )

    if st.button("Gerar jogos", type="primary", width='stretch'):
        with st.spinner("Gerando..."):
            jogos = gerar_multiplos_jogos(
                loteria,
                quantidade=int(quantidade),
                tamanho=tamanho_jogo,
                estrategia=estrategia,
            )
        st.session_state["jogos_gerados"] = jogos
        st.session_state["jogos_loteria"] = loteria

    if "jogos_gerados" in st.session_state and st.session_state.get("jogos_loteria") == loteria:
        jogos = st.session_state["jogos_gerados"]
        stats_soma = estatisticas_soma(loteria)

        st.subheader("Jogos gerados")
        for i, jogo in enumerate(jogos, 1):
            soma = sum(jogo)
            dentro_faixa = (
                stats_soma["percentil_25"] <= soma <= stats_soma["percentil_75"]
                if stats_soma else True
            )
            flag = "✅" if dentro_faixa else "⚠️"
            dezenas_fmt = "  ".join(f"**{n:02d}**" for n in jogo)
            st.markdown(
                f"**Jogo {i}:** {dezenas_fmt} &nbsp;&nbsp; "
                f"Soma: `{soma}` {flag}",
                unsafe_allow_html=False,
            )

        if stats_soma:
            st.caption(
                f"✅ Soma dentro da faixa histórica central "
                f"({stats_soma['percentil_25']}–{stats_soma['percentil_75']}) | "
                f"⚠️ Soma fora da faixa"
            )

# ── Tab 6: Mapa de Pares ──────────────────────────────────────────────────────

with tab_mapa:
    st.header("Mapa de Co-ocorrência e Repetições")

    st.subheader("Heatmap de Co-ocorrência")
    st.caption("Cada célula mostra quantas vezes aquele par de números saiu junto. Diagonal = ausente.")

    with st.spinner("Calculando matriz..."):
        nums, grade = matriz_como_grade(loteria)

    fig_heat = go.Figure(data=go.Heatmap(
        z=grade,
        x=[str(n) for n in nums],
        y=[str(n) for n in nums],
        colorscale=ESCALA_FREQ,
        hoverongaps=False,
        hovertemplate="Par (%{x}, %{y}): %{z} co-ocorrências<extra></extra>",
    ))
    fig_heat.update_layout(
        height=600,
        xaxis=dict(tickfont=dict(size=9), dtick=1),
        yaxis=dict(tickfont=dict(size=9), dtick=1),
        title="Co-ocorrência entre pares de números",
    )
    st.plotly_chart(fig_heat, width='stretch', config=_PLOT_CONFIG)

    st.divider()
    st.subheader("Repetições entre Sorteios Consecutivos")

    col1, col2 = st.columns([1, 2])

    with col1:
        dist_rep = distribuicao_repeticoes(loteria)
        media_rep = media_repeticoes(loteria)
        st.metric("Média de repetições por sorteio", f"{media_rep:.2f}")

        df_rep = pd.DataFrame(
            [(k, v, round(v / sum(dist_rep.values()) * 100, 1))
             for k, v in sorted(dist_rep.items())],
            columns=["Repetições", "Sorteios", "%"],
        )
        st.dataframe(df_rep, width='stretch', hide_index=True)

    with col2:
        fig_rep = px.bar(
            df_rep, x="Repetições", y="Sorteios",
            title="Distribuição de dezenas repetidas entre sorteios consecutivos",
            color="Sorteios", color_continuous_scale=ESCALA_FREQ,
        )
        fig_rep.update_layout(coloraxis_showscale=False, height=300)
        st.plotly_chart(fig_rep, width='stretch', config=_PLOT_CONFIG)

    st.subheader("Evolução da média de repetições (janela 50 sorteios)")
    serie_rep = serie_temporal_repeticoes(loteria, janela=50)
    df_serie = pd.DataFrame(serie_rep)
    fig_serie = px.line(
        df_serie, x="concurso", y="media_movel",
        labels={"concurso": "Concurso", "media_movel": "Média de repetições"},
    )
    fig_serie.update_layout(height=300)
    st.plotly_chart(fig_serie, width='stretch', config=_PLOT_CONFIG)

    st.subheader("Números que mais se repetem entre sorteios consecutivos")
    mais_rep = numeros_com_mais_repeticoes(loteria, top_n=15)
    if mais_rep:
        df_mr = pd.DataFrame(mais_rep)
        df_mr.columns = ["Número", "Vezes repetido", "% sorteios"]
        fig_mr = px.bar(df_mr, x="Número", y="Vezes repetido",
                        color="Vezes repetido", color_continuous_scale=ESCALA_FREQ)
        fig_mr.update_layout(coloraxis_showscale=False, height=300)
        st.plotly_chart(fig_mr, width='stretch', config=_PLOT_CONFIG)

# ── Tab 7: Sazonalidade ───────────────────────────────────────────────────────

with tab_sazonal:
    st.header("Padrões Sazonais")
    st.info("Analisa se determinados números saem mais em certos meses ou dias da semana.")

    todos_nums_saz = sorted({n for s in carregar_sorteios(loteria) for n in s["dezenas"]})

    # --- Por mês ---
    st.subheader("Frequência por Mês")
    col1, col2 = st.columns([2, 1])

    with col2:
        st.caption("Digite números para comparar")
        nums_selecionados_mes = _teclado_numerico(
            "sazonal_mes_nums", min(todos_nums_saz), max(todos_nums_saz),
            default=sorted(todos_nums_saz)[:5],
        )

    with col1:
        por_mes = frequencia_por_mes(loteria)
        meses_labels = list(por_mes.keys())

        if nums_selecionados_mes:
            fig_mes = go.Figure()
            for num in nums_selecionados_mes:
                y = [por_mes[m].get(num, 0) for m in meses_labels]
                fig_mes.add_trace(go.Scatter(
                    x=meses_labels, y=y, mode="lines+markers", name=str(num)
                ))
            fig_mes.update_layout(
                xaxis_title="Mês", yaxis_title="Taxa (aparições / sorteios do mês)",
                height=350, title="Taxa de aparição por mês",
            )
            st.plotly_chart(fig_mes, width='stretch', config=_PLOT_CONFIG)

    vol_mes = sorteios_por_mes(loteria)
    df_vol = pd.DataFrame(
        [(m, v) for m, v in vol_mes.items()], columns=["Mês", "Sorteios"]
    )
    fig_vol = px.bar(df_vol, x="Mês", y="Sorteios",
                     title="Volume de sorteios por mês (histórico)")
    fig_vol.update_layout(height=250)
    st.plotly_chart(fig_vol, width='stretch', config=_PLOT_CONFIG)

    # --- Por dia da semana ---
    st.subheader("Frequência por Dia da Semana")
    col1, col2 = st.columns([2, 1])

    with col2:
        st.caption("Digite números para comparar")
        nums_selecionados_dia = _teclado_numerico(
            "sazonal_dia_nums", min(todos_nums_saz), max(todos_nums_saz),
            default=sorted(todos_nums_saz)[:5],
        )

    with col1:
        por_dia = frequencia_por_dia_semana(loteria)
        dias_labels = list(por_dia.keys())

        if nums_selecionados_dia and dias_labels:
            fig_dia = go.Figure()
            for num in nums_selecionados_dia:
                y = [por_dia[d].get(num, 0) for d in dias_labels]
                fig_dia.add_trace(go.Bar(name=str(num), x=dias_labels, y=y))
            fig_dia.update_layout(
                barmode="group", xaxis_title="Dia",
                yaxis_title="Taxa", height=350,
                title="Taxa de aparição por dia da semana",
            )
            st.plotly_chart(fig_dia, width='stretch', config=_PLOT_CONFIG)

    vol_dia = sorteios_por_dia_semana(loteria)
    df_dia = pd.DataFrame([(d, v) for d, v in vol_dia.items()], columns=["Dia", "Sorteios"])
    fig_vdia = px.bar(df_dia, x="Dia", y="Sorteios",
                      title="Volume de sorteios por dia da semana")
    fig_vdia.update_layout(height=250)
    st.plotly_chart(fig_vdia, width='stretch', config=_PLOT_CONFIG)

    # --- Números mais sazonais ---
    st.subheader("Números com Maior Variação Sazonal")
    st.caption("Desvio padrão das taxas mensais — alto desvio indica que o número sai mais em certos meses.")
    sazonais = numeros_mais_sazonais(loteria, top_n=15)
    if sazonais:
        df_saz = pd.DataFrame(sazonais)
        df_saz.columns = ["Número", "Desvio Sazonal", "Taxa Média", "Mês Pico"]
        st.dataframe(df_saz, width='stretch', hide_index=True)

# ── Tab 8: Avançado ───────────────────────────────────────────────────────────

with tab_avancado:
    st.header("Análises Avançadas")
    st.caption(f"⚠️ {_AVISO_EXTRAP}")

    (sub_bt, sub_ext, sub_poli, sub_lsq, sub_lowess, sub_spline,
     sub_huber, sub_mm, sub_chi, sub_ev) = st.tabs([
        "📈 Backtest de Estratégias",
        "🔭 Extrapolação por Posição",
        "📊 Extrapolação Polinomial",
        "📏 Mínimos Quadrados (LSQ)",
        "🌐 LOWESS / LOESS",
        "〰️ Spline Suavizante",
        "🛡️ Regressão Robusta",
        "📉 Média Móvel + Linear",
        "📐 Qualidade Estatística",
        "💰 Valor Esperado",
    ])

    # ── Backtest ──────────────────────────────────────────────────────────────
    with sub_bt:
        st.subheader("Backtest de Estratégias")
        st.info(
            "Simula cada estratégia nos últimos N concursos usando apenas dados anteriores a cada sorteio. "
            "Compara a média de acertos com uma estratégia aleatória (baseline)."
        )

        col1, col2, col3 = st.columns(3)
        with col1:
            bt_estrategia = st.selectbox(
                "Estratégia", ["balanceado", "quente", "frio", "atrasado", "aleatorio"],
                format_func=lambda x: {"balanceado": "⚖️ Balanceado", "quente": "🔥 Quente",
                                        "frio": "🧊 Frio", "atrasado": "⏳ Atrasado",
                                        "aleatorio": "🎲 Aleatório"}[x],
                key="bt_est",
                help=(
                    "Estratégia simulada em cada concurso usando apenas a janela de histórico anterior:\n\n"
                    "- **⚖️ Balanceado:** combina números entre os 20 mais frequentes (~50%), os 20 mais atrasados (~25%) e os 20 menos frequentes (~25%).\n"
                    "- **🔥 Quente:** sorteia apenas entre os 20 números mais frequentes na janela.\n"
                    "- **🧊 Frio:** sorteia apenas entre os 20 números menos frequentes na janela.\n"
                    "- **⏳ Atrasado:** sorteia apenas entre os 20 números há mais concursos sem sair.\n"
                    "- **🎲 Aleatório:** escolha totalmente aleatória entre todas as dezenas (serve como baseline de comparação)."
                ),
            )
        with col2:
            bt_concursos = st.slider(
                "Concursos a testar", 50, 500, 100, step=50,
                help="Quantos concursos recentes serão usados na simulação. Mais concursos = resultado mais confiável.",
            )
        with col3:
            bt_janela = st.slider(
                "Janela de histórico", 100, 500, 200, step=50,
                help="Quantos concursos anteriores a cada sorteio são usados para calcular quentes/atrasados. Simula o que o apostador saberia naquele momento.",
            )

        if st.button("Executar backtest", type="primary"):
            with st.spinner("Simulando..."):
                resultado = backtest(
                    loteria, estrategia=bt_estrategia,
                    janela_historico=bt_janela,
                    ultimos_n_concursos=bt_concursos,
                )
            st.session_state["bt_resultado"] = resultado

        if "bt_resultado" in st.session_state and st.session_state["bt_resultado"]:
            bt = st.session_state["bt_resultado"]

            col1, col2, col3 = st.columns(3)
            col1.metric("Média de acertos — estratégia", bt["estrategia_stats"]["media"])
            col2.metric("Média de acertos — aleatório", bt["aleatorio_stats"]["media"])
            vantagem = bt["vantagem"]
            col3.metric(
                "Vantagem sobre aleatório",
                f"{vantagem:+.3f}",
                delta=f"{'favorável' if vantagem > 0 else 'desfavorável'}",
            )

            col1, col2 = st.columns(2)

            with col1:
                dist_est = bt["estrategia_stats"]["distribuicao"]
                df_dist_est = pd.DataFrame(
                    [(k, v) for k, v in sorted(dist_est.items())],
                    columns=["Acertos", "Sorteios"],
                )
                fig_est = px.bar(df_dist_est, x="Acertos", y="Sorteios",
                                 title="Distribuição de acertos — estratégia",
                                 color="Sorteios", color_continuous_scale=ESCALA_FREQ)
                fig_est.update_layout(coloraxis_showscale=False, height=300)
                st.plotly_chart(fig_est, width='stretch', config=_PLOT_CONFIG)

            with col2:
                dist_ale = bt["aleatorio_stats"]["distribuicao"]
                df_dist_ale = pd.DataFrame(
                    [(k, v) for k, v in sorted(dist_ale.items())],
                    columns=["Acertos", "Sorteios"],
                )
                fig_ale = px.bar(df_dist_ale, x="Acertos", y="Sorteios",
                                 title="Distribuição de acertos — aleatório",
                                 color="Sorteios", color_continuous_scale="Greys")
                fig_ale.update_layout(coloraxis_showscale=False, height=300)
                st.plotly_chart(fig_ale, width='stretch', config=_PLOT_CONFIG)

            # Evolução dos acertos ao longo dos concursos testados
            detalhes = bt["detalhes"]
            df_det = pd.DataFrame(detalhes)[["concurso", "acertos_estrategia", "acertos_aleatorio"]]
            fig_evolucao = go.Figure()
            fig_evolucao.add_trace(go.Scatter(
                x=df_det["concurso"], y=df_det["acertos_estrategia"],
                mode="lines", name="Estratégia", line=dict(color=COR_LOTERIA),
            ))
            fig_evolucao.add_trace(go.Scatter(
                x=df_det["concurso"], y=df_det["acertos_aleatorio"],
                mode="lines", name="Aleatório", line=dict(color=COR_REF, dash="dot"),
            ))
            fig_evolucao.update_layout(
                xaxis_title="Concurso", yaxis_title="Acertos",
                height=300, title="Acertos por concurso ao longo do tempo",
            )
            st.plotly_chart(fig_evolucao, width='stretch', config=_PLOT_CONFIG)

    # ── Extrapolação ──────────────────────────────────────────────────────────
    with sub_ext:
        st.subheader("Extrapolação por Posição")
        st.info(
            "Para cada posição do sorteio (1ª menor, 2ª menor, ...), a série histórica é tratada "
            "como sequência temporal. Seis métodos distintos estimam o próximo valor. "
            "A **sugestão final** é a mediana entre todos os métodos."
        )
        st.warning(
            "Loterias são independentes — esta análise detecta padrões estatísticos na série, "
            "não prevê o futuro. Use como referência complementar, não como previsão."
        )
        with st.expander("ℹ️ Os 6 métodos usados"):
            st.markdown(
                "- **Regressão Linear** — ajusta uma reta à série e projeta o próximo ponto (tendência média).\n"
                "- **Regressão Polinomial** — ajusta um polinômio (grau 3), captando curvaturas da série.\n"
                "- **Média Móvel (10)** — média dos 10 valores mais recentes; ignora tendência, reflete o nível atual.\n"
                "- **Suavização Exponencial** — média ponderada que dá mais peso aos sorteios recentes (α = 0,3).\n"
                "- **Autorregressão AR(5)** — prevê o próximo valor como combinação linear dos 5 anteriores.\n"
                "- **FFT (5 harmônicos)** — reconstrói a série com seus harmônicos dominantes e estende o próximo ponto.\n\n"
                "A **sugestão final** de cada posição é a *mediana* entre os seis métodos."
            )

        col1, col2 = st.columns(2)
        with col1:
            if total_concursos > 100:
                ext_ultimos_n = st.slider(
                    "Últimos N sorteios para treino", 100, total_concursos, min(500, total_concursos), step=100,
                    help="Janela de dados usada para treinar cada método de extrapolação. Valores maiores capturam tendências de longo prazo; menores, tendências recentes.",
                )
            else:
                ext_ultimos_n = total_concursos
                st.metric("Últimos N sorteios para treino", ext_ultimos_n)
        with col2:
            mostrar_validacao = st.checkbox(
                "Mostrar validação (MAE por método)", value=False,
                help="Calcula o Erro Médio Absoluto de cada método retroativamente, usando os últimos 50 concursos como teste. Quanto menor o MAE, mais preciso o método foi no passado.",
            )

        if st.button("Extrapolar", type="primary", key="btn_ext"):
            with st.spinner("Calculando..."):
                ext_resultado = extrapolar_proximos(loteria, ultimos_n=ext_ultimos_n)
                if mostrar_validacao:
                    mae = validar_extrapolacao(loteria)
                else:
                    mae = None
            st.session_state["ext_resultado"] = ext_resultado
            st.session_state["ext_mae"] = mae

        if "ext_resultado" in st.session_state:
            ext_res = st.session_state["ext_resultado"]
            ext_mae = st.session_state.get("ext_mae")

            # Tabela resumo com sugestões
            st.subheader("Sugestões por posição")
            df_ext = pd.DataFrame([
                {
                    "Posição": r["posicao"],
                    "Sugestão (mediana)": r["sugestao"],
                    "Mediana bruta": r["mediana"],
                    "Média histórica": r["media_historica"],
                    "Desvio histórico": r["desvio_historico"],
                }
                for r in ext_res
            ])
            st.dataframe(df_ext, width='stretch', hide_index=True)

            jogo_extrapolado = [r["sugestao"] for r in ext_res]
            st.success(f"Jogo sugerido pela extrapolação: **{jogo_extrapolado}**")

            # Gráfico de cada método por posição
            st.subheader("Estimativas por método e posição")
            metodos = list(ext_res[0]["metodos"].keys())
            posicoes = [r["posicao"] for r in ext_res]

            fig_ext = go.Figure()
            for metodo in metodos:
                y = [r["metodos"][metodo] for r in ext_res]
                fig_ext.add_trace(go.Scatter(
                    x=posicoes, y=y, mode="lines+markers", name=metodo
                ))
            fig_ext.add_trace(go.Scatter(
                x=posicoes,
                y=[r["mediana"] for r in ext_res],
                mode="lines+markers",
                name="Mediana (sugestão)",
                line=dict(width=3, dash="dash", color=COR_LOTERIA),
            ))
            fig_ext.add_trace(go.Scatter(
                x=posicoes,
                y=[r["media_historica"] for r in ext_res],
                mode="lines",
                name="Média histórica",
                line=dict(width=1, dash="dot", color=COR_REF),
            ))
            fig_ext.update_layout(
                xaxis_title="Posição no sorteio",
                yaxis_title="Valor extrapolado",
                height=400,
                xaxis=dict(tickmode="linear", dtick=1),
            )
            st.plotly_chart(fig_ext, width='stretch', config=_PLOT_CONFIG)

            if ext_mae:
                st.subheader("Validação — Erro Médio Absoluto (MAE) por método")
                st.caption(
                    "MAE mede o erro médio de cada método ao prever a dezena correta por posição. "
                    "Menor é melhor. Referência: aleatorio esperado ~10–15."
                )
                df_mae = pd.DataFrame(
                    [(m, e) for m, e in sorted(ext_mae.items(), key=lambda x: x[1])],
                    columns=["Método", "MAE médio"],
                )
                fig_mae = px.bar(df_mae, x="Método", y="MAE médio",
                                 color="MAE médio", color_continuous_scale=ESCALA_QUENTE)
                fig_mae.update_layout(coloraxis_showscale=False, height=300, xaxis_tickangle=-20)
                st.plotly_chart(fig_mae, width='stretch', config=_PLOT_CONFIG)

    # ── Extrapolação Polinomial (por quantidade de dezenas) ───────────────────
    with sub_poli:
        st.subheader("Extrapolação Polinomial")
        st.info(
            "Você escolhe **quantas dezenas** quer no jogo. Cada uma vira uma posição "
            "(quantil) cuja série histórica recebe um ajuste polinomial, e o próximo "
            "valor é extrapolado. Quando a quantidade é maior que o tamanho do sorteio, "
            "as posições extras vêm da interpolação por quantis do histórico."
        )
        st.warning(
            "Loterias são independentes — o ajuste polinomial descreve a tendência da "
            "série, não prevê o resultado. Use como referência complementar."
        )

        poli_min, poli_max = LOTERIAS_LIMITES.get(loteria, (6, 6))

        col1, col2, col3 = st.columns(3)
        with col1:
            if poli_min == poli_max:
                poli_n = poli_min
                st.metric("Dezenas no jogo", poli_n)
            else:
                poli_n = st.slider(
                    "Dezenas no jogo", poli_min, poli_max, poli_min,
                    help=f"Quantas dezenas o jogo terá. Mínimo {poli_min}, máximo {poli_max} (regra da Caixa).",
                )
        with col2:
            poli_grau = st.slider(
                "Grau do polinômio", 1, 8, 3,
                help="Grau do ajuste. 1 = reta (tendência linear). Graus altos capturam curvas, mas tendem a oscilar e exagerar na extrapolação (overfitting).",
            )
        with col3:
            if total_concursos > 100:
                poli_ultimos_n = st.slider(
                    "Últimos N sorteios", 100, total_concursos, min(500, total_concursos), step=100, key="poli_n",
                    help="Janela de histórico usada para ajustar cada polinômio.",
                )
            else:
                poli_ultimos_n = total_concursos
                st.metric("Últimos N sorteios", poli_ultimos_n)

        if st.button("Extrapolar", type="primary", key="btn_poli"):
            with st.spinner("Ajustando polinômios..."):
                st.session_state["poli_resultado"] = extrapolar_polinomial(
                    loteria, n_dezenas=int(poli_n), grau=int(poli_grau),
                    ultimos_n=poli_ultimos_n,
                )

        if "poli_resultado" in st.session_state:
            poli_res = st.session_state["poli_resultado"]
            poli_pos = poli_res["posicoes"]

            jogo = poli_res["jogo_sugerido"]
            jogo_fmt = "  ".join(f"**{n:02d}**" for n in jogo)
            st.success(
                f"Jogo sugerido ({poli_res['n_dezenas']} dezenas, grau {poli_res['grau']}): "
                f"{jogo_fmt}"
            )
            st.caption(f"Soma: {sum(jogo)} · Treinado em {poli_res['n_treino']} concursos")

            # Tabela por posição
            df_poli = pd.DataFrame([
                {
                    "Posição": p["posicao"],
                    "Extrapolado": p["extrapolado"],
                    "Média histórica": p["media_historica"],
                    "Desvio": p["desvio_historico"],
                    "Grau usado": p["grau_usado"],
                    "R²": p["r2"],
                }
                for p in poli_pos
            ])
            st.dataframe(df_poli, width='stretch', hide_index=True)

            # Visão geral: valor extrapolado por posição
            st.subheader("Valor extrapolado por posição")
            fig_poli = go.Figure()
            fig_poli.add_trace(go.Scatter(
                x=[p["posicao"] for p in poli_pos],
                y=[p["extrapolado"] for p in poli_pos],
                mode="lines+markers", name="Extrapolado",
                line=dict(width=3, color=COR_LOTERIA),
            ))
            fig_poli.add_trace(go.Scatter(
                x=[p["posicao"] for p in poli_pos],
                y=[p["media_historica"] for p in poli_pos],
                mode="lines", name="Média histórica",
                line=dict(width=1, dash="dot", color=COR_REF),
            ))
            fig_poli.update_layout(
                xaxis_title="Posição (quantil)", yaxis_title="Dezena",
                height=350, xaxis=dict(tickmode="linear", dtick=1),
            )
            st.plotly_chart(fig_poli, width='stretch', config=_PLOT_CONFIG)

            # Detalhe de uma posição: série + ajuste + ponto extrapolado
            st.subheader("Ajuste polinomial por posição")
            pos_sel = st.selectbox(
                "Posição", [p["posicao"] for p in poli_pos], key="poli_pos_sel",
                help="Veja a série temporal de uma posição com o polinômio ajustado e o ponto extrapolado.",
            )
            p = poli_pos[pos_sel - 1]
            x_hist = list(range(len(p["serie"])))
            fig_det = go.Figure()
            fig_det.add_trace(go.Scatter(
                x=x_hist, y=p["serie"], mode="markers", name="Série histórica",
                marker=dict(size=4, color=COR_HIST),
            ))
            fig_det.add_trace(go.Scatter(
                x=x_hist, y=p["ajuste"], mode="lines", name=f"Polinômio (grau {p['grau_usado']})",
                line=dict(width=2, color=COR_AJUSTE),
            ))
            fig_det.add_trace(go.Scatter(
                x=[len(p["serie"])], y=[p["extrapolado"]], mode="markers",
                name="Extrapolado", marker=dict(size=12, color=COR_LOTERIA, symbol="star"),
            ))
            fig_det.update_layout(
                xaxis_title="Índice do sorteio (janela de treino)",
                yaxis_title="Valor da posição", height=350,
            )
            st.plotly_chart(fig_det, width='stretch', config=_PLOT_CONFIG)
            st.caption(
                f"R² do ajuste: {p['r2']} — proporção da variância da série explicada pelo "
                f"polinômio (1 = ajuste perfeito, ~0 = sem tendência capturada)."
            )

    # ── Mínimos Quadrados (LSQ) ───────────────────────────────────────────────
    with sub_lsq:
        def _params_lsq(key):
            return {"grau": st.slider(
                "Grau do ajuste", 1, 4, 1, key=f"{key}_grau",
                help="1 = reta (tendência média global). Graus maiores ajustam curvas suaves, ainda por mínimos quadrados.",
            )}
        _render_aba_extrap(
            "lsq",
            "Regressão por Mínimos Quadrados (LSQ)",
            "Ajusta uma reta (ou polinômio de baixo grau) **minimizando a soma dos "
            "quadrados dos resíduos**, resolvida pelo solver de mínimos quadrados "
            "(`lstsq`). Captura a tendência média global da série — é o ajuste linear "
            "clássico (OLS), simples e estável.",
            "lsq", _params_lsq,
        )

    # ── LOWESS / LOESS ────────────────────────────────────────────────────────
    with sub_lowess:
        def _params_lowess(key):
            frac = st.slider(
                "Fração de vizinhança", 0.1, 0.8, 0.3, step=0.05, key=f"{key}_frac",
                help="Proporção dos pontos usada em cada ajuste local. Menor = curva mais sensível a variações locais; maior = mais suave.",
            )
            return {"frac": frac}
        _render_aba_extrap(
            "lowess",
            "Regressão LOWESS / LOESS",
            "**Regressão local ponderada**: para cada ponto ajusta uma reta usando "
            "apenas os vizinhos próximos, com pesos tricúbicos (vizinhos mais próximos "
            "pesam mais). Segue variações suaves da série sem impor uma forma global; "
            "a *fração* controla o tamanho da vizinhança.",
            "lowess", _params_lowess,
        )

    # ── Spline Suavizante ─────────────────────────────────────────────────────
    with sub_spline:
        def _params_spline(key):
            lam = st.select_slider(
                "Suavização (λ)", options=[1, 5, 10, 50, 100, 500, 1000],
                value=50, key=f"{key}_lam",
                help="Penaliza a curvatura. λ baixo segue de perto os dados; λ alto produz uma curva quase reta (mais suave).",
            )
            return {"lam": float(lam)}
        _render_aba_extrap(
            "spline",
            "Spline Suavizante (Smoothing Spline)",
            "Ajusta uma curva suave **penalizando a curvatura** (2ª diferença): um "
            "compromisso entre seguir os dados e manter suavidade, controlado por **λ** "
            "(suavizador de Whittaker). A extrapolação usa a *extensão natural* da "
            "spline para o próximo ponto.",
            "spline", _params_spline,
        )

    # ── Regressão Robusta (Huber) ─────────────────────────────────────────────
    with sub_huber:
        def _params_huber(key):
            delta = st.slider(
                "Limiar de Huber (δ)", 0.5, 3.0, 1.35, step=0.05, key=f"{key}_delta",
                help="Resíduos (em desvios) acima de δ são tratados como outliers e perdem peso. δ menor = mais robusto/agressivo contra atípicos.",
            )
            return {"delta": delta}
        _render_aba_extrap(
            "huber",
            "Regressão Robusta (Huber)",
            "Regressão linear **robusta a outliers**: pondera para baixo os pontos "
            "discrepantes via função de Huber, por mínimos quadrados reponderados "
            "(IRLS). A tendência fica menos sensível a sorteios atípicos do que a "
            "regressão linear comum. *(Alternativa ao RANSAC, com o mesmo objetivo.)*",
            "huber", _params_huber,
        )

    # ── Média Móvel + Extrapolação Linear ─────────────────────────────────────
    with sub_mm:
        def _params_mm(key):
            jan = st.slider(
                "Janela da média móvel", 2, 50, 10, key=f"{key}_jan",
                help="Número de sorteios na média móvel. Janelas maiores suavizam mais e reagem mais devagar à tendência recente.",
            )
            return {"janela": jan}
        _render_aba_extrap(
            "mm_linear",
            "Média Móvel + Extrapolação Linear",
            "**Suaviza** a série com uma média móvel (janela configurável) e ajusta "
            "uma **reta** sobre o resultado, projetando a tendência recente para o "
            "próximo sorteio. Reduz o ruído antes de estimar a direção da série.",
            "mm_linear", _params_mm,
        )

    # ── Qualidade Estatística (Qui-Quadrado) ──────────────────────────────────

    with sub_chi:
        st.subheader("Teste de Uniformidade (Qui-Quadrado)")
        st.info(
            "Verifica formalmente se todos os números têm a mesma probabilidade de sorteio. "
            "**H₀:** distribuição uniforme (loteria justa). "
            "p-value alto (> 0,05) → sem evidência de desvio."
        )

        if total_concursos > 50:
            chi_ultimos_n = st.slider(
                "Últimos N sorteios para o teste",
                min_value=50,
                max_value=total_concursos,
                value=total_concursos,
                step=50,
                key="chi_n",
                help="Use o total para validar toda a série histórica. Reduza para testar apenas um período recente — útil para detectar desvios que surgiram recentemente.",
            )
        else:
            chi_ultimos_n = total_concursos
        chi_n_param = chi_ultimos_n if chi_ultimos_n < total_concursos else None

        resultado_chi = teste_uniformidade(loteria, chi_n_param)

        if resultado_chi:
            col1, col2, col3, col4 = st.columns(4)
            col1.metric("Estatística χ²", f"{resultado_chi['chi2']:.2f}")
            col2.metric("Graus de liberdade", resultado_chi["graus_liberdade"])
            col3.metric("p-value", f"{resultado_chi['p_valor']:.4f}")
            uniforme = resultado_chi["uniforme"]
            col4.metric(
                "Resultado",
                "✅ Uniforme" if uniforme else "⚠️ Desvio",
                delta="p ≥ 0,05" if uniforme else "p < 0,05",
            )

            if uniforme:
                st.success(
                    f"Não há evidência estatística de que algum número seja favorecido "
                    f"nos {resultado_chi['total_sorteios']} concursos analisados."
                )
            else:
                st.warning(
                    "O teste indica desvio da uniformidade — verifique os z-scores abaixo "
                    "para identificar os números mais atípicos."
                )

        st.divider()
        st.subheader("Z-Score por Número")
        st.caption(
            "|z| > 2 → atípico a 95% de confiança  |  |z| > 3 → muito atípico a 99,7%"
        )

        zscores = zscore_numeros(loteria, chi_n_param)
        if zscores:
            df_z = pd.DataFrame(zscores)
            df_z.columns = ["Número", "Frequência", "Freq. Esperada", "Z-Score", "Nível"]
            df_z = df_z.sort_values("Número")

            # Gráfico de barras dos z-scores
            fig_z = go.Figure()
            cores = [
                COR_ALERTA if abs(r["zscore"]) >= 3
                else COR_AJUSTE if abs(r["zscore"]) >= 2
                else COR_LOTERIA
                for r in zscores
            ]
            fig_z.add_trace(go.Bar(
                x=[r["numero"] for r in sorted(zscores, key=lambda x: x["numero"])],
                y=[r["zscore"] for r in sorted(zscores, key=lambda x: x["numero"])],
                marker_color=[
                    COR_ALERTA if abs(r["zscore"]) >= 3
                    else COR_AJUSTE if abs(r["zscore"]) >= 2
                    else COR_LOTERIA
                    for r in sorted(zscores, key=lambda x: x["numero"])
                ],
                name="Z-Score",
            ))
            fig_z.add_hline(y=2, line_dash="dash", line_color=COR_AJUSTE, annotation_text="+2σ")
            fig_z.add_hline(y=-2, line_dash="dash", line_color=COR_AJUSTE, annotation_text="-2σ")
            fig_z.add_hline(y=3, line_dash="dash", line_color=COR_ALERTA, annotation_text="+3σ")
            fig_z.add_hline(y=-3, line_dash="dash", line_color=COR_ALERTA, annotation_text="-3σ")
            fig_z.update_layout(
                xaxis_title="Número", yaxis_title="Z-Score", height=350,
                xaxis=dict(tickmode="linear", dtick=1 if resultado_chi.get("n_numeros", 60) <= 30 else 5),
            )
            st.plotly_chart(fig_z, width='stretch', config=_PLOT_CONFIG)

            # Tabela com apenas os atípicos
            atipicos = [r for r in zscores if abs(r["zscore"]) >= 2]
            if atipicos:
                st.subheader("Números Atípicos")
                df_at = pd.DataFrame(atipicos)
                df_at.columns = ["Número", "Frequência", "Freq. Esperada", "Z-Score", "Nível"]
                st.dataframe(df_at.sort_values("Z-Score"), width='stretch', hide_index=True)
            else:
                st.success("Nenhum número com |z| ≥ 2. Distribuição dentro do esperado.")

    # ── Valor Esperado ────────────────────────────────────────────────────────

    with sub_ev:
        st.subheader("Valor Esperado por Aposta")
        st.info(
            "Probabilidades exatas por faixa via combinatória. "
            "O valor esperado (EV) do jackpot considera apenas a faixa principal — "
            "as faixas secundárias adicionam valor positivo mas não estão no banco de dados."
        )

        if loteria not in _EV_CONFIG:
            st.warning(f"Configuração de valor esperado não disponível para {LOTERIAS[loteria]}.")
        else:
            cfg_ev = _EV_CONFIG[loteria]
            stats_ev = estatisticas_premio(loteria)

            # Métricas principais
            col1, col2, col3 = st.columns(3)
            col1.metric("Custo da aposta mínima", f"R$ {cfg_ev['custo']:.2f}")
            p_princ = stats_ev.get("probabilidade_principal")
            if p_princ:
                col2.metric("P(jackpot)", f"1 em {stats_ev['odds_principal']:,}".replace(",", "."))
            be = stats_ev.get("jackpot_break_even")
            if be:
                col3.metric(
                    "Break-even jackpot (faixa principal)",
                    f"R$ {be/1e6:.1f} M",
                    help="Jackpot mínimo para que E[retorno da faixa principal] = custo da aposta",
                )

            # Tabela de probabilidades por faixa
            st.subheader("Probabilidades por Faixa")
            probs = probabilidades_por_tier(loteria)
            if probs:
                df_probs = pd.DataFrame(probs)
                df_probs["probabilidade"] = df_probs["probabilidade"].map("{:.8f}".format)
                df_probs["prob_pct"] = df_probs["prob_pct"].map("{:.6f}%".format)
                df_probs["odds"] = df_probs["odds"].apply(
                    lambda x: f"1 em {x:,}".replace(",", ".") if x else "—"
                )
                df_probs.columns = ["Acertos", "Probabilidade", "Odds", "% de chance"]
                st.dataframe(df_probs, width='stretch', hide_index=True)

            # Curva EV × jackpot
            st.subheader("Curva de Valor Esperado × Jackpot")
            st.caption(
                "EV positivo (acima de zero) significa que, considerando apenas a faixa principal, "
                "o retorno esperado supera o custo da aposta. Na prática, o EV real é maior "
                "(faixas secundárias adicionam valor)."
            )
            curva = curva_ev_jackpot(loteria)
            if curva:
                df_curva = pd.DataFrame(curva)
                fig_ev = go.Figure()
                fig_ev.add_trace(go.Scatter(
                    x=df_curva["jackpot"] / 1e6,
                    y=df_curva["ev_sena"],
                    mode="lines",
                    name="EV (faixa principal)",
                    line=dict(color=COR_LOTERIA, width=2),
                ))
                fig_ev.add_hline(y=0, line_dash="dash", line_color=COR_ALERTA, annotation_text="Break-even")
                if be:
                    fig_ev.add_vline(
                        x=be / 1e6, line_dash="dot", line_color=COR_AJUSTE,
                        annotation_text=f"R$ {be/1e6:.0f}M",
                    )
                fig_ev.update_layout(
                    xaxis_title="Jackpot (R$ milhões)",
                    yaxis_title="Valor Esperado (R$)",
                    height=380,
                )
                st.plotly_chart(fig_ev, width='stretch', config=_PLOT_CONFIG)

            # Estatísticas históricas do prêmio principal
            st.subheader("Histórico do Prêmio Principal")
            sg = stats_ev.get("premios_com_ganhador", {})
            ac = stats_ev.get("acumulados_historicos", {})
            if sg:
                col1, col2, col3 = st.columns(3)
                col1.metric("Sorteios com ganhador", sg.get("n", "—"))
                col2.metric("Prêmio médio", f"R$ {sg.get('media', 0)/1e6:.1f} M")
                col3.metric("Prêmio máximo histórico", f"R$ {sg.get('maximo', 0)/1e6:.1f} M")
            if ac:
                col1, col2 = st.columns(2)
                col1.metric("Sorteios acumulados", ac.get("n", "—"))
                col2.metric("Maior acumulado histórico", f"R$ {ac.get('maximo', 0)/1e6:.1f} M")

            ev_med = stats_ev.get("ev_medio_sena")
            if ev_med is not None:
                if ev_med >= 0:
                    st.success(
                        f"EV médio da faixa principal (histórico): **R$ {ev_med:.2f}** por aposta de "
                        f"R$ {cfg_ev['custo']:.2f} — positivo em média histórica."
                    )
                else:
                    st.info(
                        f"EV médio da faixa principal (histórico): **R$ {ev_med:.2f}** por aposta de "
                        f"R$ {cfg_ev['custo']:.2f}. Faixas secundárias reduzem o déficit real."
                    )

# ── Tab 9: Conferidor ─────────────────────────────────────────────────────────

with tab_conf:
    st.header("Conferidor de Apostas")
    st.info(
        "Informe as dezenas do seu jogo e veja quantos acertos você teria obtido "
        "em cada concurso histórico."
    )

    sorteios_ref = carregar_sorteios(loteria)
    tamanho_conf = len(sorteios_ref[0]["dezenas"]) if sorteios_ref else 6
    todos_nums_conf = sorted({n for s in sorteios_ref for n in s["dezenas"]})
    min_num = min(todos_nums_conf) if todos_nums_conf else 1
    max_num = max(todos_nums_conf) if todos_nums_conf else 60

    col1, col2 = st.columns([3, 1])

    with col1:
        st.markdown(f"**Digite {tamanho_conf} dezenas do seu jogo**")
        dezenas_input = _teclado_numerico("conf_dezenas", min_num, max_num, qtd_alvo=tamanho_conf)

    with col2:
        conf_ultimos_n = st.number_input(
            "Verificar nos últimos N concursos",
            min_value=10,
            max_value=total_concursos,
            value=min(100, total_concursos),
            step=10,
            key="conf_n",
            help="Quantos concursos recentes serão verificados. Use 100–500 para uma amostra representativa; use o total para ver toda a história.",
        )

    if len(dezenas_input) == tamanho_conf:
        if st.button("Conferir", type="primary", width='stretch'):
            with st.spinner("Conferindo..."):
                resultados = conferir_jogo(loteria, dezenas_input, int(conf_ultimos_n))
                stats = estatisticas_conferencia(resultados, tamanho_conf)
            st.session_state["conf_resultados"] = resultados
            st.session_state["conf_stats"] = stats
            st.session_state["conf_jogo"] = dezenas_input
    elif dezenas_input:
        st.warning(f"Selecione exatamente {tamanho_conf} dezenas (selecionadas: {len(dezenas_input)}).")

    if "conf_resultados" in st.session_state and "conf_jogo" in st.session_state:
        resultados = st.session_state["conf_resultados"]
        stats = st.session_state["conf_stats"]
        jogo_conf = st.session_state["conf_jogo"]

        jogo_fmt = "  ".join(f"**{n:02d}**" for n in sorted(jogo_conf))
        st.markdown(f"Jogo conferido: {jogo_fmt}")

        # Métricas resumo
        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Concursos verificados", stats["total_concursos"])
        col2.metric("Média de acertos", stats["media_acertos"])
        melhor = stats["melhor_resultado"]
        col3.metric("Melhor resultado", f"{melhor['n_acertos']} acertos")
        col4.metric("Concurso do melhor", melhor["concurso"])

        # Distribuição de acertos
        st.subheader("Distribuição de acertos")
        dist = stats["distribuicao"]
        df_dist = pd.DataFrame(
            [(k, v, round(v / stats["total_concursos"] * 100, 1))
             for k, v in sorted(dist.items())],
            columns=["Acertos", "Concursos", "%"],
        )
        col1, col2 = st.columns([1, 2])
        with col1:
            st.dataframe(df_dist, width='stretch', hide_index=True)
        with col2:
            fig_dist = px.bar(
                df_dist, x="Acertos", y="Concursos",
                color="Acertos", color_continuous_scale=ESCALA_DIV,
                title="Distribuição de acertos por concurso",
            )
            fig_dist.update_layout(coloraxis_showscale=False, height=300)
            st.plotly_chart(fig_dist, width='stretch', config=_PLOT_CONFIG)

        # Tabela detalhada
        st.subheader("Histórico detalhado")

        min_acertos_filtro = st.slider(
            "Mostrar apenas concursos com no mínimo N acertos",
            min_value=0,
            max_value=tamanho_conf,
            value=0,
            key="conf_filtro",
            help="Filtra a tabela para mostrar só os sorteios onde seu jogo acertou pelo menos N dezenas. Aumente para focar nos resultados mais relevantes.",
        )

        df_res = pd.DataFrame([
            {
                "Concurso": r["concurso"],
                "Data": r["data"].strftime("%d/%m/%Y"),
                "Dezenas sorteadas": "  ".join(f"{d:02d}" for d in r["dezenas"]),
                "Seus acertos": "  ".join(f"{d:02d}" for d in r["acertos"]) if r["acertos"] else "—",
                "Acertos": r["n_acertos"],
            }
            for r in resultados
            if r["n_acertos"] >= min_acertos_filtro
        ])

        if not df_res.empty:
            st.dataframe(
                df_res,
                width='stretch',
                hide_index=True,
                column_config={
                    "Acertos": st.column_config.NumberColumn(format="%d"),
                },
            )
        else:
            st.info("Nenhum resultado com esse filtro.")

# ── Tab 10: Concurso ──────────────────────────────────────────────────────────

with tab_concurso:
    st.header("Análise de Concurso Específico")
    st.info(
        "Selecione um concurso para ver as dezenas sorteadas em contexto: "
        "quentes/frias no histórico anterior, repetições do sorteio anterior, "
        "ranking histórico de cada dezena, soma e paridade."
    )

    sorteios_conc = carregar_sorteios(loteria)

    if not sorteios_conc:
        st.warning("Nenhum dado disponível.")
    else:
        primeiro = sorteios_conc[0]["concurso"]
        ultimo_conc = sorteios_conc[-1]["concurso"]

        # Navegação: os botões escrevem em _nav_key (chave livre) e rerrodam.
        # No rerun seguinte, _nav_key é consumida ANTES do widget renderizar,
        # evitando o erro "cannot be modified after widget is instantiated".
        _widget_key = f"conc_num_{loteria}"
        _nav_key = f"conc_nav_{loteria}"

        if _nav_key in st.session_state:
            st.session_state[_widget_key] = st.session_state.pop(_nav_key)
        elif _widget_key not in st.session_state:
            st.session_state[_widget_key] = ultimo_conc

        col1, col2 = st.columns([2, 1])
        with col1:
            num_concurso = st.number_input(
                "Número do concurso",
                min_value=primeiro,
                max_value=ultimo_conc,
                step=1,
                key=_widget_key,
                help=f"Digite o número do concurso (de {primeiro} a {ultimo_conc}) ou use os botões ← → no final da página para navegar sequencialmente.",
            )
        with col2:
            st.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
            if st.button("Ir para o último", key="conc_ultimo"):
                st.session_state[_nav_key] = ultimo_conc
                st.rerun()

        # Busca o sorteio pelo número
        sorteio_sel = next((s for s in sorteios_conc if s["concurso"] == num_concurso), None)

        if sorteio_sel is None:
            st.warning(f"Concurso {num_concurso} não encontrado na base.")
        else:
            dezenas_sel = sorted(sorteio_sel["dezenas"])
            dezenas_str = "  ".join(f"**{d:02d}**" for d in dezenas_sel)

            st.markdown(f"### Concurso {sorteio_sel['concurso']} — {sorteio_sel['data'].strftime('%d/%m/%Y')}")
            st.markdown(f"Dezenas sorteadas: {dezenas_str}")

            # Métricas básicas
            soma = sum(dezenas_sel)
            pares = sum(1 for d in dezenas_sel if d % 2 == 0)
            impares = len(dezenas_sel) - pares

            col1, col2, col3, col4 = st.columns(4)
            col1.metric("Soma das dezenas", soma)
            col2.metric("Pares / Ímpares", f"{pares} / {impares}")
            col3.metric("Acumulado", "Sim" if sorteio_sel["acumulado"] else "Não")
            if sorteio_sel["valor_acumulado"] > 0:
                col4.metric("Acumulado (R$)", f"R$ {sorteio_sel['valor_acumulado']/1e6:.1f} M")
            elif sorteio_sel["valor_premio_principal"] > 0:
                col4.metric("Prêmio principal", f"R$ {sorteio_sel['valor_premio_principal']/1e6:.1f} M")

            st.divider()

            # Histórico anterior ao concurso: frequência e rank das dezenas sorteadas
            idx_sel = next(i for i, s in enumerate(sorteios_conc) if s["concurso"] == num_concurso)
            historico_anterior = sorteios_conc[:idx_sel]  # só os sorteios antes deste

            if historico_anterior:
                from collections import Counter as _Counter
                todos_ant = [n for s in historico_anterior for n in s["dezenas"]]
                universo_ant = sorted({n for s in historico_anterior for n in s["dezenas"]})
                n_numeros_ant = len(universo_ant)
                freq_ant = _Counter(todos_ant)
                freq_media = len(todos_ant) / n_numeros_ant if n_numeros_ant > 0 else 0

                # Ranking geral
                ranking_geral = {num: rank + 1 for rank, (num, _) in enumerate(freq_ant.most_common())}

                # Dezenas do sorteio com seus indicadores
                rows_dez = []
                for d in dezenas_sel:
                    f = freq_ant.get(d, 0)
                    rank = ranking_geral.get(d, n_numeros_ant)
                    status = "🔥 Quente" if f > freq_media * 1.1 else ("❄️ Fria" if f < freq_media * 0.9 else "⚖️ Normal")
                    rows_dez.append({
                        "Dezena": d,
                        "Frequência (até aqui)": f,
                        "Rank histórico": rank,
                        "Status": status,
                    })

                st.subheader("Dezenas sorteadas em contexto histórico")
                st.caption(f"Baseado em {len(historico_anterior)} concursos anteriores a este.")
                df_dez = pd.DataFrame(rows_dez)
                st.dataframe(df_dez, width='stretch', hide_index=True)

                # Repetições do sorteio anterior
                if idx_sel > 0:
                    anterior = sorteios_conc[idx_sel - 1]
                    repeticoes = sorted(set(dezenas_sel) & set(anterior["dezenas"]))
                    st.subheader(f"Repetições do concurso {anterior['concurso']}")
                    if repeticoes:
                        rep_str = "  ".join(f"**{d:02d}**" for d in repeticoes)
                        st.markdown(f"{len(repeticoes)} dezenas repetidas: {rep_str}")
                    else:
                        st.markdown("Nenhuma dezena repetida do concurso anterior.")

            else:
                st.info("Este é o primeiro concurso — sem histórico anterior para comparação.")

            st.divider()

            # Faixas de dezenas (baixas / médias / altas)
            if sorteios_conc:
                universo_total = sorted({n for s in sorteios_conc for n in s["dezenas"]})
                max_n = universo_total[-1]
                t1, t2 = max_n // 3, 2 * max_n // 3
                baixas = sum(1 for d in dezenas_sel if d <= t1)
                medias = sum(1 for d in dezenas_sel if t1 < d <= t2)
                altas = sum(1 for d in dezenas_sel if d > t2)

                st.subheader("Distribuição por faixa")
                col1, col2, col3 = st.columns(3)
                col1.metric(f"Baixas (1–{t1})", baixas)
                col2.metric(f"Médias ({t1+1}–{t2})", medias)
                col3.metric(f"Altas ({t2+1}–{max_n})", altas)

            # Navegação rápida: anterior / próximo
            st.divider()
            col_prev, col_next = st.columns(2)
            if idx_sel > 0 and col_prev.button(
                f"← Concurso {sorteios_conc[idx_sel - 1]['concurso']}",
                key="conc_prev",
            ):
                st.session_state[_nav_key] = sorteios_conc[idx_sel - 1]["concurso"]
                st.rerun()
            if idx_sel < len(sorteios_conc) - 1 and col_next.button(
                f"Concurso {sorteios_conc[idx_sel + 1]['concurso']} →",
                key="conc_next",
            ):
                st.session_state[_nav_key] = sorteios_conc[idx_sel + 1]["concurso"]
                st.rerun()

# ── Tab 11: Gerenciar ─────────────────────────────────────────────────────────

with tab_ger:
    st.header("Gerenciar Coleta de Dados")

    if not _admin_enabled():
        st.info(
            "Ações de gerenciamento, coleta e exclusão de dados estão desabilitadas "
            "por padrão por segurança. Para habilitá-las, defina a variável de ambiente "
            "`APOSTA_ENABLE_ADMIN=1` antes de iniciar o dashboard."
        )
    else:
        # Status de todas as loterias (auto-atualiza durante coleta)
        @st.fragment(run_every=2)
        def _status_ger():
            rows = []
            for k, nome in LOTERIAS.items():
                n = contar_concursos(k)
                ult = ultimo_concurso_salvo(k)
                rows.append({
                    "Loteria": nome,
                    "Concursos": n,
                    "Último salvo": str(ult) if n > 0 else "—",
                    "Status": "✅ Com dados" if n > 0 else "⬜ Vazio",
                })
            df_status = pd.DataFrame(rows)
            st.dataframe(df_status, width='stretch', hide_index=True)
            if _collecting():
                st.info("⏳ Coleta em andamento — atualizando a cada 2 s.")

        _status_ger()

        st.divider()

        sub_atualizar, sub_refazer, sub_limpar = st.tabs([
            "🔄 Atualizar (incremental)",
            "⬇️ Refazer Download",
            "🗑️ Limpar Dados",
        ])

        # ── Sub-aba: Atualizar ────────────────────────────────────────────────────

        with sub_atualizar:
            st.markdown(
                "Coleta apenas os concursos **novos** desde o último salvo na base."
            )

            loterias_atualizar = st.multiselect(
                "Loterias",
                options=list(LOTERIAS.keys()),
                default=list(LOTERIAS.keys()),
                format_func=lambda k: f"{LOTERIAS[k]} ({contar_concursos(k)} concursos)",
                key="ger_sel_atualizar",
            )

            col1, col2 = st.columns(2)
            with col1:
                if st.button(
                    "Atualizar todas",
                    type="primary",
                    disabled=_collecting(),
                    width='stretch',
                    key="ger_btn_todas",
                ):
                    _run_cmd([_PYTHON, _MAIN, "coletar-todas"])
                    st.rerun()
            with col2:
                if st.button(
                    f"Atualizar selecionadas ({len(loterias_atualizar)})",
                    disabled=_collecting() or not loterias_atualizar,
                    width='stretch',
                    key="ger_btn_sel",
                ):
                    _run_cmd([_PYTHON, _MAIN, "coletar-todas", "--loterias"] + loterias_atualizar)
                    st.rerun()

            st.divider()
            st.caption(
                "**Atualização automática via systemd timer** "
                "(`aposta-certa-update.timer` — consulte `deploy/README.md`):"
            )
            st.code(
                "# Verificar agendamento e próximo disparo\n"
                "sudo systemctl status aposta-certa-update.timer\n\n"
                "# Disparar uma atualização manual imediatamente\n"
                "sudo systemctl start aposta-certa-update.service\n\n"
                "# O serviço usa --apenas-existentes: só atualiza loterias que já\n"
                "# têm dados na base. Para incluir uma nova loteria, colete\n"
                "# manualmente uma vez: python main.py coletar <loteria>",
                language="bash",
            )

        # ── Sub-aba: Refazer Download ─────────────────────────────────────────────

        with sub_refazer:
            st.warning(
                "⚠️ Apaga todos os dados existentes das loterias selecionadas "
                "e faz o download completo do zero. Pode levar vários minutos por loteria."
            )

            loterias_refazer = st.multiselect(
                "Loterias para refazer",
                options=list(LOTERIAS.keys()),
                format_func=lambda k: f"{LOTERIAS[k]} ({contar_concursos(k)} concursos)",
                key="ger_sel_refazer",
            )

            if loterias_refazer:
                total_ap = sum(contar_concursos(k) for k in loterias_refazer)
                nomes_ap = ", ".join(LOTERIAS[k] for k in loterias_refazer)
                st.caption(f"Serão apagados **{total_ap} concursos** de: {nomes_ap}")

            if st.button(
                f"Apagar e refazer download ({len(loterias_refazer)} loteria{'s' if len(loterias_refazer) != 1 else ''})",
                type="primary",
                disabled=_collecting() or not loterias_refazer,
                key="ger_btn_refazer",
            ):
                st.session_state["confirm_refazer"] = list(loterias_refazer)

            if loterias_refazer and st.session_state.get("confirm_refazer") == list(loterias_refazer):
                total_ap = sum(contar_concursos(k) for k in loterias_refazer)
                nomes_ap = ", ".join(LOTERIAS[k] for k in loterias_refazer)
                st.error(
                    f"⚠️ Confirma apagar **{total_ap} concursos** de **{nomes_ap}** "
                    "e refazer o download completo do zero? Esta ação não pode ser desfeita."
                )
                col_ok, col_cancel, _ = st.columns([1, 1, 2])
                with col_ok:
                    if st.button(
                        "Confirmar e refazer",
                        type="primary",
                        width='stretch',
                        disabled=_collecting(),
                        key="ger_refazer_confirm_ok",
                    ):
                        st.session_state["confirm_refazer"] = None
                        _run_cmd([_PYTHON, _MAIN, "coletar-todas", "--completo", "--loterias"] + loterias_refazer)
                        st.rerun()
                with col_cancel:
                    if st.button("Cancelar", width='stretch', key="ger_refazer_confirm_cancel"):
                        st.session_state["confirm_refazer"] = None
                        st.rerun()

        # ── Sub-aba: Limpar Dados ─────────────────────────────────────────────────

        with sub_limpar:
            st.markdown("Remove permanentemente todos os sorteios de uma loteria.")

            col1, col2 = st.columns([3, 1])
            with col1:
                loteria_limpar = st.selectbox(
                    "Loteria",
                    options=list(LOTERIAS.keys()),
                    format_func=lambda k: f"{LOTERIAS[k]}  ({contar_concursos(k)} concursos)",
                    key="ger_sel_limpar",
                )
            with col2:
                st.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
                if st.button(
                    "Limpar",
                    type="secondary",
                    width='stretch',
                    disabled=contar_concursos(loteria_limpar) == 0,
                    key="ger_btn_limpar",
                ):
                    st.session_state["confirm_limpar"] = loteria_limpar

            if st.session_state.get("confirm_limpar") == loteria_limpar:
                n_apagar = contar_concursos(loteria_limpar)
                st.error(
                    f"⚠️ Confirma a exclusão de **{n_apagar} concursos** de "
                    f"**{LOTERIAS[loteria_limpar]}**? Esta ação não pode ser desfeita."
                )
                col_ok, col_cancel, _ = st.columns([1, 1, 2])
                with col_ok:
                    if st.button("Confirmar exclusão", type="primary", width='stretch', key="ger_confirm_ok"):
                        removed = limpar_loteria(loteria_limpar)
                        _carregar_sorteios_cached.cache_clear()
                        st.session_state["confirm_limpar"] = None
                        st.success(f"{LOTERIAS[loteria_limpar]}: {removed} concursos removidos.")
                        st.rerun()
                with col_cancel:
                    if st.button("Cancelar", width='stretch', key="ger_confirm_cancel"):
                        st.session_state["confirm_limpar"] = None
                        st.rerun()

        # ── Console de saída ──────────────────────────────────────────────────────

        st.divider()
        st.subheader("Console de saída")

        @st.fragment(run_every=1)
        def _console_ger():
            with _bg_lock:
                collecting = bool(_bg["collecting"])
                all_lines = list(_bg["lines"])
                rc = _bg["returncode"]

            lines = all_lines[-100:]
            total_lines = len(all_lines)

            if collecting:
                st.info(f"⏳ Em andamento... ({total_lines} linhas capturadas)")
            elif rc is None and not lines:
                st.caption("Nenhuma operação executada ainda nesta sessão.")
                return
            elif rc == 0:
                st.success("✅ Processo concluído com sucesso.")
            elif rc is not None:
                st.error(f"❌ Processo encerrou com código {rc}.")

            if lines:
                if total_lines > 100:
                    st.caption(f"Últimas 100 de {total_lines} linhas.")
                st.code("\n".join(lines), language=None)
                if not collecting:
                    if st.button("Limpar console", key="ger_btn_clear"):
                        with _bg_lock:
                            _bg["lines"].clear()
                            _bg["returncode"] = None
                        st.rerun()

        _console_ger()

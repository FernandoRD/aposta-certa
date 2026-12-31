"""
Extrapolação por posição: para cada posição (1ª, 2ª, ..., Nª dezena do sorteio
em ordem crescente), trata a série histórica como uma sequência temporal e
tenta estimar o próximo valor usando múltiplos métodos.

Nota: loterias são eventos independentes — a extrapolação detecta padrões
estatísticos na série, não causalidade. Valores resultantes são indicativos.
"""
import numpy as np
from .base import carregar_sorteios

MAX_LOWESS_N = 1000


def _validar_inteiro_positivo(valor: int, nome: str) -> None:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 1:
        raise ValueError(f"{nome} inválido: {valor!r} (deve ser inteiro >= 1)")


def _validar_ultimos_n(ultimos_n: int | None) -> None:
    if ultimos_n is not None:
        _validar_inteiro_positivo(ultimos_n, "ultimos_n")


def series_por_posicao(loteria: str, ultimos_n: int = None) -> list[np.ndarray]:
    """
    Retorna lista de arrays, um por posição.
    serie[0] = sequência da 1ª menor dezena de cada sorteio.
    """
    _validar_ultimos_n(ultimos_n)
    sorteios = carregar_sorteios(loteria)
    if ultimos_n is not None:
        sorteios = sorteios[-ultimos_n:]
    tamanho = len(sorteios[0]["dezenas"])
    series = [[] for _ in range(tamanho)]
    for s in sorteios:
        dezenas = sorted(s["dezenas"])
        for i, d in enumerate(dezenas):
            series[i].append(d)
    return [np.array(s, dtype=float) for s in series]


def _regressao_linear(y: np.ndarray) -> float:
    x = np.arange(len(y), dtype=float)
    a, b = np.polyfit(x, y, 1)
    return float(a * len(y) + b)


def _regressao_polinomial(y: np.ndarray, grau: int = 3) -> float:
    x = np.arange(len(y), dtype=float)
    coefs = np.polyfit(x, y, grau)
    return float(np.polyval(coefs, len(y)))


def _media_movel(y: np.ndarray, janela: int = 10) -> float:
    return float(np.mean(y[-janela:]))


def _suavizacao_exponencial(y: np.ndarray, alpha: float = 0.3) -> float:
    s = float(y[0])
    for v in y[1:]:
        s = alpha * float(v) + (1 - alpha) * s
    return s


def _autorregressao(y: np.ndarray, lag: int = 5) -> float:
    """AR(lag): prevê o próximo valor como combinação linear dos últimos `lag` valores."""
    if len(y) <= lag:
        return float(np.mean(y))
    X = np.stack([y[i: len(y) - lag + i] for i in range(lag)], axis=1)
    target = y[lag:]
    # OLS: coefs = (X'X)^{-1} X' y
    try:
        coefs, _, _, _ = np.linalg.lstsq(X, target, rcond=None)
        return float(np.dot(coefs, y[-lag:]))
    except np.linalg.LinAlgError:
        return float(np.mean(y[-lag:]))


def _fft_extrapolacao(y: np.ndarray, n_harmonicos: int = 5) -> float:
    """
    Reconstrói a série usando os N harmônicos dominantes da FFT
    e extrapola o próximo ponto.
    """
    n = len(y)
    fft = np.fft.rfft(y)
    # mantém apenas os n_harmonicos de maior amplitude (+ DC)
    amplitudes = np.abs(fft)
    indices_dominantes = np.argsort(amplitudes)[::-1][: n_harmonicos + 1]
    fft_filtrado = np.zeros_like(fft)
    fft_filtrado[indices_dominantes] = fft[indices_dominantes]

    # reconstrói e estima ponto n
    freqs = np.fft.rfftfreq(n)
    t_next = n
    valor = 0.0
    for k in indices_dominantes:
        amp = np.abs(fft[k]) / n
        fase = np.angle(fft[k])
        freq = freqs[k]
        valor += 2 * amp * np.cos(2 * np.pi * freq * t_next + fase)
    return float(valor)


def extrapolar_proximos(
    loteria: str,
    ultimos_n: int = 500,
) -> list[dict]:
    """
    Para cada posição, retorna o valor extrapolado por cada método,
    o valor mínimo/máximo possível e a mediana entre os métodos.
    """
    series = series_por_posicao(loteria, ultimos_n)
    todos_nums = sorted({n for s in carregar_sorteios(loteria) for n in s["dezenas"]})
    n_min, n_max = min(todos_nums), max(todos_nums)

    resultado = []
    for pos, serie in enumerate(series):
        metodos = {
            "Regressão Linear":      _regressao_linear(serie),
            "Regressão Polinomial":  _regressao_polinomial(serie, grau=3),
            "Média Móvel (10)":      _media_movel(serie, janela=10),
            "Suavização Exponencial": _suavizacao_exponencial(serie, alpha=0.3),
            "Autorregressão AR(5)":  _autorregressao(serie, lag=5),
            "FFT (5 harmônicos)":    _fft_extrapolacao(serie, n_harmonicos=5),
        }

        valores = list(metodos.values())
        mediana = float(np.median(valores))
        mediana_clamp = int(round(max(n_min, min(n_max, mediana))))

        resultado.append({
            "posicao": pos + 1,
            "metodos": {k: round(v, 2) for k, v in metodos.items()},
            "mediana": round(mediana, 2),
            "sugestao": mediana_clamp,
            "media_historica": round(float(np.mean(serie)), 2),
            "desvio_historico": round(float(np.std(serie)), 2),
        })

    return resultado


def validar_extrapolacao(
    loteria: str,
    ultimos_n_treino: int = 400,
    ultimos_n_teste: int = 100,
) -> dict:
    """
    Valida a extrapolação: treina com `ultimos_n_treino` sorteios,
    testa nos `ultimos_n_teste` seguintes.
    Retorna erro médio absoluto (MAE) por posição e método.
    """
    _validar_inteiro_positivo(ultimos_n_treino, "ultimos_n_treino")
    _validar_inteiro_positivo(ultimos_n_teste, "ultimos_n_teste")

    sorteios = carregar_sorteios(loteria)
    if len(sorteios) < ultimos_n_treino + ultimos_n_teste:
        return {}

    tamanho = len(sorteios[0]["dezenas"])
    mae_por_metodo: dict[str, list[float]] = {}

    for i in range(len(sorteios) - ultimos_n_teste, len(sorteios)):
        historico = sorteios[max(0, i - ultimos_n_treino): i]
        series = series_por_posicao.__wrapped__(historico) if hasattr(
            series_por_posicao, '__wrapped__') else _series_raw(historico)
        real = sorted(sorteios[i]["dezenas"])

        for pos, serie in enumerate(series):
            if pos >= len(real):
                continue
            metodos = {
                "Regressão Linear":       _regressao_linear(serie),
                "Regressão Polinomial":   _regressao_polinomial(serie, grau=3),
                "Média Móvel (10)":       _media_movel(serie, janela=10),
                "Suavização Exponencial": _suavizacao_exponencial(serie),
                "Autorregressão AR(5)":   _autorregressao(serie),
                "FFT (5 harmônicos)":     _fft_extrapolacao(serie),
            }
            for nome, pred in metodos.items():
                erro = abs(pred - real[pos])
                mae_por_metodo.setdefault(nome, []).append(erro)

    return {
        nome: round(sum(erros) / len(erros), 3)
        for nome, erros in mae_por_metodo.items()
    }


def _series_raw(sorteios: list[dict]) -> list[np.ndarray]:
    tamanho = len(sorteios[0]["dezenas"])
    series = [[] for _ in range(tamanho)]
    for s in sorteios:
        for i, d in enumerate(sorted(s["dezenas"])):
            series[i].append(d)
    return [np.array(s, dtype=float) for s in series]


# ── Extrapolação polinomial por quantidade de dezenas escolhida ───────────────

def series_por_quantil(
    loteria: str,
    n_dezenas: int,
    ultimos_n: int = None,
) -> list[np.ndarray]:
    """
    Constrói `n_dezenas` séries temporais a partir do histórico, independente do
    tamanho natural do sorteio.

    Cada sorteio (dezenas ordenadas) é tratado como amostra da função quantil
    (inverse-CDF) daquele concurso. Interpolamos essa função em `n_dezenas`
    percentis igualmente espaçados — `(j + 0.5) / n_dezenas` — obtendo um valor
    por posição. Quando `n_dezenas` == tamanho do sorteio, recupera exatamente as
    séries por posição (1ª menor, 2ª menor, ...).
    """
    _validar_inteiro_positivo(n_dezenas, "n_dezenas")
    _validar_ultimos_n(ultimos_n)
    sorteios = carregar_sorteios(loteria)
    if ultimos_n is not None:
        sorteios = sorteios[-ultimos_n:]
    return _series_quantil_raw(sorteios, n_dezenas)


def _series_quantil_raw(sorteios: list[dict], n_dezenas: int) -> list[np.ndarray]:
    p_alvo = (np.arange(n_dezenas) + 0.5) / n_dezenas
    series = [[] for _ in range(n_dezenas)]
    for s in sorteios:
        dez = np.array(sorted(s["dezenas"]), dtype=float)
        m = len(dez)
        if m == n_dezenas:
            valores = dez
        else:
            q = (np.arange(m) + 0.5) / m
            valores = np.interp(p_alvo, q, dez)
        for i, v in enumerate(valores):
            series[i].append(v)
    return [np.array(s, dtype=float) for s in series]


def _dezenas_unicas(valores: list[float], n_min: int, n_max: int) -> list[int]:
    """Converte os valores extrapolados em N inteiros únicos, crescentes e dentro
    da faixa [n_min, n_max]. Resolve colisões deslocando para cima e, se estourar
    o teto, desloca o bloco inteiro para baixo (a faixa sempre comporta N por
    construção: N <= tamanho da faixa)."""
    ints = sorted(int(round(max(n_min, min(n_max, v)))) for v in valores)
    resultado: list[int] = []
    prev = n_min - 1
    for t in ints:
        c = max(t, prev + 1)
        resultado.append(c)
        prev = c
    if resultado and resultado[-1] > n_max:
        excesso = resultado[-1] - n_max
        resultado = [c - excesso for c in resultado]
        if resultado[0] < n_min:
            deficit = n_min - resultado[0]
            resultado = [c + deficit for c in resultado]
    return resultado


# ── Funções de ajuste por série (cada uma estima o próximo valor) ─────────────
# Assinatura comum: fit(y: np.ndarray, **params) -> (proximo, ajuste, extras)
#   proximo : float       — valor extrapolado para o próximo sorteio (x = len(y))
#   ajuste  : np.ndarray   — curva ajustada sobre o histórico (mesmo tamanho de y)
#   extras  : dict        — campos adicionais a expor por posição (ex.: grau_usado)

def _fit_polinomial(y: np.ndarray, grau: int = 3):
    """Regressão polinomial (mínimos quadrados via polyfit)."""
    x = np.arange(len(y), dtype=float)
    g = max(1, min(grau, len(y) - 1))
    coefs = np.polyfit(x, y, g)
    return float(np.polyval(coefs, len(y))), np.polyval(coefs, x), {"grau_usado": g}


def _fit_lsq(y: np.ndarray, grau: int = 1):
    """Mínimos Quadrados (LSQ) — ajuste linear/polinomial resolvido pelo solver
    de mínimos quadrados (base de Vandermonde, `np.linalg.lstsq`)."""
    x = np.arange(len(y), dtype=float)
    g = max(1, min(grau, len(y) - 1))
    A = np.vander(x, g + 1)
    coefs, *_ = np.linalg.lstsq(A, y, rcond=None)
    ajuste = A @ coefs
    proximo = float((np.vander(np.array([len(y)], dtype=float), g + 1) @ coefs)[0])
    return proximo, ajuste, {"grau_usado": g}


def _fit_lowess(y: np.ndarray, frac: float = 0.3):
    """LOWESS/LOESS — regressão local ponderada com pesos tricúbicos.
    Para cada ponto ajusta uma reta usando apenas os `frac` vizinhos mais próximos.
    Como x já é ordenado (0..n-1), a vizinhança é uma janela contígua (O(n·span)).
    Limita a janela aos últimos `MAX_LOWESS_N` pontos para evitar custo quadrático."""
    if not (0 < frac <= 1):
        raise ValueError(f"frac inválido: {frac!r} (deve estar em (0, 1])")
    if len(y) == 0:
        raise ValueError("Série vazia para LOWESS")
    if len(y) > MAX_LOWESS_N:
        y = y[-MAX_LOWESS_N:]
    n = len(y)
    x = np.arange(n, dtype=float)
    span = max(2, min(n, int(round(frac * n))))

    def local(x0: float) -> float:
        lo = int(min(max(0, round(x0) - span // 2), n - span))
        xi = x[lo:lo + span]
        yi = y[lo:lo + span]
        di = np.abs(xi - x0)
        dmax = di.max() or 1.0
        w = np.clip(1 - (di / dmax) ** 3, 0, None) ** 3
        sw = w.sum()
        if sw <= 0:
            return float(yi.mean())
        mx = (w * xi).sum() / sw
        my = (w * yi).sum() / sw
        var = (w * (xi - mx) ** 2).sum()
        cov = (w * (xi - mx) * (yi - my)).sum()
        b = cov / var if var > 0 else 0.0
        return float(my - b * mx + b * x0)

    ajuste = np.array([local(float(i)) for i in range(n)])
    return local(float(n)), ajuste, {}


def _solve_pentadiagonal(d, e, f, b):
    """Resolve A z = b para A simétrica pentadiagonal definida positiva, via
    Cholesky em banda (largura 2). Bandas de A:
      d[i] = A[i,i], e[i] = A[i,i-1] (i>=1), f[i] = A[i,i-2] (i>=2).
    O(n) em tempo e memória."""
    n = len(d)
    Ld = np.zeros(n)   # diagonal de L
    L1 = np.zeros(n)   # L[i, i-1]
    L2 = np.zeros(n)   # L[i, i-2]
    for i in range(n):
        l2 = f[i] / Ld[i - 2] if i >= 2 else 0.0
        l1 = (e[i] - (l2 * L1[i - 1] if i >= 2 else 0.0)) / Ld[i - 1] if i >= 1 else 0.0
        L2[i], L1[i] = l2, l1
        Ld[i] = np.sqrt(max(d[i] - l1 * l1 - l2 * l2, 1e-12))
    # forward: L u = b
    u = np.zeros(n)
    for i in range(n):
        s = b[i] - (L1[i] * u[i - 1] if i >= 1 else 0.0) - (L2[i] * u[i - 2] if i >= 2 else 0.0)
        u[i] = s / Ld[i]
    # backward: L^T z = u
    z = np.zeros(n)
    for i in range(n - 1, -1, -1):
        s = u[i] - (L1[i + 1] * z[i + 1] if i + 1 < n else 0.0) - (L2[i + 2] * z[i + 2] if i + 2 < n else 0.0)
        z[i] = s / Ld[i]
    return z


def _fit_spline(y: np.ndarray, lam: float = 50.0):
    """Spline suavizante (suavizador de Whittaker, penalidade na 2ª diferença).
    Minimiza ||y - z||² + λ·||D²z||². Para extrapolar, resolve numa grade com um
    ponto extra de peso zero — a posição desse ponto é a extensão natural da
    spline. λ controla a suavidade (maior = mais suave)."""
    m = len(y)
    N = m + 1
    i = np.arange(N)
    # bandas de D^T D (segunda diferença)
    diag_dd = np.full(N, 6.0)
    diag_dd[0] = diag_dd[-1] = 1.0
    diag_dd[1] = diag_dd[-2] = 5.0
    e_dd = np.full(N, -4.0)
    e_dd[1] = e_dd[-1] = -2.0
    f_dd = np.ones(N)
    w = np.ones(N)
    w[-1] = 0.0
    d = w + lam * diag_dd
    e = lam * e_dd
    f = lam * f_dd
    rhs = np.concatenate([y, [0.0]]) * w
    z = _solve_pentadiagonal(d, e, f, rhs)
    return float(z[-1]), z[:m], {}


def _fit_huber(y: np.ndarray, delta: float = 1.35, iters: int = 30):
    """Regressão robusta de Huber — reta ajustada por mínimos quadrados
    reponderados (IRLS): resíduos grandes (outliers) recebem peso menor, tornando
    a tendência menos sensível a sorteios atípicos."""
    x = np.arange(len(y), dtype=float)
    b, a = np.polyfit(x, y, 1)  # [inclinacao, intercepto]
    for _ in range(iters):
        r = y - (a + b * x)
        mad = np.median(np.abs(r - np.median(r)))
        s = 1.4826 * mad if mad > 0 else (np.std(r) or 1.0)
        ru = np.abs(r) / s
        w = np.where(ru <= delta, 1.0, delta / np.maximum(ru, 1e-9))
        sw = w.sum()
        mx = (w * x).sum() / sw
        my = (w * y).sum() / sw
        var = (w * (x - mx) ** 2).sum()
        cov = (w * (x - mx) * (y - my)).sum()
        nb = cov / var if var > 0 else 0.0
        na = my - nb * mx
        if abs(nb - b) < 1e-9 and abs(na - a) < 1e-9:
            a, b = na, nb
            break
        a, b = na, nb
    return float(a + b * len(y)), a + b * x, {}


def _fit_mm_linear(y: np.ndarray, janela: int = 10):
    """Média móvel + extrapolação linear — suaviza a série com média móvel
    (janela configurável) e ajusta uma reta sobre o resultado, projetando a
    tendência recente para o próximo sorteio."""
    n = len(y)
    x = np.arange(n, dtype=float)
    k = max(1, min(janela, n))
    suav = np.convolve(y, np.ones(k) / k, mode="valid")
    xs = np.arange(k - 1, n, dtype=float)
    if len(xs) >= 2:
        b, a = np.polyfit(xs, suav, 1)
    else:
        b, a = 0.0, float(y.mean())
    return float(a + b * n), a + b * x, {"janela": k}


METODOS = {
    "polinomial": _fit_polinomial,
    "lsq":        _fit_lsq,
    "lowess":     _fit_lowess,
    "spline":     _fit_spline,
    "huber":      _fit_huber,
    "mm_linear":  _fit_mm_linear,
}


def extrapolar(
    loteria: str,
    n_dezenas: int,
    metodo: str = "polinomial",
    ultimos_n: int = 500,
    **params,
) -> dict:
    """
    Extrapolação para um jogo de `n_dezenas` dezenas usando o método indicado.

    Para cada uma das `n_dezenas` posições (quantis), ajusta o modelo escolhido à
    série histórica e estima o próximo valor. O jogo sugerido é o conjunto de
    valores extrapolados, arredondado para inteiros únicos dentro da faixa.
    `metodo` deve ser uma chave de `METODOS`; `params` são repassados ao ajuste.
    """
    if metodo not in METODOS:
        raise ValueError(f"método desconhecido: {metodo!r} (use {sorted(METODOS)})")
    _validar_inteiro_positivo(n_dezenas, "n_dezenas")
    _validar_ultimos_n(ultimos_n)
    fit = METODOS[metodo]

    series = series_por_quantil(loteria, n_dezenas, ultimos_n)
    todos_nums = sorted({n for s in carregar_sorteios(loteria) for n in s["dezenas"]})
    n_min, n_max = min(todos_nums), max(todos_nums)

    posicoes = []
    extrapolados: list[float] = []
    for pos, serie in enumerate(series):
        proximo, ajuste, extras = fit(serie, **params)
        ajuste = np.asarray(ajuste, dtype=float)
        serie_fit = serie[-len(ajuste):] if len(ajuste) < len(serie) else serie
        ss_res = float(np.sum((serie_fit - ajuste) ** 2))
        ss_tot = float(np.sum((serie_fit - serie_fit.mean()) ** 2))
        r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
        posicoes.append({
            "posicao": pos + 1,
            "serie": serie_fit.tolist(),
            "ajuste": [round(float(a), 2) for a in ajuste],
            "extrapolado": round(float(proximo), 2),
            "r2": round(r2, 3),
            "media_historica": round(float(np.mean(serie_fit)), 2),
            "desvio_historico": round(float(np.std(serie_fit)), 2),
            **extras,
        })
        extrapolados.append(float(proximo))

    return {
        "posicoes": posicoes,
        "jogo_sugerido": _dezenas_unicas(extrapolados, n_min, n_max),
        "n_dezenas": n_dezenas,
        "metodo": metodo,
        "params": params,
        "n_min": n_min,
        "n_max": n_max,
        "n_treino": len(posicoes[0]["serie"]) if posicoes else 0,
    }


def extrapolar_polinomial(
    loteria: str,
    n_dezenas: int,
    grau: int = 3,
    ultimos_n: int = 500,
) -> dict:
    """Atalho retrocompatível para a extrapolação polinomial."""
    res = extrapolar(loteria, n_dezenas, "polinomial", ultimos_n, grau=grau)
    res["grau"] = grau
    return res

"""
Extrapolação por posição: para cada posição (1ª, 2ª, ..., Nª dezena do sorteio
em ordem crescente), trata a série histórica como uma sequência temporal e
tenta estimar o próximo valor usando múltiplos métodos.

Nota: loterias são eventos independentes — a extrapolação detecta padrões
estatísticos na série, não causalidade. Valores resultantes são indicativos.
"""
import numpy as np
from .base import carregar_sorteios


def series_por_posicao(loteria: str, ultimos_n: int = None) -> list[np.ndarray]:
    """
    Retorna lista de arrays, um por posição.
    serie[0] = sequência da 1ª menor dezena de cada sorteio.
    """
    sorteios = carregar_sorteios(loteria)
    if ultimos_n:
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

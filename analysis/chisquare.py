import math
from collections import Counter
from .base import carregar_sorteios, todos_numeros


def _chisq_pvalue(chi2_stat: float, df: int) -> float:
    """P-value via Wilson-Hilferty normal approximation. Accurate for df >= 3."""
    if chi2_stat <= 0 or df < 1:
        return 1.0
    # z ~ N(0,1) approximation of chi-square tail
    z = ((chi2_stat / df) ** (1 / 3) - (1 - 2 / (9 * df))) / (2 / (9 * df)) ** 0.5
    return max(0.0, min(1.0, 0.5 * math.erfc(z / math.sqrt(2))))


def teste_uniformidade(loteria: str, ultimos_n: int = None) -> dict:
    """
    Qui-quadrado de uniformidade: verifica se todas as dezenas têm
    a mesma probabilidade de sorteio.
    H0: distribuição uniforme (loteria justa).
    """
    sorteios = carregar_sorteios(loteria)
    if ultimos_n:
        sorteios = sorteios[-ultimos_n:]
    if not sorteios:
        return {}

    todos = todos_numeros(sorteios)
    freq = Counter(todos)
    universo = sorted({n for s in sorteios for n in s["dezenas"]})
    n_numeros = len(universo)
    total = len(todos)
    freq_esperada = total / n_numeros

    chi2 = sum((freq.get(n, 0) - freq_esperada) ** 2 / freq_esperada for n in universo)
    df = n_numeros - 1
    p_valor = _chisq_pvalue(chi2, df)

    return {
        "chi2": round(chi2, 4),
        "graus_liberdade": df,
        "p_valor": round(p_valor, 6),
        "freq_esperada": round(freq_esperada, 2),
        "n_numeros": n_numeros,
        "total_sorteios": len(sorteios),
        "total_dezenas": total,
        "uniforme": p_valor >= 0.05,
    }


def zscore_numeros(loteria: str, ultimos_n: int = None) -> list[dict]:
    """
    Z-score de cada número em relação à frequência esperada.
    Usa modelo binomial: cada sorteio é uma Bernoulli independente.
    |z| > 2 → atípico a 95%; |z| > 3 → atípico a 99.7%.
    """
    sorteios = carregar_sorteios(loteria)
    if ultimos_n:
        sorteios = sorteios[-ultimos_n:]
    if not sorteios:
        return []

    n_sorteios = len(sorteios)
    dezenas_por_jogo = len(sorteios[0]["dezenas"])
    universo = sorted({n for s in sorteios for n in s["dezenas"]})
    n_numeros = len(universo)
    freq = Counter(todos_numeros(sorteios))

    p = dezenas_por_jogo / n_numeros
    freq_esperada = n_sorteios * p
    desvio = (n_sorteios * p * (1 - p)) ** 0.5

    resultado = []
    for num in universo:
        f = freq.get(num, 0)
        z = (f - freq_esperada) / desvio if desvio > 0 else 0.0
        resultado.append({
            "numero": num,
            "frequencia": f,
            "freq_esperada": round(freq_esperada, 2),
            "zscore": round(z, 3),
            "nivel": (
                "normal" if abs(z) < 2
                else "atípico (95%)" if abs(z) < 3
                else "muito atípico (99.7%)"
            ),
        })

    return sorted(resultado, key=lambda x: abs(x["zscore"]), reverse=True)

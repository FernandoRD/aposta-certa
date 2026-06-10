from collections import Counter
from itertools import combinations
from .base import carregar_sorteios


def _pares_esperados(total_sorteios: int, freq_a: int, freq_b: int) -> float:
    """Frequência esperada de co-ocorrência assumindo independência."""
    p_a = freq_a / total_sorteios
    p_b = freq_b / total_sorteios
    return p_a * p_b * total_sorteios


def pares_correlacionados(
    loteria: str, ultimos_n: int = None, min_sorteios: int = 200
) -> list[dict]:
    """
    Retorna pares de números ordenados pelo índice de correlação:
        lift = frequencia_observada / frequencia_esperada
    Lift > 1 → saem juntos mais que o esperado pelo acaso.
    Lift < 1 → saem juntos menos que o esperado.
    """
    sorteios = carregar_sorteios(loteria)
    if ultimos_n:
        sorteios = sorteios[-ultimos_n:]
    if len(sorteios) < min_sorteios:
        return []

    total = len(sorteios)

    freq_individual = Counter(n for s in sorteios for n in s["dezenas"])
    freq_pares = Counter(
        par
        for s in sorteios
        for par in combinations(sorted(s["dezenas"]), 2)
    )

    resultado = []
    for (a, b), obs in freq_pares.most_common():
        esperado = _pares_esperados(total, freq_individual[a], freq_individual[b])
        if esperado == 0:
            continue
        lift = obs / esperado
        resultado.append({
            "par": (a, b),
            "observado": obs,
            "esperado": round(esperado, 2),
            "lift": round(lift, 4),
            "pct_sorteios": round(obs / total * 100, 2),
        })

    return sorted(resultado, key=lambda x: x["lift"], reverse=True)


def trios_frequentes(
    loteria: str, top_n: int = 20, ultimos_n: int = None
) -> list[dict]:
    """Trios que aparecem juntos com maior frequência absoluta."""
    sorteios = carregar_sorteios(loteria)
    if ultimos_n:
        sorteios = sorteios[-ultimos_n:]

    total = len(sorteios)
    freq_trios = Counter(
        trio
        for s in sorteios
        for trio in combinations(sorted(s["dezenas"]), 3)
    )

    return [
        {"trio": trio, "contagem": count, "pct_sorteios": round(count / total * 100, 2)}
        for trio, count in freq_trios.most_common(top_n)
    ]

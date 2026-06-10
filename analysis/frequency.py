from collections import Counter
from .base import carregar_sorteios, todos_numeros


def frequencia_dezenas(loteria: str, ultimos_n: int = None) -> dict[int, int]:
    """Contagem de vezes que cada número foi sorteado."""
    sorteios = carregar_sorteios(loteria)
    if ultimos_n:
        sorteios = sorteios[-ultimos_n:]
    return dict(Counter(todos_numeros(sorteios)).most_common())


def ranking_dezenas(loteria: str, ultimos_n: int = None) -> list[tuple[int, int, float]]:
    """
    Retorna lista de (numero, contagem, percentual) ordenada por frequência.
    Percentual = % dos sorteios em que o número apareceu.
    """
    sorteios = carregar_sorteios(loteria)
    if ultimos_n:
        sorteios = sorteios[-ultimos_n:]
    if not sorteios:
        return []

    total_sorteios = len(sorteios)
    freq = Counter(todos_numeros(sorteios))
    return [
        (num, count, round(count / total_sorteios * 100, 2))
        for num, count in freq.most_common()
    ]


def dezenas_quentes(loteria: str, top_n: int = 10, ultimos_n: int = None) -> list[int]:
    """Números sorteados com mais frequência."""
    ranking = ranking_dezenas(loteria, ultimos_n)
    return [num for num, _, _ in ranking[:top_n]]


def dezenas_frias(loteria: str, top_n: int = 10, ultimos_n: int = None) -> list[int]:
    """Números sorteados com menos frequência."""
    ranking = ranking_dezenas(loteria, ultimos_n)
    return [num for num, _, _ in ranking[-top_n:]]


def frequencia_por_periodo(
    loteria: str, janela: int = 100
) -> dict[str, dict[int, int]]:
    """
    Divide o histórico em janelas de `janela` concursos e calcula
    a frequência em cada período. Útil para detectar variações ao longo do tempo.
    """
    sorteios = carregar_sorteios(loteria)
    periodos = {}
    for i in range(0, len(sorteios), janela):
        bloco = sorteios[i:i + janela]
        label = f"{bloco[0]['concurso']}-{bloco[-1]['concurso']}"
        periodos[label] = dict(Counter(todos_numeros(bloco)))
    return periodos

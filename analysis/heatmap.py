from itertools import combinations
from .base import carregar_sorteios


def matriz_coocorrencia(loteria: str, ultimos_n: int = None) -> dict[tuple[int, int], int]:
    """
    Retorna dicionário {(a, b): contagem} para todos os pares,
    com a < b.
    """
    sorteios = carregar_sorteios(loteria)
    if ultimos_n:
        sorteios = sorteios[-ultimos_n:]

    matriz: dict[tuple[int, int], int] = {}
    for s in sorteios:
        for par in combinations(sorted(s["dezenas"]), 2):
            matriz[par] = matriz.get(par, 0) + 1
    return matriz


def todos_numeros_disponiveis(loteria: str) -> list[int]:
    sorteios = carregar_sorteios(loteria)
    return sorted({n for s in sorteios for n in s["dezenas"]})


def matriz_como_grade(
    loteria: str, ultimos_n: int = None
) -> tuple[list[int], list[list[int]]]:
    """
    Retorna (numeros, grade) onde grade[i][j] = contagem de co-ocorrência
    entre numeros[i] e numeros[j]. Diagonal = 0.
    """
    nums = todos_numeros_disponiveis(loteria)
    idx = {n: i for i, n in enumerate(nums)}
    n = len(nums)
    grade = [[0] * n for _ in range(n)]

    matriz = matriz_coocorrencia(loteria, ultimos_n)
    for (a, b), count in matriz.items():
        i, j = idx[a], idx[b]
        grade[i][j] = count
        grade[j][i] = count

    return nums, grade

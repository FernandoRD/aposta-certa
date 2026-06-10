from collections import Counter
from .base import carregar_sorteios


def paridade(sorteio: list[int]) -> tuple[int, int]:
    """Retorna (qtd_pares, qtd_impares) de um sorteio."""
    pares = sum(1 for n in sorteio if n % 2 == 0)
    return pares, len(sorteio) - pares


def distribuicao_paridade(loteria: str) -> dict[tuple, int]:
    """Frequência de cada combinação (pares, ímpares) no histórico."""
    sorteios = carregar_sorteios(loteria)
    return dict(Counter(paridade(s["dezenas"]) for s in sorteios).most_common())


def soma_dezenas(sorteio: list[int]) -> int:
    return sum(sorteio)


def estatisticas_soma(loteria: str) -> dict:
    """Média, mín, máx e desvio padrão da soma das dezenas por sorteio."""
    sorteios = carregar_sorteios(loteria)
    if not sorteios:
        return {}
    somas = [soma_dezenas(s["dezenas"]) for s in sorteios]
    media = sum(somas) / len(somas)
    variancia = sum((s - media) ** 2 for s in somas) / len(somas)
    return {
        "media": round(media, 2),
        "minimo": min(somas),
        "maximo": max(somas),
        "desvio_padrao": round(variancia ** 0.5, 2),
        "percentil_25": sorted(somas)[len(somas) // 4],
        "percentil_75": sorted(somas)[len(somas) * 3 // 4],
    }


def faixas_dezenas(sorteio: list[int], faixas: list[tuple[int, int]]) -> list[int]:
    """Conta quantos números caem em cada faixa."""
    return [sum(1 for n in sorteio if inicio <= n <= fim) for inicio, fim in faixas]


def distribuicao_faixas(
    loteria: str, faixas: list[tuple[int, int]] = None
) -> dict[str, dict]:
    """
    Analisa como os números se distribuem entre faixas (décadas).
    Padrão para Mega-Sena: décadas 1-10, 11-20, 21-30, 31-40, 41-50, 51-60.
    """
    sorteios = carregar_sorteios(loteria)
    if not sorteios:
        return {}

    if faixas is None:
        todos = [n for s in sorteios for n in s["dezenas"]]
        maximo = max(todos)
        faixas = [(i, min(i + 9, maximo)) for i in range(1, maximo + 1, 10)]

    labels = [f"{a}-{b}" for a, b in faixas]
    contagens = [[] for _ in faixas]

    for s in sorteios:
        dist = faixas_dezenas(s["dezenas"], faixas)
        for i, qtd in enumerate(dist):
            contagens[i].append(qtd)

    resultado = {}
    for label, counts in zip(labels, contagens):
        if not counts:
            continue
        media = sum(counts) / len(counts)
        resultado[label] = {
            "media_por_sorteio": round(media, 3),
            "min": min(counts),
            "max": max(counts),
        }
    return resultado


def numeros_consecutivos(sorteio: list[int]) -> int:
    """Conta pares de números consecutivos em um sorteio."""
    s = sorted(sorteio)
    return sum(1 for i in range(len(s) - 1) if s[i + 1] - s[i] == 1)


def distribuicao_consecutivos(loteria: str) -> dict[int, int]:
    """Frequência do número de consecutivos por sorteio."""
    sorteios = carregar_sorteios(loteria)
    return dict(Counter(numeros_consecutivos(s["dezenas"]) for s in sorteios).most_common())


def quadrante(n: int) -> int:
    """Retorna o quadrante (1-4) de uma dezena no volante 10×6 da Mega-Sena.

    Grade: colunas 1-10, linhas 1-6 (linha 1 = dezenas 01-10, etc.)
    Q1=topo-esq, Q2=topo-dir, Q3=base-esq, Q4=base-dir — 15 números cada.
    """
    col = (n - 1) % 10 + 1
    row = (n - 1) // 10 + 1
    if col <= 5:
        return 1 if row <= 3 else 3
    else:
        return 2 if row <= 3 else 4


def distribuicao_quadrantes(loteria: str) -> dict[int, int]:
    """Frequência de quantos quadrantes distintos são cobertos por sorteio."""
    sorteios = carregar_sorteios(loteria)
    return dict(
        Counter(len({quadrante(n) for n in s["dezenas"]}) for s in sorteios).most_common()
    )


def distribuicao_finais(loteria: str) -> dict[int, int]:
    """Frequência do máximo de repetições de um mesmo dígito final por sorteio."""
    sorteios = carregar_sorteios(loteria)

    def _max_rep(dezenas: list[int]) -> int:
        return max(Counter(n % 10 for n in dezenas).values())

    return dict(Counter(_max_rep(s["dezenas"]) for s in sorteios).most_common())

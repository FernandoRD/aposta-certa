from collections import Counter
from .base import carregar_sorteios


def repeticoes_consecutivas(loteria: str) -> list[dict]:
    """
    Para cada par de sorteios consecutivos, conta quantas dezenas se repetiram.
    Retorna lista de {concurso, repeticoes, dezenas_repetidas}.
    """
    sorteios = carregar_sorteios(loteria)
    resultado = []
    for i in range(1, len(sorteios)):
        ant = set(sorteios[i - 1]["dezenas"])
        atual = set(sorteios[i]["dezenas"])
        repetidas = sorted(ant & atual)
        resultado.append({
            "concurso": sorteios[i]["concurso"],
            "repeticoes": len(repetidas),
            "dezenas_repetidas": repetidas,
        })
    return resultado


def distribuicao_repeticoes(loteria: str) -> dict[int, int]:
    """Frequência de cada quantidade de repetições (0, 1, 2, ...)."""
    reps = repeticoes_consecutivas(loteria)
    return dict(Counter(r["repeticoes"] for r in reps).most_common())


def media_repeticoes(loteria: str) -> float:
    reps = repeticoes_consecutivas(loteria)
    if not reps:
        return 0.0
    return sum(r["repeticoes"] for r in reps) / len(reps)


def numeros_com_mais_repeticoes(loteria: str, top_n: int = 10) -> list[dict]:
    """Quais números aparecem mais vezes como repetidos de um concurso para outro."""
    reps = repeticoes_consecutivas(loteria)
    contagem = Counter(n for r in reps for n in r["dezenas_repetidas"])
    total = len(reps)
    return [
        {"numero": num, "vezes_repetido": count, "pct": round(count / total * 100, 2)}
        for num, count in contagem.most_common(top_n)
    ]


def serie_temporal_repeticoes(loteria: str, janela: int = 50) -> list[dict]:
    """Média móvel de repetições ao longo do tempo."""
    reps = repeticoes_consecutivas(loteria)
    resultado = []
    for i in range(janela - 1, len(reps)):
        bloco = reps[i - janela + 1: i + 1]
        media = sum(r["repeticoes"] for r in bloco) / janela
        resultado.append({
            "concurso": reps[i]["concurso"],
            "media_movel": round(media, 3),
        })
    return resultado

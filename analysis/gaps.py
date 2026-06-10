from .base import carregar_sorteios


def gaps_atuais(loteria: str) -> list[dict]:
    """
    Para cada número, retorna quantos concursos se passaram desde sua última aparição.
    Ordenado do maior gap (mais atrasado) para o menor.
    """
    sorteios = carregar_sorteios(loteria)
    if not sorteios:
        return []

    ultimo_concurso = sorteios[-1]["concurso"]
    ultima_vez: dict[int, int] = {}

    for s in sorteios:
        for n in s["dezenas"]:
            ultima_vez[n] = s["concurso"]

    resultado = []
    for num, concurso in ultima_vez.items():
        gap = ultimo_concurso - concurso
        resultado.append({"numero": num, "gap": gap, "ultimo_concurso": concurso})

    return sorted(resultado, key=lambda x: x["gap"], reverse=True)


def historico_gaps(loteria: str, numero: int) -> list[int]:
    """
    Retorna o histórico de intervalos entre aparições de um número específico.
    Útil para calcular o gap médio e desvio padrão de um número.
    """
    sorteios = carregar_sorteios(loteria)
    aparicoes = [s["concurso"] for s in sorteios if numero in s["dezenas"]]

    if len(aparicoes) < 2:
        return []

    return [aparicoes[i] - aparicoes[i - 1] for i in range(1, len(aparicoes))]


def estatisticas_gap(loteria: str, numero: int) -> dict:
    """Gap médio, mínimo, máximo e desvio padrão de um número."""
    gaps = historico_gaps(loteria, numero)
    if not gaps:
        return {}

    media = sum(gaps) / len(gaps)
    variancia = sum((g - media) ** 2 for g in gaps) / len(gaps)
    return {
        "numero": numero,
        "gap_medio": round(media, 2),
        "gap_min": min(gaps),
        "gap_max": max(gaps),
        "desvio_padrao": round(variancia ** 0.5, 2),
        "total_aparicoes": len(gaps) + 1,
    }


def numeros_atrasados(loteria: str, fator: float = 1.5) -> list[dict]:
    """
    Retorna números cujo gap atual supera `fator` vezes o gap médio histórico.
    Indica números que estão demorando mais que o normal para aparecer.
    """
    gaps = gaps_atuais(loteria)
    sorteios = carregar_sorteios(loteria)

    resultado = []
    for item in gaps:
        num = item["numero"]
        stats = estatisticas_gap(loteria, num)
        if not stats or stats["gap_medio"] == 0:
            continue
        razao = item["gap"] / stats["gap_medio"]
        if razao >= fator:
            resultado.append({
                "numero": num,
                "gap_atual": item["gap"],
                "gap_medio": stats["gap_medio"],
                "razao": round(razao, 2),
            })

    return sorted(resultado, key=lambda x: x["razao"], reverse=True)

from .base import carregar_sorteios


def conferir_jogo(loteria: str, jogo: list[int], ultimos_n: int | None = None) -> list[dict]:
    """Retorna lista de resultados do jogo contra cada concurso histórico."""
    sorteios = carregar_sorteios(loteria)
    if ultimos_n:
        sorteios = sorteios[-ultimos_n:]
    jogo_set = set(jogo)

    resultados = []
    for s in sorteios:
        dezenas = set(s["dezenas"])
        acertos = jogo_set & dezenas
        resultados.append({
            "concurso": s["concurso"],
            "data": s["data"],
            "dezenas": sorted(s["dezenas"]),
            "acertos": sorted(acertos),
            "n_acertos": len(acertos),
        })

    return sorted(resultados, key=lambda x: x["concurso"], reverse=True)


def estatisticas_conferencia(resultados: list[dict], tamanho_jogo: int) -> dict:
    """Agrega estatísticas sobre os resultados de conferência."""
    if not resultados:
        return {}

    contagem = {}
    for r in resultados:
        n = r["n_acertos"]
        contagem[n] = contagem.get(n, 0) + 1

    total = len(resultados)
    melhor = max(resultados, key=lambda x: x["n_acertos"])
    media = sum(r["n_acertos"] for r in resultados) / total

    return {
        "total_concursos": total,
        "media_acertos": round(media, 2),
        "melhor_resultado": melhor,
        "distribuicao": contagem,
    }

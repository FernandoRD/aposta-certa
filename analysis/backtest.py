from collections import Counter
import random
from typing import Optional
from .base import carregar_sorteios

ESTRATEGIAS_VALIDAS = frozenset({"aleatorio", "quente", "frio", "atrasado", "balanceado"})


def _validar_inteiro_positivo(valor: int, nome: str) -> None:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 1:
        raise ValueError(f"{nome} inválido: {valor!r} (deve ser inteiro >= 1)")


def _gerar_jogo_com_historico(
    sorteios_anteriores: list[dict],
    tamanho: int,
    estrategia: str,
    rng: Optional[random.Random] = None,
) -> list[int]:
    """Gera um jogo usando apenas o histórico disponível até aquele momento."""
    _validar_inteiro_positivo(tamanho, "tamanho")
    if estrategia not in ESTRATEGIAS_VALIDAS:
        raise ValueError(
            f"estratégia inválida: {estrategia!r} (use {sorted(ESTRATEGIAS_VALIDAS)})"
        )
    if not sorteios_anteriores:
        return []

    rng = rng if rng is not None else random.Random()

    todos = sorted({n for s in sorteios_anteriores for n in s["dezenas"]})
    if len(todos) < tamanho:
        return []

    freq = Counter(n for s in sorteios_anteriores for n in s["dezenas"])
    ultimo = sorteios_anteriores[-1]["concurso"]

    ultima_vez = {}
    for s in sorteios_anteriores:
        for n in s["dezenas"]:
            ultima_vez[n] = s["concurso"]

    if estrategia == "aleatorio":
        return sorted(rng.sample(todos, tamanho))

    if estrategia == "quente":
        pool = [n for n, _ in freq.most_common(20)]
        if len(pool) < tamanho:
            pool = todos
        return sorted(rng.sample(pool, tamanho))

    if estrategia == "frio":
        pool = [n for n, _ in freq.most_common()[:-21:-1]]
        if len(pool) < tamanho:
            pool = todos
        return sorted(rng.sample(pool, tamanho))

    if estrategia == "atrasado":
        gaps = sorted(todos, key=lambda n: ultimo - ultima_vez.get(n, 0), reverse=True)
        pool = gaps[:20] if len(gaps) >= tamanho else todos
        return sorted(rng.sample(pool, tamanho))

    # balanceado
    quentes = [n for n, _ in freq.most_common(20)]
    atrasados = sorted(todos, key=lambda n: ultimo - ultima_vez.get(n, 0), reverse=True)[:20]
    frias = [n for n, _ in freq.most_common()[:-21:-1]]

    escolhidos = set()

    for pool, qtd in [(quentes, tamanho // 2), (atrasados, tamanho // 4)]:
        disponivel = [n for n in pool if n not in escolhidos]
        escolhidos.update(rng.sample(disponivel, min(qtd, len(disponivel))))

    qtd_frias = tamanho - len(escolhidos)
    disponivel = [n for n in frias if n not in escolhidos]
    escolhidos.update(rng.sample(disponivel, min(qtd_frias, len(disponivel))))

    restantes = [n for n in todos if n not in escolhidos]
    while len(escolhidos) < tamanho and restantes:
        n = rng.choice(restantes)
        escolhidos.add(n)
        restantes = [x for x in restantes if x not in escolhidos]

    return sorted(list(escolhidos)[:tamanho])


def backtest(
    loteria: str,
    estrategia: str = "balanceado",
    janela_historico: int = 200,
    ultimos_n_concursos: int = 100,
    seed: int = 42,
) -> dict:
    """
    Simula a estratégia nos últimos `ultimos_n_concursos` sorteios.
    Para cada concurso testado, usa apenas os `janela_historico` sorteios
    anteriores para gerar o jogo e conta os acertos.

    Retorna estatísticas de acertos comparando com baseline aleatório.
    """
    _validar_inteiro_positivo(janela_historico, "janela_historico")
    _validar_inteiro_positivo(ultimos_n_concursos, "ultimos_n_concursos")
    if estrategia not in ESTRATEGIAS_VALIDAS:
        raise ValueError(
            f"estratégia inválida: {estrategia!r} (use {sorted(ESTRATEGIAS_VALIDAS)})"
        )

    rng = random.Random(seed)

    sorteios = carregar_sorteios(loteria)
    if len(sorteios) < janela_historico + ultimos_n_concursos:
        return {}

    tamanho = len(sorteios[0]["dezenas"])
    inicio = len(sorteios) - ultimos_n_concursos

    acertos_estrategia: list[int] = []
    acertos_aleatorio: list[int] = []
    detalhes: list[dict] = []

    for i in range(inicio, len(sorteios)):
        historico = sorteios[max(0, i - janela_historico): i]
        real = set(sorteios[i]["dezenas"])

        jogo_estrategia = _gerar_jogo_com_historico(historico, tamanho, estrategia, rng=rng)
        jogo_aleatorio = _gerar_jogo_com_historico(historico, tamanho, "aleatorio", rng=rng)

        if not jogo_estrategia or not jogo_aleatorio:
            continue

        ac_est = len(set(jogo_estrategia) & real)
        ac_ale = len(set(jogo_aleatorio) & real)

        acertos_estrategia.append(ac_est)
        acertos_aleatorio.append(ac_ale)
        detalhes.append({
            "concurso": sorteios[i]["concurso"],
            "acertos_estrategia": ac_est,
            "acertos_aleatorio": ac_ale,
            "jogo": jogo_estrategia,
            "real": sorted(real),
        })

    if not acertos_estrategia:
        return {}

    def stats(lista):
        media = sum(lista) / len(lista)
        dist = dict(Counter(lista).most_common())
        return {"media": round(media, 3), "distribuicao": dist}

    return {
        "estrategia": estrategia,
        "concursos_testados": len(acertos_estrategia),
        "tamanho_jogo": tamanho,
        "estrategia_stats": stats(acertos_estrategia),
        "aleatorio_stats": stats(acertos_aleatorio),
        "detalhes": detalhes,
        "vantagem": round(
            sum(acertos_estrategia) / len(acertos_estrategia)
            - sum(acertos_aleatorio) / len(acertos_aleatorio),
            4,
        ),
    }

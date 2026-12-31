import math
import random
from collections import Counter
from .base import carregar_sorteios
from .frequency import dezenas_quentes, dezenas_frias
from .gaps import numeros_atrasados
from .distribution import (
    estatisticas_soma,
    paridade,
    distribuicao_paridade,
    quadrante,
)


def _soma_ok(dezenas: list[int], stats: dict, tolerancia: float = 1.2) -> bool:
    """Verifica se a soma do jogo está dentro da faixa histórica normal."""
    if not stats:
        return True
    soma = sum(dezenas)
    return abs(soma - stats["media"]) <= stats["desvio_padrao"] * tolerancia


def _paridade_ok(dezenas: list[int], validas_paridade: frozenset[tuple[int, int]]) -> bool:
    """Verifica se a relação par/ímpar está entre as 3 combinações mais comuns."""
    if not validas_paridade:
        return True
    return paridade(dezenas) in validas_paridade


def _consecutivos_ok(dezenas: list[int]) -> bool:
    """Rejeita jogos com 3 ou mais números em sequência consecutiva."""
    if len(dezenas) > 20:
        return True
    s = sorted(dezenas)
    seq = 1
    for i in range(1, len(s)):
        if s[i] - s[i - 1] == 1:
            seq += 1
            if seq >= 3:
                return False
        else:
            seq = 1
    return True


def _quadrantes_ok(dezenas: list[int]) -> bool:
    """Exige cobertura de pelo menos 3 dos 4 quadrantes do volante."""
    return len({quadrante(n) for n in dezenas}) >= 3


def _finais_ok(dezenas: list[int]) -> bool:
    """Rejeita jogos onde mais de 2 dezenas terminam com o mesmo dígito."""
    # Com mais de 20 dezenas (ex.: Lotomania=50), há apenas 10 dígitos finais (0-9),
    # tornando impossível ter no máximo 2 ocorrências por dígito.
    if len(dezenas) > 20:
        return True
    return max(Counter(n % 10 for n in dezenas).values()) <= 2


def _valido(
    dezenas: list[int],
    stats: dict,
    validas_paridade: frozenset[tuple[int, int]],
    tamanho_base: int,
) -> bool:
    tamanho_natural = len(dezenas) == tamanho_base
    if tamanho_natural and not _soma_ok(dezenas, stats):
        return False
    if tamanho_natural and not _paridade_ok(dezenas, validas_paridade):
        return False
    return (
        _consecutivos_ok(dezenas)
        and _quadrantes_ok(dezenas)
        and _finais_ok(dezenas)
    )


def _preparar_contexto(loteria: str, estrategia: str) -> dict:
    """Pré-calcula estatísticas e pools históricos da loteria uma única vez."""
    sorteios = carregar_sorteios(loteria)
    if not sorteios:
        raise ValueError(f"Sem dados para '{loteria}'. Execute a coleta primeiro.")

    todos = sorted({n for s in sorteios for n in s["dezenas"]})
    tamanho_base = len(sorteios[-1]["dezenas"])
    stats = estatisticas_soma(loteria)
    dist_par = distribuicao_paridade(loteria)
    validas_paridade = frozenset(
        c for c, _ in sorted(dist_par.items(), key=lambda x: -x[1])[:3]
    )

    if estrategia == "aleatorio":
        quentes: list[int] = []
        frias: list[int] = []
        atrasados: list[int] = []
    else:
        quentes = dezenas_quentes(loteria, top_n=20)
        frias = dezenas_frias(loteria, top_n=20)
        atrasados = [x["numero"] for x in numeros_atrasados(loteria, fator=1.2)]

    return {
        "todos": todos,
        "tamanho_base": tamanho_base,
        "stats": stats,
        "validas_paridade": validas_paridade,
        "quentes": quentes,
        "frias": frias,
        "atrasados": atrasados,
    }


def _pool_ativo(ctx: dict, tamanho: int, estrategia: str) -> list[int]:
    todos = ctx["todos"]
    if estrategia == "quente":
        return ctx["quentes"] if len(ctx["quentes"]) >= tamanho else todos
    if estrategia == "frio":
        return ctx["frias"] if len(ctx["frias"]) >= tamanho else todos
    if estrategia == "atrasado":
        return ctx["atrasados"] if len(ctx["atrasados"]) >= tamanho else todos
    return todos


def _gerar_jogo_com_contexto(
    ctx: dict,
    tamanho: int,
    estrategia: str,
    rng: random.Random,
) -> list[int]:
    todos = ctx["todos"]
    if tamanho <= 0 or tamanho > len(todos):
        raise ValueError(
            f"Tamanho inválido ({tamanho}): deve estar entre 1 e {len(todos)}."
        )

    stats = ctx["stats"]
    validas_paridade = ctx["validas_paridade"]
    tamanho_base = ctx["tamanho_base"]
    max_tentativas = 1000

    if estrategia in ("aleatorio", "quente", "frio", "atrasado"):
        pool = _pool_ativo(ctx, tamanho, estrategia)
        if len(pool) == tamanho:
            return sorted(pool)
        for _ in range(max_tentativas):
            jogo = sorted(rng.sample(pool, tamanho))
            if _valido(jogo, stats, validas_paridade, tamanho_base):
                return jogo
        return sorted(rng.sample(pool, tamanho))

    # balanceado: ~50% quentes, ~25% atrasados, ~25% frias
    quentes = ctx["quentes"]
    frias = ctx["frias"]
    atrasados = ctx["atrasados"]

    if len(todos) == tamanho:
        return sorted(todos)

    n_quentes = tamanho // 2
    n_atrasados = tamanho // 4
    n_frias = tamanho - n_quentes - n_atrasados

    ultimo_jogo: list[int] = []
    for _ in range(max_tentativas):
        escolhidos: set[int] = set()

        pool_q = [n for n in quentes if n not in escolhidos]
        escolhidos.update(rng.sample(pool_q, min(n_quentes, len(pool_q))))

        pool_a = [n for n in atrasados if n not in escolhidos]
        escolhidos.update(rng.sample(pool_a, min(n_atrasados, len(pool_a))))

        pool_f = [n for n in frias if n not in escolhidos]
        escolhidos.update(rng.sample(pool_f, min(n_frias, len(pool_f))))

        if len(escolhidos) < tamanho:
            restantes = [n for n in todos if n not in escolhidos]
            escolhidos.update(rng.sample(restantes, tamanho - len(escolhidos)))

        ultimo_jogo = sorted(list(escolhidos)[:tamanho])
        if _valido(ultimo_jogo, stats, validas_paridade, tamanho_base):
            return ultimo_jogo

    return ultimo_jogo


def gerar_jogo(
    loteria: str,
    tamanho: int = 6,
    estrategia: str = "balanceado",
    seed: int = None,
) -> list[int]:
    """
    Gera um jogo baseado em análise histórica.

    Estratégias:
    - 'balanceado'  : mistura dezenas quentes, frias e atrasadas
    - 'quente'      : favorece dezenas com maior frequência histórica
    - 'frio'        : favorece dezenas com menor frequência histórica
    - 'atrasado'    : favorece dezenas que estão demorando mais que o normal
    - 'aleatorio'   : seleção aleatória pura (baseline de comparação)

    Todos os jogos passam por filtros estatísticos antes de serem retornados:
    soma dentro da faixa histórica (no tamanho natural), equilíbrio par/ímpar
    (no tamanho natural), sem 3+ consecutivos (até 20 dezenas), cobertura de
    ≥3 quadrantes do volante e máx 2 dezenas com mesmo dígito final (até 20 dezenas).
    """
    rng = random.Random(seed)
    ctx = _preparar_contexto(loteria, estrategia)
    return _gerar_jogo_com_contexto(ctx, tamanho, estrategia, rng)


def gerar_multiplos_jogos(
    loteria: str,
    quantidade: int = 5,
    tamanho: int = 6,
    estrategia: str = "balanceado",
) -> list[list[int]]:
    """Gera múltiplos jogos únicos."""
    if quantidade <= 0:
        return []

    ctx = _preparar_contexto(loteria, estrategia)
    pool = _pool_ativo(ctx, tamanho, estrategia)
    if tamanho <= 0 or tamanho > len(ctx["todos"]):
        raise ValueError(
            f"Tamanho inválido ({tamanho}): deve estar entre 1 e {len(ctx['todos'])}."
        )

    max_unicos = math.comb(len(pool), tamanho)
    alvo = min(quantidade, max_unicos)
    if alvo == 0:
        return []

    rng = random.Random()
    jogos: set[tuple[int, ...]] = set()
    tentativas = 0
    max_tentativas = alvo * 10
    while len(jogos) < alvo and tentativas < max_tentativas:
        jogo = tuple(_gerar_jogo_com_contexto(ctx, tamanho, estrategia, rng))
        jogos.add(jogo)
        tentativas += 1
    return [list(j) for j in jogos]

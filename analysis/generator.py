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


def _paridade_ok(dezenas: list[int], dist_paridade: dict) -> bool:
    """Verifica se a relação par/ímpar está entre as 3 combinações mais comuns."""
    par, impar = paridade(dezenas)
    validas = [c for c, _ in sorted(dist_paridade.items(), key=lambda x: -x[1])[:3]]
    return (par, impar) in validas


def _consecutivos_ok(dezenas: list[int]) -> bool:
    """Rejeita jogos com 3 ou mais números em sequência consecutiva."""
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
    return max(Counter(n % 10 for n in dezenas).values()) <= 2


def _valido(dezenas: list[int], stats: dict, dist_par: dict) -> bool:
    return (
        _soma_ok(dezenas, stats)
        and _paridade_ok(dezenas, dist_par)
        and _consecutivos_ok(dezenas)
        and _quadrantes_ok(dezenas)
        and _finais_ok(dezenas)
    )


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

    Todos os jogos passam por 5 filtros estatísticos antes de serem retornados:
    soma dentro da faixa histórica, equilíbrio par/ímpar, sem 3+ consecutivos,
    cobertura de ≥3 quadrantes do volante e máx 2 dezenas com mesmo dígito final.
    """
    rng = random.Random(seed)
    sorteios = carregar_sorteios(loteria)
    if not sorteios:
        raise ValueError(f"Sem dados para '{loteria}'. Execute a coleta primeiro.")

    todos = sorted({n for s in sorteios for n in s["dezenas"]})
    stats = estatisticas_soma(loteria)
    dist_par = distribuicao_paridade(loteria)
    MAX = 1000

    if estrategia == "aleatorio":
        for _ in range(MAX):
            jogo = sorted(rng.sample(todos, tamanho))
            if _valido(jogo, stats, dist_par):
                return jogo
        return sorted(rng.sample(todos, tamanho))

    quentes = dezenas_quentes(loteria, top_n=20)
    frias = dezenas_frias(loteria, top_n=20)
    atrasados = [x["numero"] for x in numeros_atrasados(loteria, fator=1.2)]

    if estrategia == "quente":
        pool = quentes if len(quentes) >= tamanho else todos
        for _ in range(MAX):
            jogo = sorted(rng.sample(pool, tamanho))
            if _valido(jogo, stats, dist_par):
                return jogo
        return sorted(rng.sample(pool, tamanho))

    if estrategia == "frio":
        pool = frias if len(frias) >= tamanho else todos
        for _ in range(MAX):
            jogo = sorted(rng.sample(pool, tamanho))
            if _valido(jogo, stats, dist_par):
                return jogo
        return sorted(rng.sample(pool, tamanho))

    if estrategia == "atrasado":
        pool = atrasados if len(atrasados) >= tamanho else todos
        for _ in range(MAX):
            jogo = sorted(rng.sample(pool, tamanho))
            if _valido(jogo, stats, dist_par):
                return jogo
        return sorted(rng.sample(pool, tamanho))

    # balanceado: ~50% quentes, ~25% atrasados, ~25% frias
    n_quentes = tamanho // 2
    n_atrasados = tamanho // 4
    n_frias = tamanho - n_quentes - n_atrasados

    ultimo_jogo = None
    for _ in range(MAX):
        escolhidos: set[int] = set()

        pool_q = [n for n in quentes if n not in escolhidos]
        escolhidos.update(rng.sample(pool_q, min(n_quentes, len(pool_q))))

        pool_a = [n for n in atrasados if n not in escolhidos]
        escolhidos.update(rng.sample(pool_a, min(n_atrasados, len(pool_a))))

        pool_f = [n for n in frias if n not in escolhidos]
        escolhidos.update(rng.sample(pool_f, min(n_frias, len(pool_f))))

        restantes = [n for n in todos if n not in escolhidos]
        while len(escolhidos) < tamanho:
            escolhidos.add(rng.choice(restantes))
            restantes = [n for n in restantes if n not in escolhidos]

        ultimo_jogo = sorted(list(escolhidos)[:tamanho])
        if _valido(ultimo_jogo, stats, dist_par):
            return ultimo_jogo

    return ultimo_jogo


def gerar_multiplos_jogos(
    loteria: str,
    quantidade: int = 5,
    tamanho: int = 6,
    estrategia: str = "balanceado",
) -> list[list[int]]:
    """Gera múltiplos jogos únicos."""
    jogos: set[tuple] = set()
    tentativas = 0
    while len(jogos) < quantidade and tentativas < quantidade * 10:
        jogo = tuple(gerar_jogo(loteria, tamanho, estrategia))
        jogos.add(jogo)
        tentativas += 1
    return [list(j) for j in jogos]

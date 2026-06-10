import random
from .base import carregar_sorteios
from .frequency import dezenas_quentes, dezenas_frias
from .gaps import numeros_atrasados
from .distribution import estatisticas_soma, paridade


def _soma_ok(dezenas: list[int], stats: dict, tolerancia: float = 1.2) -> bool:
    """Verifica se a soma do jogo está dentro da faixa histórica normal."""
    if not stats:
        return True
    soma = sum(dezenas)
    desvio = stats["desvio_padrao"]
    media = stats["media"]
    return abs(soma - media) <= desvio * tolerancia


def _paridade_ok(dezenas: list[int], dist_paridade: dict, tolerancia: int = 1) -> bool:
    """Verifica se a relação par/ímpar está entre as mais comuns historicamente."""
    par, impar = paridade(dezenas)
    combinacoes_validas = [comb for comb, _ in sorted(dist_paridade.items(), key=lambda x: -x[1])[:3]]
    return (par, impar) in combinacoes_validas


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
    - 'atrasado'    : favorece dezenas que estão demorando mais que o normal
    - 'aleatorio'   : seleção aleatória pura (baseline de comparação)
    """
    rng = random.Random(seed)
    sorteios = carregar_sorteios(loteria)
    if not sorteios:
        raise ValueError(f"Sem dados para '{loteria}'. Execute a coleta primeiro.")

    todos = sorted({n for s in sorteios for n in s["dezenas"]})

    if estrategia == "aleatorio":
        return sorted(rng.sample(todos, tamanho))

    quentes = dezenas_quentes(loteria, top_n=20)
    frias = dezenas_frias(loteria, top_n=20)
    atrasados = [x["numero"] for x in numeros_atrasados(loteria, fator=1.2)]

    if estrategia == "quente":
        pool = quentes if len(quentes) >= tamanho else todos
        return sorted(rng.sample(pool, tamanho))

    if estrategia == "atrasado":
        pool = atrasados if len(atrasados) >= tamanho else todos
        return sorted(rng.sample(pool, tamanho))

    # balanceado: ~50% quentes, ~25% atrasados, ~25% frias
    n_quentes = tamanho // 2
    n_atrasados = tamanho // 4
    n_frias = tamanho - n_quentes - n_atrasados

    escolhidos = set()

    pool_q = [n for n in quentes if n not in escolhidos]
    escolhidos.update(rng.sample(pool_q, min(n_quentes, len(pool_q))))

    pool_a = [n for n in atrasados if n not in escolhidos]
    escolhidos.update(rng.sample(pool_a, min(n_atrasados, len(pool_a))))

    pool_f = [n for n in frias if n not in escolhidos]
    escolhidos.update(rng.sample(pool_f, min(n_frias, len(pool_f))))

    # completa com aleatórios se necessário
    restantes = [n for n in todos if n not in escolhidos]
    while len(escolhidos) < tamanho:
        escolhidos.add(rng.choice(restantes))
        restantes = [n for n in restantes if n not in escolhidos]

    return sorted(list(escolhidos)[:tamanho])


def gerar_multiplos_jogos(
    loteria: str,
    quantidade: int = 5,
    tamanho: int = 6,
    estrategia: str = "balanceado",
) -> list[list[int]]:
    """Gera múltiplos jogos únicos."""
    jogos = set()
    tentativas = 0
    while len(jogos) < quantidade and tentativas < quantidade * 10:
        jogo = tuple(gerar_jogo(loteria, tamanho, estrategia))
        jogos.add(jogo)
        tentativas += 1
    return [list(j) for j in jogos]

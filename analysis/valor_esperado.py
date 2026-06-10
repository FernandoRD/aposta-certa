"""
Análise de valor esperado de uma aposta.

Probabilidades exatas via combinatória (hipergeométrica).
Prêmio estimado a partir dos dados históricos (apenas faixa principal).
"""
import math
from .base import carregar_sorteios


# Configuração por loteria: (pool, sorteadas, aposta_min, custo_aposta, tiers_hits)
# pool       = total de números possíveis
# sorteadas  = dezenas sorteadas por concurso
# aposta_min = dezenas numa aposta mínima (= sorteadas para apostas simples)
# custo      = custo R$ da aposta mínima
# tiers      = lista de acertos que dão prêmio (maior primeiro)
_CONFIG: dict[str, dict] = {
    "megasena":   {"pool": 60,  "sorteadas": 6,  "custo": 5.00,  "tiers": [6, 5, 4]},
    "lotofacil":  {"pool": 25,  "sorteadas": 15, "custo": 3.00,  "tiers": [15, 14, 13, 12, 11]},
    "quina":      {"pool": 80,  "sorteadas": 5,  "custo": 2.50,  "tiers": [5, 4, 3, 2]},
    "lotomania":  {"pool": 100, "sorteadas": 20, "custo": 3.00,  "tiers": [20, 19, 18, 17, 16, 0]},
    "duplasena":  {"pool": 50,  "sorteadas": 6,  "custo": 3.00,  "tiers": [6, 5, 4, 3]},
    "timemania":  {"pool": 80,  "sorteadas": 7,  "custo": 5.00,  "tiers": [7, 6, 5, 4, 3]},
    "diadesorte": {"pool": 31,  "sorteadas": 7,  "custo": 2.50,  "tiers": [7, 6, 5, 4]},
    "supersete":  {"pool": 10,  "sorteadas": 7,  "custo": 2.50,  "tiers": [7, 6, 5, 4, 3]},
}


def _comb(n: int, k: int) -> int:
    if k < 0 or k > n:
        return 0
    return math.comb(n, k)


def probabilidade_tier(pool: int, sorteadas: int, aposta: int, acertos: int) -> float:
    """P(exatamente `acertos` acertos) para aposta de `aposta` dezenas."""
    return _comb(sorteadas, acertos) * _comb(pool - sorteadas, aposta - acertos) / _comb(pool, aposta)


def probabilidades_por_tier(loteria: str) -> list[dict]:
    """Probabilidade exata para cada faixa de prêmio da loteria."""
    cfg = _CONFIG.get(loteria)
    if not cfg:
        return []
    pool, sorteadas, custo = cfg["pool"], cfg["sorteadas"], cfg["custo"]
    aposta = sorteadas  # aposta mínima

    resultado = []
    for hits in cfg["tiers"]:
        p = probabilidade_tier(pool, sorteadas, aposta, hits)
        resultado.append({
            "acertos": hits,
            "probabilidade": p,
            "odds": round(1 / p) if p > 0 else None,
            "prob_pct": round(p * 100, 8),
        })
    return resultado


def jackpot_break_even(loteria: str) -> float:
    """
    Valor mínimo do jackpot para que E[retorno da faixa principal] >= custo da aposta.
    Ignora faixas secundárias (por falta de dados históricos), portanto é uma estimativa
    conservadora — o break-even real é menor.
    """
    cfg = _CONFIG.get(loteria)
    if not cfg:
        return 0.0
    pool, sorteadas, custo = cfg["pool"], cfg["sorteadas"], cfg["custo"]
    aposta = sorteadas
    hits_principal = cfg["tiers"][0]
    p = probabilidade_tier(pool, sorteadas, aposta, hits_principal)
    if p <= 0:
        return float("inf")
    return custo / p


def historico_premio_principal(loteria: str) -> list[dict]:
    """Série histórica de prêmios da faixa principal por concurso."""
    sorteios = carregar_sorteios(loteria)
    resultado = []
    for s in sorteios:
        resultado.append({
            "concurso": s["concurso"],
            "data": s["data"],
            "acumulado": s["acumulado"],
            "valor_acumulado": s["valor_acumulado"],
            "valor_premio_principal": s["valor_premio_principal"],
            "ganhadores_principal": s["ganhadores_principal"],
        })
    return resultado


def estatisticas_premio(loteria: str) -> dict:
    """
    Estatísticas históricas do prêmio principal.
    Separa sorteios com ganhadores dos acumulados.
    """
    hist = historico_premio_principal(loteria)
    if not hist:
        return {}

    com_ganhador = [h["valor_premio_principal"] for h in hist if h["ganhadores_principal"] > 0 and h["valor_premio_principal"] > 0]
    acumulados = [h["valor_acumulado"] for h in hist if h["acumulado"] and h["valor_acumulado"] > 0]

    def _stats(vals: list[float]) -> dict:
        if not vals:
            return {}
        n = len(vals)
        media = sum(vals) / n
        return {
            "n": n,
            "media": media,
            "minimo": min(vals),
            "maximo": max(vals),
        }

    cfg = _CONFIG.get(loteria)
    custo = cfg["custo"] if cfg else None
    pool = cfg["pool"] if cfg else None
    sorteadas = cfg["sorteadas"] if cfg else None
    hits_principal = cfg["tiers"][0] if cfg else None

    p_principal = None
    if pool and sorteadas and hits_principal:
        p_principal = probabilidade_tier(pool, sorteadas, sorteadas, hits_principal)

    stats_premio = _stats(com_ganhador)
    ev_sena = (p_principal * stats_premio["media"] - custo) if (p_principal and stats_premio) else None

    return {
        "custo_aposta": custo,
        "probabilidade_principal": p_principal,
        "odds_principal": round(1 / p_principal) if p_principal else None,
        "jackpot_break_even": jackpot_break_even(loteria),
        "premios_com_ganhador": stats_premio,
        "acumulados_historicos": _stats(acumulados),
        "ev_medio_sena": round(ev_sena, 2) if ev_sena is not None else None,
    }


def curva_ev_jackpot(loteria: str, n_pontos: int = 50) -> list[dict]:
    """
    Série de (jackpot, EV_sena) para plotar a curva de valor esperado
    em função do tamanho do jackpot.
    """
    cfg = _CONFIG.get(loteria)
    if not cfg:
        return []
    pool, sorteadas, custo = cfg["pool"], cfg["sorteadas"], cfg["custo"]
    hits_principal = cfg["tiers"][0]
    p = probabilidade_tier(pool, sorteadas, sorteadas, hits_principal)
    if p <= 0:
        return []

    break_even = custo / p
    # Plota de 0 até 3x o break-even
    max_jackpot = break_even * 3
    step = max_jackpot / n_pontos

    resultado = []
    for i in range(n_pontos + 1):
        jackpot = i * step
        ev = p * jackpot - custo
        resultado.append({
            "jackpot": round(jackpot, 2),
            "ev_sena": round(ev, 2),
        })
    return resultado

from collections import defaultdict
from .base import carregar_sorteios

MESES = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun",
         "Jul", "Ago", "Set", "Out", "Nov", "Dez"]

DIAS_SEMANA = ["Segunda", "Terça", "Quarta", "Quinta",
               "Sexta", "Sábado", "Domingo"]


def _sorteios_com_data(loteria: str):
    return carregar_sorteios(loteria)


def frequencia_por_mes(loteria: str) -> dict[str, dict[int, float]]:
    """
    Retorna {mes_label: {numero: taxa_por_sorteio}} normalizado pela
    quantidade de sorteios naquele mês.
    """
    sorteios = _sorteios_com_data(loteria)
    contagem: dict[int, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    totais: dict[int, int] = defaultdict(int)

    for s in sorteios:
        mes = s["data"].month
        totais[mes] += 1
        for n in s["dezenas"]:
            contagem[mes][n] += 1

    resultado = {}
    for mes in range(1, 13):
        label = MESES[mes - 1]
        total = totais.get(mes, 0)
        if total == 0:
            resultado[label] = {}
            continue
        resultado[label] = {
            num: round(count / total, 4)
            for num, count in contagem[mes].items()
        }
    return resultado


def frequencia_por_dia_semana(loteria: str) -> dict[str, dict[int, float]]:
    """
    Retorna {dia_label: {numero: taxa_por_sorteio}} normalizado
    pela quantidade de sorteios naquele dia da semana.
    """
    sorteios = _sorteios_com_data(loteria)
    contagem: dict[int, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    totais: dict[int, int] = defaultdict(int)

    for s in sorteios:
        dia = s["data"].weekday()  # 0=segunda, 6=domingo
        totais[dia] += 1
        for n in s["dezenas"]:
            contagem[dia][n] += 1

    resultado = {}
    for dia in range(7):
        label = DIAS_SEMANA[dia]
        total = totais.get(dia, 0)
        if total == 0:
            continue
        resultado[label] = {
            num: round(count / total, 4)
            for num, count in contagem[dia].items()
        }
    return resultado


def sorteios_por_mes(loteria: str) -> dict[str, int]:
    """Quantidade de sorteios por mês (para mostrar volume)."""
    sorteios = _sorteios_com_data(loteria)
    totais: dict[int, int] = defaultdict(int)
    for s in sorteios:
        totais[s["data"].month] += 1
    return {MESES[m - 1]: totais[m] for m in range(1, 13)}


def sorteios_por_dia_semana(loteria: str) -> dict[str, int]:
    sorteios = _sorteios_com_data(loteria)
    totais: dict[int, int] = defaultdict(int)
    for s in sorteios:
        totais[s["data"].weekday()] += 1
    return {DIAS_SEMANA[d]: totais[d] for d in range(7) if totais[d] > 0}


def numeros_mais_sazonais(loteria: str, top_n: int = 10) -> list[dict]:
    """
    Identifica números com maior variação de frequência entre meses
    (desvio padrão das taxas mensais). Alta variação indica sazonalidade.
    """
    por_mes = frequencia_por_mes(loteria)
    todos_nums = sorted({n for d in por_mes.values() for n in d})

    resultado = []
    for num in todos_nums:
        taxas = [por_mes[m].get(num, 0) for m in por_mes if por_mes[m]]
        if not taxas:
            continue
        media = sum(taxas) / len(taxas)
        desvio = (sum((t - media) ** 2 for t in taxas) / len(taxas)) ** 0.5
        resultado.append({
            "numero": num,
            "desvio_sazonal": round(desvio, 5),
            "media_taxa": round(media, 4),
            "mes_pico": max(
                (m for m in por_mes if por_mes[m]),
                key=lambda m: por_mes[m].get(num, 0),
            ),
        })

    return sorted(resultado, key=lambda x: x["desvio_sazonal"], reverse=True)[:top_n]

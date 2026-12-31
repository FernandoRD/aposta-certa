import time
import httpx
from datetime import date
from typing import Optional
from .models import LOTERIAS, Sorteio, parse_sorteio

BASE_URL = "https://servicebus2.caixa.gov.br/portaldeloterias/api"

# Intervalo entre requisições para não sobrecarregar o servidor
REQUEST_DELAY = 0.3


def _validar_loteria(loteria: str) -> None:
    if not isinstance(loteria, str) or loteria not in LOTERIAS:
        raise ValueError(f"Loteria inválida: {loteria!r}")


def _get(client: httpx.Client, url: str, retries: int = 3) -> Optional[dict]:
    for attempt in range(retries):
        try:
            response = client.get(url, timeout=15)
            if response.status_code == 404:
                return None
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPStatusError, httpx.RequestError):
            if attempt == retries - 1:
                raise
            time.sleep(2 ** attempt)
    return None


def buscar_concurso(loteria: str, concurso: int, client: httpx.Client) -> Optional[Sorteio]:
    _validar_loteria(loteria)
    if isinstance(concurso, bool) or not isinstance(concurso, int) or concurso < 1:
        raise ValueError(f"Número de concurso inválido: {concurso!r} (deve ser >= 1)")
    url = f"{BASE_URL}/{loteria}/{concurso}"
    data = _get(client, url)
    if data is None:
        return None
    return parse_sorteio(loteria, data)


def buscar_ultimo_concurso(loteria: str, client: httpx.Client) -> Optional[Sorteio]:
    _validar_loteria(loteria)
    url = f"{BASE_URL}/{loteria}/"
    data = _get(client, url)
    if data is None:
        return None
    return parse_sorteio(loteria, data)


def buscar_todos_concursos(
    loteria: str,
    client: httpx.Client,
    inicio: int = 1,
    fim: Optional[int] = None,
    callback=None,
) -> list[Sorteio]:
    ultimo = buscar_ultimo_concurso(loteria, client)
    if ultimo is None:
        return []

    fim = fim or ultimo.concurso
    sorteios = []

    for numero in range(inicio, fim + 1):
        time.sleep(REQUEST_DELAY)
        sorteio = buscar_concurso(loteria, numero, client)
        if sorteio:
            sorteios.append(sorteio)
        if callback:
            callback(numero, fim, sorteio)

    return sorteios


def make_client() -> httpx.Client:
    return httpx.Client(
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
            "Accept": "application/json, text/plain, */*",
            "Origin": "https://loterias.caixa.gov.br",
            "Referer": "https://loterias.caixa.gov.br/",
        }
    )


def info_proximo_concurso(
    loteria: str, client: Optional[httpx.Client] = None, timeout: float = 6.0
) -> Optional[dict]:
    """Número, data e prêmio estimado do próximo concurso, lidos do último publicado.

    São dados voltados para o futuro: mudam a cada sorteio e não ficam no banco,
    por isso vêm da API no momento de exibir. Devolve `None` se a API não responder.

    Ao contrário de `_get`, faz **uma única tentativa** com timeout curto — é chamada
    durante a renderização do dashboard, e o retry exponencial de `_get` poderia
    travar a página por dezenas de segundos se a Caixa estivesse lenta.
    """
    _validar_loteria(loteria)
    proprio = client is None
    c = client or make_client()
    try:
        resp = c.get(f"{BASE_URL}/{loteria}/", timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return None
    finally:
        if proprio:
            c.close()

    if not data:
        return None

    try:
        dia, mes, ano = (data.get("dataProximoConcurso") or "").split("/")
        data_proximo = date(int(ano), int(mes), int(dia))
    except ValueError:
        data_proximo = None

    return {
        "concurso": int(data.get("numeroConcursoProximo") or 0) or None,
        "data": data_proximo,
        "valor_estimado": float(data.get("valorEstimadoProximoConcurso") or 0) or None,
        "valor_acumulado": float(data.get("valorAcumuladoProximoConcurso") or 0) or None,
    }

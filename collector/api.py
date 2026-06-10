import time
import httpx
from typing import Optional
from .models import Sorteio, parse_sorteio

BASE_URL = "https://servicebus2.caixa.gov.br/portaldeloterias/api"

# Intervalo entre requisições para não sobrecarregar o servidor
REQUEST_DELAY = 0.3


def _get(client: httpx.Client, url: str, retries: int = 3) -> Optional[dict]:
    for attempt in range(retries):
        try:
            response = client.get(url, timeout=15)
            if response.status_code == 404:
                return None
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            if attempt == retries - 1:
                raise
            time.sleep(2 ** attempt)
        except (httpx.RequestError, Exception) as e:
            if attempt == retries - 1:
                raise
            time.sleep(2 ** attempt)
    return None


def buscar_concurso(loteria: str, concurso: int, client: httpx.Client) -> Optional[Sorteio]:
    url = f"{BASE_URL}/{loteria}/{concurso}"
    data = _get(client, url)
    if data is None:
        return None
    return parse_sorteio(loteria, data)


def buscar_ultimo_concurso(loteria: str, client: httpx.Client) -> Optional[Sorteio]:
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

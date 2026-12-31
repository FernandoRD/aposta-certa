from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional


LOTERIAS = {
    "megasena": "Mega-Sena",
    "lotofacil": "Lotofácil",
    "quina": "Quina",
    "lotomania": "Lotomania",
    "duplasena": "Dupla Sena",
    "timemania": "Timemania",
    "diadesorte": "Dia de Sorte",
    "supersete": "Super Sete",
}

# Limites oficiais de dezenas por aposta (min, max) conforme regras da Caixa
LOTERIAS_LIMITES: dict[str, tuple[int, int]] = {
    "megasena":   (6,  20),
    "lotofacil":  (15, 20),
    "quina":      (5,  15),
    "lotomania":  (50, 50),
    "duplasena":  (6,  15),
    "timemania":  (10, 10),
    "diadesorte": (7,  15),
    "supersete":  (7,   7),
}

# Faixa válida dos números sorteados (min_num, max_num) por loteria
LOTERIAS_FAIXA_NUMEROS: dict[str, tuple[int, int]] = {
    "megasena":   (1, 60),
    "lotofacil":  (1, 25),
    "quina":      (1, 80),
    "lotomania":  (0, 100),
    "duplasena":  (1, 50),
    "timemania":  (1, 80),
    "diadesorte": (1, 31),
    "supersete":  (0, 9),
}


@dataclass
class Sorteio:
    loteria: str
    concurso: int
    data: date
    dezenas: list[str]
    acumulado: bool
    valor_acumulado: float
    valor_premio_principal: float
    ganhadores_principal: int
    local: Optional[str] = None
    cidade_uf: Optional[str] = None
    dezenas_ordem_sorteio: list[str] = field(default_factory=list)

    @property
    def dezenas_int(self) -> list[int]:
        return [int(d) for d in self.dezenas]


def _safe_float(value, default: float = 0.0) -> float:
    if value is None or isinstance(value, bool):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value, default: int = 0) -> int:
    if value is None or isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def parse_sorteio(loteria: str, data: dict) -> Sorteio:
    if not isinstance(data, dict):
        raise ValueError(f"Payload inválido para {loteria}: esperado dict, recebido {type(data).__name__}")

    raw_numero = data.get("numero")
    if isinstance(raw_numero, bool) or not isinstance(raw_numero, (int, str)):
        raise ValueError(f"Número de concurso inválido para {loteria}: {raw_numero!r}")
    try:
        concurso = int(raw_numero)
    except ValueError as exc:
        raise ValueError(f"Número de concurso inválido para {loteria}: {raw_numero!r}") from exc
    if concurso <= 0:
        raise ValueError(f"Número de concurso deve ser > 0 para {loteria}: {concurso!r}")

    raw_data = data.get("dataApuracao")
    if not isinstance(raw_data, str) or not raw_data.strip():
        raise ValueError(f"dataApuracao ausente ou inválida no concurso {concurso} ({loteria})")
    try:
        data_sorteio = datetime.strptime(raw_data.strip(), "%d/%m/%Y").date()
    except ValueError as exc:
        raise ValueError(
            f"dataApuracao malformada no concurso {concurso} ({loteria}): {raw_data!r}"
        ) from exc

    raw_dezenas = data.get("listaDezenas")
    if not isinstance(raw_dezenas, list) or len(raw_dezenas) == 0:
        raise ValueError(f"listaDezenas ausente ou vazia no concurso {concurso} ({loteria})")

    min_num, max_num = LOTERIAS_FAIXA_NUMEROS.get(loteria, (0, 100))
    dezenas: list[str] = []
    for item in raw_dezenas:
        if isinstance(item, bool) or not isinstance(item, (str, int)):
            raise ValueError(
                f"Dezena inválida no concurso {concurso} ({loteria}): {item!r}"
            )
        item_str = str(item).strip()
        try:
            val = int(item_str)
        except ValueError as exc:
            raise ValueError(
                f"Dezena não numérica no concurso {concurso} ({loteria}): {item!r}"
            ) from exc
        if not (min_num <= val <= max_num):
            raise ValueError(
                f"Dezena fora da faixa [{min_num}, {max_num}] no concurso {concurso} ({loteria}): {val}"
            )
        dezenas.append(item_str)

    raw_ordem = data.get("dezenasSorteadasOrdemSorteio")
    if (
        isinstance(raw_ordem, list)
        and len(raw_ordem) > 0
        and all(not isinstance(d, bool) and isinstance(d, (str, int)) for d in raw_ordem)
    ):
        dezenas_ordem = [str(d).strip() for d in raw_ordem]
    else:
        dezenas_ordem = list(dezenas)

    premios = data.get("listaRateioPremio")
    valor_principal = 0.0
    ganhadores_principal = 0
    if isinstance(premios, list) and premios and isinstance(premios[0], dict):
        primeiro = premios[0]
        valor_principal = _safe_float(primeiro.get("valorPremio"), 0.0)
        ganhadores_principal = _safe_int(primeiro.get("numeroDeGanhadores"), 0)

    local = data.get("localSorteio")
    cidade_uf = data.get("nomeMunicipioUFSorteio")

    return Sorteio(
        loteria=loteria,
        concurso=concurso,
        data=data_sorteio,
        dezenas=dezenas,
        dezenas_ordem_sorteio=dezenas_ordem,
        acumulado=bool(data.get("acumulado", False)),
        valor_acumulado=_safe_float(data.get("valorAcumuladoProximoConcurso"), 0.0),
        valor_premio_principal=valor_principal,
        ganhadores_principal=ganhadores_principal,
        local=local if isinstance(local, str) else None,
        cidade_uf=cidade_uf if isinstance(cidade_uf, str) else None,
    )

from dataclasses import dataclass, field
from datetime import date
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


def parse_sorteio(loteria: str, data: dict) -> Sorteio:
    raw_data = data.get("dataApuracao", "")
    if raw_data:
        dia, mes, ano = raw_data.split("/")
        data_sorteio = date(int(ano), int(mes), int(dia))
    else:
        data_sorteio = date.today()

    dezenas = data.get("listaDezenas") or data.get("dezenasSorteadasOrdemSorteio") or []
    dezenas_ordem = data.get("dezenasSorteadasOrdemSorteio") or dezenas

    premios = data.get("listaRateioPremio") or []
    valor_principal = 0.0
    ganhadores_principal = 0
    if premios:
        primeiro = premios[0]
        valor_principal = float(primeiro.get("valorPremio", 0) or 0)
        ganhadores_principal = int(primeiro.get("numeroDeGanhadores", 0) or 0)

    return Sorteio(
        loteria=loteria,
        concurso=int(data.get("numero", 0)),
        data=data_sorteio,
        dezenas=dezenas,
        dezenas_ordem_sorteio=dezenas_ordem,
        acumulado=bool(data.get("acumulado", False)),
        valor_acumulado=float(data.get("valorAcumuladoProximoConcurso", 0) or 0),
        valor_premio_principal=valor_principal,
        ganhadores_principal=ganhadores_principal,
        local=data.get("localSorteio"),
        cidade_uf=data.get("nomeMunicipioUFSorteio"),
    )

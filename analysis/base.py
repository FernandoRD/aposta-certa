from contextlib import closing
import sqlite3
from pathlib import Path
from datetime import date
from functools import lru_cache

DB_PATH = Path(__file__).parent.parent / "data" / "loterias.db"


@lru_cache(maxsize=16)
def _carregar_sorteios_cached(loteria: str, db_path: str) -> tuple[dict, ...]:
    with closing(sqlite3.connect(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM sorteios WHERE loteria = ? ORDER BY concurso",
            (loteria,),
        ).fetchall()
    sorteios = []
    for row in rows:
        dezenas = [int(d) for d in row["dezenas"].split(",")]
        sorteios.append({
            "concurso": row["concurso"],
            "data": date.fromisoformat(row["data"]),
            "dezenas": dezenas,
            "acumulado": bool(row["acumulado"]),
            "valor_acumulado": row["valor_acumulado"],
            "valor_premio_principal": row["valor_premio_principal"],
            "ganhadores_principal": row["ganhadores_principal"],
        })
    return tuple(sorteios)


def carregar_sorteios(loteria: str, db_path: Path = DB_PATH) -> list[dict]:
    """Retorna todos os sorteios de uma loteria ordenados por concurso."""
    return list(_carregar_sorteios_cached(loteria, str(db_path)))


def todos_numeros(sorteios: list[dict]) -> list[int]:
    """Retorna lista plana de todos os números sorteados."""
    return [n for s in sorteios for n in s["dezenas"]]

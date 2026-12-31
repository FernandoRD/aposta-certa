from contextlib import contextmanager
import logging
import sqlite3
from pathlib import Path
from typing import Iterator, Optional
from .models import Sorteio

logger = logging.getLogger(__name__)
DB_PATH = Path(__file__).parent.parent / "data" / "loterias.db"


@contextmanager
def _connect(db_path: Path = DB_PATH) -> Iterator[sqlite3.Connection]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=30000;")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path = DB_PATH) -> None:
    with _connect(db_path) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sorteios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                loteria TEXT NOT NULL,
                concurso INTEGER NOT NULL,
                data TEXT NOT NULL,
                dezenas TEXT NOT NULL,
                dezenas_ordem_sorteio TEXT NOT NULL,
                acumulado INTEGER NOT NULL DEFAULT 0,
                valor_acumulado REAL NOT NULL DEFAULT 0,
                valor_premio_principal REAL NOT NULL DEFAULT 0,
                ganhadores_principal INTEGER NOT NULL DEFAULT 0,
                local TEXT,
                cidade_uf TEXT,
                UNIQUE(loteria, concurso)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_loteria_concurso ON sorteios(loteria, concurso)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_loteria_data ON sorteios(loteria, data)")


def salvar_sorteio(sorteio: Sorteio, db_path: Path = DB_PATH) -> None:
    with _connect(db_path) as conn:
        conn.execute("""
            INSERT OR REPLACE INTO sorteios
                (loteria, concurso, data, dezenas, dezenas_ordem_sorteio,
                 acumulado, valor_acumulado, valor_premio_principal,
                 ganhadores_principal, local, cidade_uf)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            sorteio.loteria,
            sorteio.concurso,
            sorteio.data.isoformat(),
            ",".join(sorteio.dezenas),
            ",".join(sorteio.dezenas_ordem_sorteio),
            int(sorteio.acumulado),
            sorteio.valor_acumulado,
            sorteio.valor_premio_principal,
            sorteio.ganhadores_principal,
            sorteio.local,
            sorteio.cidade_uf,
        ))


def salvar_sorteios(sorteios: list[Sorteio], db_path: Path = DB_PATH) -> int:
    saved = 0
    with _connect(db_path) as conn:
        for sorteio in sorteios:
            try:
                conn.execute("""
                    INSERT OR REPLACE INTO sorteios
                        (loteria, concurso, data, dezenas, dezenas_ordem_sorteio,
                         acumulado, valor_acumulado, valor_premio_principal,
                         ganhadores_principal, local, cidade_uf)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    sorteio.loteria,
                    sorteio.concurso,
                    sorteio.data.isoformat(),
                    ",".join(sorteio.dezenas),
                    ",".join(sorteio.dezenas_ordem_sorteio),
                    int(sorteio.acumulado),
                    sorteio.valor_acumulado,
                    sorteio.valor_premio_principal,
                    sorteio.ganhadores_principal,
                    sorteio.local,
                    sorteio.cidade_uf,
                ))
                saved += 1
            except sqlite3.Error:
                logger.exception(
                    "Erro ao salvar sorteio %s #%s", sorteio.loteria, sorteio.concurso
                )
                raise
    return saved


def ultimo_concurso_salvo(loteria: str, db_path: Path = DB_PATH) -> int:
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT MAX(concurso) FROM sorteios WHERE loteria = ?", (loteria,)
        ).fetchone()
        return row[0] or 0


def contar_concursos(loteria: str, db_path: Path = DB_PATH) -> int:
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM sorteios WHERE loteria = ?", (loteria,)
        ).fetchone()
        return row[0] or 0


def limpar_loteria(loteria: str, db_path: Path = DB_PATH) -> int:
    """Remove todos os sorteios de uma loteria. Retorna o número de linhas apagadas."""
    with _connect(db_path) as conn:
        cur = conn.execute("DELETE FROM sorteios WHERE loteria = ?", (loteria,))
        return cur.rowcount

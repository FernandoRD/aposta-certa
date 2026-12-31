#!/usr/bin/env python3
import argparse
from contextlib import contextmanager
import fcntl
from pathlib import Path
import sys
import time
from tqdm import tqdm

from collector.api import buscar_ultimo_concurso, buscar_concurso, make_client
from collector.models import LOTERIAS
from collector.storage import (
    DB_PATH as DEFAULT_DB,
    init_db,
    salvar_sorteio,
    ultimo_concurso_salvo,
    contar_concursos,
    limpar_loteria,
)

LOCK_PATH = Path(DEFAULT_DB).parent / ".collector.lock"


@contextmanager
def _collector_lock(lock_path: Path = LOCK_PATH):
    """Adquire lock exclusivo não-bloqueante para evitar coletas concorrentes."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_fd = open(lock_path, "a+")
    try:
        fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock_fd.close()
        raise
    try:
        yield lock_fd
    finally:
        try:
            fcntl.flock(lock_fd.fileno(), fcntl.LOCK_UN)
        finally:
            lock_fd.close()


def cmd_coletar(args):
    loteria = args.loteria.lower()
    if loteria not in LOTERIAS:
        print(f"Loteria inválida. Opções: {', '.join(LOTERIAS.keys())}")
        sys.exit(1)

    if args.inicio is not None and args.inicio < 1:
        print(f"Valor inválido para --inicio: {args.inicio} (deve ser >= 1).", file=sys.stderr)
        sys.exit(1)

    if args.fim is not None and args.fim < 1:
        print(f"Valor inválido para --fim: {args.fim} (deve ser >= 1).", file=sys.stderr)
        sys.exit(1)

    inicio_solicitado = args.inicio if args.inicio is not None else 1
    if args.fim is not None and args.fim < inicio_solicitado:
        print(
            f"Intervalo inválido: --fim ({args.fim}) deve ser >= --inicio ({inicio_solicitado}).",
            file=sys.stderr,
        )
        sys.exit(1)

    try:
        with _collector_lock():
            init_db()

            with make_client() as client:
                print(f"Buscando último concurso de {LOTERIAS[loteria]}...")
                try:
                    ultimo = buscar_ultimo_concurso(loteria, client)
                except ValueError as e:
                    print(f"Payload inválido da API da Caixa para {loteria}: {e}", file=sys.stderr)
                    sys.exit(1)
                if ultimo is None:
                    print("Não foi possível acessar a API da Caixa.")
                    sys.exit(1)

                print(f"Último concurso disponível: {ultimo.concurso} ({ultimo.data})")

                inicio = inicio_solicitado
                if args.incremental:
                    salvo = ultimo_concurso_salvo(loteria)
                    inicio = salvo + 1
                    if inicio > ultimo.concurso:
                        print(f"Base já atualizada. {contar_concursos(loteria)} concursos salvos.")
                        return

                fim = args.fim if args.fim is not None else ultimo.concurso
                if args.fim is not None and fim < inicio:
                    print(
                        f"Intervalo inválido: --fim ({fim}) deve ser >= início ({inicio}).",
                        file=sys.stderr,
                    )
                    sys.exit(1)

                total = fim - inicio + 1

                if total <= 0:
                    print("Nada a coletar.")
                    return

                print(f"Coletando concursos {inicio} a {fim} ({total} sorteios)...")
                salvos = 0
                erros = 0

                with tqdm(total=total, unit="concurso") as pbar:
                    for numero in range(inicio, fim + 1):
                        time.sleep(0.3)
                        try:
                            sorteio = buscar_concurso(loteria, numero, client)
                            if sorteio:
                                salvar_sorteio(sorteio)
                                salvos += 1
                            else:
                                erros += 1
                        except ValueError as e:
                            erros += 1
                            tqdm.write(f"Payload inválido no concurso {numero}: {e}")
                        except Exception as e:
                            erros += 1
                            tqdm.write(f"Erro no concurso {numero}: {e}")
                        finally:
                            pbar.update(1)

            print(f"\nConcluído: {salvos} salvos, {erros} erros.")
            print(f"Total na base: {contar_concursos(loteria)} concursos de {LOTERIAS[loteria]}.")
    except BlockingIOError:
        print("Outra coleta já está em execução; pulando execução concorrente.", file=sys.stderr)
        sys.exit(0)


def _coletar_loteria(loteria: str, client, completo: bool = False) -> bool:
    """Coleta uma loteria. Se completo=True, parte do concurso 1 (ignora incremental).

    Retorna True em caso de sucesso (incluindo base já atualizada) e False em falha.
    """
    print(f"\n{'='*55}")
    print(f"  {LOTERIAS[loteria]}")
    print(f"{'='*55}")
    sys.stdout.flush()

    try:
        ultimo = buscar_ultimo_concurso(loteria, client)
        if ultimo is None:
            print(f"  Erro: não foi possível acessar a API para {loteria}.")
            return False

        if completo:
            inicio = 1
        else:
            salvo = ultimo_concurso_salvo(loteria)
            inicio = salvo + 1

        if inicio > ultimo.concurso:
            print(f"  Já atualizada — {contar_concursos(loteria)} concursos.")
            return True

        total = ultimo.concurso - inicio + 1
        print(f"  Coletando concursos {inicio} a {ultimo.concurso} ({total} sorteios)...")
        sys.stdout.flush()

        salvos = 0
        erros = 0
        with tqdm(total=total, unit="concurso", desc=f"  {LOTERIAS[loteria]}") as pbar:
            for numero in range(inicio, ultimo.concurso + 1):
                time.sleep(0.3)
                try:
                    sorteio = buscar_concurso(loteria, numero, client)
                    if sorteio:
                        salvar_sorteio(sorteio)
                        salvos += 1
                    else:
                        erros += 1
                except ValueError as e:
                    erros += 1
                    tqdm.write(f"  Payload inválido no concurso {numero}: {e}")
                except Exception as e:
                    erros += 1
                    tqdm.write(f"  Erro no concurso {numero}: {e}")
                finally:
                    pbar.update(1)

        print(f"  {salvos} salvos, {erros} erros. Total: {contar_concursos(loteria)} concursos.")
        sys.stdout.flush()
        return salvos > 0 or erros == 0

    except Exception as e:
        print(f"  Erro ao processar {loteria}: {e}")
        sys.stdout.flush()
        return False


def cmd_coletar_todas(args):
    try:
        with _collector_lock():
            init_db()

            filtro = set(args.loterias) if getattr(args, "loterias", None) else None
            apenas_existentes = getattr(args, "apenas_existentes", False)

            loterias = [
                k for k in LOTERIAS
                if (filtro is None or k in filtro)
                and (not apenas_existentes or contar_concursos(k) > 0)
            ]

            if not loterias:
                print("Nenhuma loteria selecionada (sem dados na base e --apenas-existentes ativo).")
                return

            completo = getattr(args, "completo", False)

            if completo and loterias:
                print("Limpando dados antes do download completo...")
                for loteria in loterias:
                    removidos = limpar_loteria(loteria)
                    print(f"  {LOTERIAS[loteria]}: {removidos} concursos removidos.")
                sys.stdout.flush()

            sucessos = 0
            with make_client() as client:
                for loteria in loterias:
                    if _coletar_loteria(loteria, client, completo=completo):
                        sucessos += 1

            print(f"\n{'='*55}")
            print("  Coleta finalizada.")
            print(f"{'='*55}")
            sys.stdout.flush()

            if sucessos == 0:
                sys.exit(1)
    except BlockingIOError:
        print("Outra coleta já está em execução; pulando execução concorrente.", file=sys.stderr)
        sys.exit(0)


def cmd_status(args):
    init_db()
    loterias = [args.loteria.lower()] if args.loteria else list(LOTERIAS.keys())

    with make_client() as client:
        print(f"{'Loteria':<15} {'Na base':>10} {'Último salvo':>14} {'Disponível':>12}")
        print("-" * 55)
        for loteria in loterias:
            if loteria not in LOTERIAS:
                continue
            salvo = ultimo_concurso_salvo(loteria)
            total = contar_concursos(loteria)
            try:
                ultimo = buscar_ultimo_concurso(loteria, client)
                disponivel = str(ultimo.concurso) if ultimo else "?"
            except Exception:
                disponivel = "?"
            print(f"{LOTERIAS[loteria]:<15} {total:>10} {salvo:>14} {disponivel:>12}")


def main():
    parser = argparse.ArgumentParser(
        prog="aposta_certa",
        description="Coletor histórico de loterias da Caixa Econômica Federal",
    )
    subparsers = parser.add_subparsers(dest="comando", required=True)

    # Subcomando: coletar
    p_coletar = subparsers.add_parser("coletar", help="Coleta sorteios de uma loteria")
    p_coletar.add_argument("loteria", help=f"Nome da loteria: {', '.join(LOTERIAS.keys())}")
    p_coletar.add_argument("--inicio", type=int, help="Número do primeiro concurso (padrão: 1)")
    p_coletar.add_argument("--fim", type=int, help="Número do último concurso (padrão: último disponível)")
    p_coletar.add_argument(
        "--incremental", action="store_true",
        help="Coleta apenas concursos novos (a partir do último salvo)"
    )
    p_coletar.set_defaults(func=cmd_coletar)

    # Subcomando: coletar-todas
    p_todas = subparsers.add_parser(
        "coletar-todas",
        help="Coleta/atualiza incrementalmente todas as loterias",
    )
    p_todas.add_argument(
        "--loterias", nargs="+", metavar="LOTERIA",
        help=f"Subset a coletar (padrão: todas). Opções: {', '.join(LOTERIAS.keys())}",
    )
    p_todas.add_argument(
        "--completo", action="store_true",
        help="Apaga os dados existentes e refaz o download completo",
    )
    p_todas.add_argument(
        "--apenas-existentes", action="store_true", dest="apenas_existentes",
        help="Pula loterias sem dados na base (seguro para cron)",
    )
    p_todas.set_defaults(func=cmd_coletar_todas)

    # Subcomando: status
    p_status = subparsers.add_parser("status", help="Mostra status da base de dados")
    p_status.add_argument("loteria", nargs="?", help="Filtrar por loteria específica")
    p_status.set_defaults(func=cmd_status)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()

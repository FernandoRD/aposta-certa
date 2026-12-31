import argparse
import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import main
from collector import api, storage
from collector.models import Sorteio, parse_sorteio


def _payload_megasena(**overrides) -> dict:
    base = {
        "numero": 2700,
        "dataApuracao": "15/03/2024",
        "listaDezenas": ["01", "10", "20", "30", "40", "60"],
        "dezenasSorteadasOrdemSorteio": ["60", "01", "30", "10", "40", "20"],
        "acumulado": False,
        "valorAcumuladoProximoConcurso": 0.0,
        "listaRateioPremio": [
            {"valorPremio": 50000000.5, "numeroDeGanhadores": 2},
        ],
        "localSorteio": "Espaço da Sorte",
        "nomeMunicipioUFSorteio": "SÃO PAULO, SP",
    }
    base.update(overrides)
    return base


class TestParseSorteio(unittest.TestCase):
    def test_valid_megasena(self):
        sorteio = parse_sorteio("megasena", _payload_megasena())
        self.assertEqual(sorteio.loteria, "megasena")
        self.assertEqual(sorteio.concurso, 2700)
        self.assertEqual(sorteio.data, date(2024, 3, 15))
        self.assertEqual(sorteio.dezenas, ["01", "10", "20", "30", "40", "60"])
        self.assertEqual(sorteio.dezenas_int, [1, 10, 20, 30, 40, 60])
        self.assertEqual(sorteio.valor_premio_principal, 50000000.5)
        self.assertEqual(sorteio.ganhadores_principal, 2)
        self.assertEqual(sorteio.local, "Espaço da Sorte")
        self.assertEqual(sorteio.cidade_uf, "SÃO PAULO, SP")

    def test_valid_lotomania_with_00(self):
        dezenas = [f"{i:02d}" for i in range(0, 20)]
        payload = _payload_megasena(
            numero=2600,
            listaDezenas=dezenas,
            dezenasSorteadasOrdemSorteio=dezenas,
        )
        sorteio = parse_sorteio("lotomania", payload)
        self.assertEqual(sorteio.loteria, "lotomania")
        self.assertEqual(sorteio.dezenas[0], "00")
        self.assertEqual(sorteio.dezenas_int[0], 0)

    def test_malformed_lista_rateio_premio_defaults_safely(self):
        casos = [
            None,
            [],
            "invalido",
            ["nao_e_dict"],
            [{"valorPremio": "nao_num", "numeroDeGanhadores": True}],
            [{"valorPremio": False, "numeroDeGanhadores": "abc"}],
        ]
        for rateio in casos:
            with self.subTest(rateio=rateio):
                sorteio = parse_sorteio("megasena", _payload_megasena(listaRateioPremio=rateio))
                self.assertEqual(sorteio.valor_premio_principal, 0.0)
                self.assertEqual(sorteio.ganhadores_principal, 0)

    def test_rejects_non_dict(self):
        for payload in (None, [], "abc", 123):
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    parse_sorteio("megasena", payload)

    def test_rejects_invalid_numero(self):
        for numero in (0, -1, "0", "-5", True, False, None, "abc", 1.5):
            with self.subTest(numero=numero):
                with self.assertRaises(ValueError):
                    parse_sorteio("megasena", _payload_megasena(numero=numero))

    def test_rejects_missing_or_invalid_data_apuracao(self):
        for data_val in (None, "", "   ", "2024-03-15", "99/99/2024", 20240315):
            with self.subTest(dataApuracao=data_val):
                with self.assertRaises(ValueError):
                    parse_sorteio("megasena", _payload_megasena(dataApuracao=data_val))

        payload = _payload_megasena()
        del payload["dataApuracao"]
        with self.assertRaises(ValueError):
            parse_sorteio("megasena", payload)

    def test_rejects_invalid_lista_dezenas(self):
        casos = [
            None,
            [],
            "01,02,03",
            ["01", "xx", "03", "04", "05", "06"],
            [True, "02", "03", "04", "05", "06"],
            ["00", "02", "03", "04", "05", "06"],  # fora da faixa [1, 60] na Mega-Sena
            ["01", "02", "03", "04", "05", "61"],  # fora da faixa [1, 60] na Mega-Sena
        ]
        for dezenas in casos:
            with self.subTest(listaDezenas=dezenas):
                with self.assertRaises(ValueError):
                    parse_sorteio("megasena", _payload_megasena(listaDezenas=dezenas))

        with self.assertRaises(ValueError):
            parse_sorteio("lotomania", _payload_megasena(listaDezenas=["-1", "00"]))
        with self.assertRaises(ValueError):
            parse_sorteio("lotomania", _payload_megasena(listaDezenas=["00", "101"]))


class TestCollectorApi(unittest.TestCase):
    def test_rejects_unknown_and_traversal_lotteries(self):
        client = mock.MagicMock()
        for bad_loteria in ("../etc", "megasena/../quina", "inexistente", "", None):
            with self.subTest(loteria=bad_loteria):
                with self.assertRaises(ValueError):
                    api.buscar_concurso(bad_loteria, 1, client)
                with self.assertRaises(ValueError):
                    api.buscar_ultimo_concurso(bad_loteria, client)
                with self.assertRaises(ValueError):
                    api.info_proximo_concurso(bad_loteria, client=client)
        client.get.assert_not_called()

    def test_buscar_concurso_rejects_invalid_concurso(self):
        client = mock.MagicMock()
        for bad_concurso in (0, -1, -100, True, False, "1", 1.5):
            with self.subTest(concurso=bad_concurso):
                with self.assertRaises(ValueError):
                    api.buscar_concurso("megasena", bad_concurso, client)
        client.get.assert_not_called()

    def test_get_does_not_retry_json_decode_error(self):
        response = mock.MagicMock()
        response.status_code = 200
        response.raise_for_status.return_value = None
        response.json.side_effect = json.JSONDecodeError("Expecting value", "<html>", 0)

        client = mock.MagicMock()
        client.get.return_value = response

        with mock.patch("collector.api.time.sleep") as mock_sleep:
            with self.assertRaises(json.JSONDecodeError):
                api._get(client, "https://example.invalid/api/megasena/1", retries=3)

        self.assertEqual(client.get.call_count, 1)
        mock_sleep.assert_not_called()

    def test_info_proximo_concurso_returns_none_on_malformed_json(self):
        response = mock.MagicMock()
        response.raise_for_status.return_value = None
        response.json.side_effect = json.JSONDecodeError("Expecting value", "bad", 0)

        client = mock.MagicMock()
        client.get.return_value = response

        result = api.info_proximo_concurso("megasena", client=client)
        self.assertIsNone(result)
        self.assertEqual(client.get.call_count, 1)

    def test_info_proximo_concurso_parses_valid_payload(self):
        response = mock.MagicMock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "numeroConcursoProximo": 2701,
            "dataProximoConcurso": "18/03/2024",
            "valorEstimadoProximoConcurso": 12000000.0,
            "valorAcumuladoProximoConcurso": 5000000.0,
        }
        client = mock.MagicMock()
        client.get.return_value = response

        result = api.info_proximo_concurso("megasena", client=client)
        self.assertEqual(
            result,
            {
                "concurso": 2701,
                "data": date(2024, 3, 18),
                "valor_estimado": 12000000.0,
                "valor_acumulado": 5000000.0,
            },
        )


class TestCollectorStorage(unittest.TestCase):
    def _sample_sorteio(self, loteria: str = "megasena", concurso: int = 1) -> Sorteio:
        return Sorteio(
            loteria=loteria,
            concurso=concurso,
            data=date(2024, 1, concurso),
            dezenas=["01", "02", "03", "04", "05", "06"],
            dezenas_ordem_sorteio=["06", "05", "04", "03", "02", "01"],
            acumulado=False,
            valor_acumulado=0.0,
            valor_premio_principal=1000000.0,
            ganhadores_principal=1,
            local="Local",
            cidade_uf="SP",
        )

    def test_wal_mode_and_connection_closed_after_context(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            with storage._connect(db_path) as conn:
                mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
                self.assertEqual(mode.lower(), "wal")

            with self.assertRaises(sqlite3.ProgrammingError):
                conn.execute("SELECT 1")

    def test_salvar_contar_e_limpar_loteria(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            storage.init_db(db_path)

            storage.salvar_sorteio(self._sample_sorteio("megasena", 1), db_path)
            saved = storage.salvar_sorteios(
                [self._sample_sorteio("megasena", 2), self._sample_sorteio("quina", 10)],
                db_path,
            )
            self.assertEqual(saved, 2)
            self.assertEqual(storage.contar_concursos("megasena", db_path), 2)
            self.assertEqual(storage.ultimo_concurso_salvo("megasena", db_path), 2)
            self.assertEqual(storage.contar_concursos("quina", db_path), 1)

            removidos = storage.limpar_loteria("megasena", db_path)
            self.assertEqual(removidos, 2)
            self.assertEqual(storage.contar_concursos("megasena", db_path), 0)
            self.assertEqual(storage.contar_concursos("quina", db_path), 1)

    def test_salvar_sorteios_propagates_sqlite_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "uninitialized.db"
            with self.assertLogs(storage.logger, level="ERROR"):
                with self.assertRaises(sqlite3.Error):
                    storage.salvar_sorteios([self._sample_sorteio("megasena", 1)], db_path)


class TestMainCLI(unittest.TestCase):
    def test_collector_lock_blocks_concurrent_and_releases(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            lock_path = Path(tmpdir) / ".collector.lock"
            with main._collector_lock(lock_path):
                with self.assertRaises(BlockingIOError):
                    with main._collector_lock(lock_path):
                        pass

            # Após sair do contexto, o lock deve ser liberado e readquirível
            with main._collector_lock(lock_path):
                pass

    def test_cmd_coletar_rejects_invalid_bounds(self):
        casos = [
            argparse.Namespace(loteria="megasena", inicio=0, fim=None, incremental=False),
            argparse.Namespace(loteria="megasena", inicio=-5, fim=None, incremental=False),
            argparse.Namespace(loteria="megasena", inicio=1, fim=0, incremental=False),
            argparse.Namespace(loteria="megasena", inicio=10, fim=5, incremental=False),
        ]
        for args in casos:
            with self.subTest(inicio=args.inicio, fim=args.fim):
                stderr = io.StringIO()
                with mock.patch("main._collector_lock") as mock_lock:
                    with contextlib.redirect_stderr(stderr):
                        with self.assertRaises(SystemExit) as ctx:
                            main.cmd_coletar(args)
                self.assertEqual(ctx.exception.code, 1)
                mock_lock.assert_not_called()

    def test_cmd_coletar_todas_exits_nonzero_when_all_fail(self):
        args = argparse.Namespace(
            loterias=["megasena", "quina"],
            completo=False,
            apenas_existentes=False,
        )
        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = None

        stdout = io.StringIO()
        orig_lock = main._collector_lock
        with tempfile.TemporaryDirectory() as tmpdir:
            lock_path = Path(tmpdir) / ".collector.lock"
            with (
                mock.patch("main._collector_lock", side_effect=lambda: orig_lock(lock_path)),
                mock.patch("main.init_db"),
                mock.patch("main.make_client", return_value=fake_client),
                mock.patch("main._coletar_loteria", return_value=False) as mock_col,
                contextlib.redirect_stdout(stdout),
            ):
                with self.assertRaises(SystemExit) as ctx:
                    main.cmd_coletar_todas(args)

        self.assertEqual(ctx.exception.code, 1)
        self.assertEqual(mock_col.call_count, 2)


if __name__ == "__main__":
    unittest.main()

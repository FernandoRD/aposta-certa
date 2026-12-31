import ast
import contextlib
import os
import random
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

from analysis import base as analysis_base
from collector import storage
from collector.models import Sorteio

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DASHBOARD_PATH = PROJECT_ROOT / "dashboard.py"


def _load_admin_enabled_fn():
    """Carrega apenas `_admin_enabled` de dashboard.py sem executar o app inteiro."""
    source = DASHBOARD_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(DASHBOARD_PATH))
    func_node = next(
        (
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "_admin_enabled"
        ),
        None,
    )
    if func_node is None:
        raise AssertionError("_admin_enabled não encontrada em dashboard.py")

    mod = ast.Module(body=[func_node], type_ignores=[])
    ast.fix_missing_locations(mod)
    namespace = {"os": os}
    exec(compile(mod, str(DASHBOARD_PATH), "exec"), namespace)
    return namespace["_admin_enabled"]


def _seed_temp_db(db_path: Path, n_sorteios: int = 60) -> None:
    """Inicializa um banco SQLite temporário com sorteios sintéticos da Mega-Sena."""
    storage.init_db(db_path)
    rng = random.Random(42)
    universo = list(range(1, 61))
    base_date = date(2023, 1, 4)
    sorteios: list[Sorteio] = []

    idx = 0
    for concurso in range(1, n_sorteios + 1):
        if idx < len(universo):
            nums = sorted(universo[idx: idx + 6])
            idx += 6
        else:
            nums = sorted(rng.sample(universo, 6))
        dezenas = [f"{n:02d}" for n in nums]
        sorteios.append(
            Sorteio(
                loteria="megasena",
                concurso=concurso,
                data=base_date + timedelta(days=concurso * 3),
                dezenas=dezenas,
                dezenas_ordem_sorteio=list(reversed(dezenas)),
                acumulado=(concurso % 3 != 0),
                valor_acumulado=10_000_000.0 if concurso % 3 != 0 else 0.0,
                valor_premio_principal=0.0 if concurso % 3 != 0 else 25_000_000.0,
                ganhadores_principal=0 if concurso % 3 != 0 else 1,
                local="Espaço da Sorte",
                cidade_uf="SÃO PAULO, SP",
            )
        )
    storage.salvar_sorteios(sorteios, db_path=db_path)


class TestDashboardAdminGate(unittest.TestCase):
    def test_admin_enabled_edge_cases(self):
        admin_enabled = _load_admin_enabled_fn()

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("APOSTA_ENABLE_ADMIN", None)
            self.assertFalse(admin_enabled())

        for falsy_val in ("", "   ", "0", "false", "FALSE", "no", "off", "2"):
            with self.subTest(value=falsy_val):
                with mock.patch.dict(os.environ, {"APOSTA_ENABLE_ADMIN": falsy_val}, clear=False):
                    self.assertFalse(admin_enabled())

        for truthy_val in ("1", " 1 ", "true", "TRUE", " True ", "yes", "YES"):
            with self.subTest(value=truthy_val):
                with mock.patch.dict(os.environ, {"APOSTA_ENABLE_ADMIN": truthy_val}, clear=False):
                    self.assertTrue(admin_enabled())


class TestDashboardRuntime(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp_db = Path(self._tmpdir.name) / "loterias_test.db"
        _seed_temp_db(self.tmp_db, n_sorteios=60)

    def tearDown(self):
        analysis_base._carregar_sorteios_cached.cache_clear()
        self._tmpdir.cleanup()

    @contextlib.contextmanager
    def _isolated_dashboard(self, admin_env: str | None):
        orig_connect = storage._connect
        orig_cached = analysis_base._carregar_sorteios_cached
        orig_cached.cache_clear()

        def _cached_on_tmp(loteria: str, db_path: str = "") -> tuple[dict, ...]:
            return orig_cached(loteria, str(self.tmp_db))

        _cached_on_tmp.cache_clear = orig_cached.cache_clear

        env_patch = {} if admin_env is None else {"APOSTA_ENABLE_ADMIN": admin_env}
        with (
            mock.patch.dict(os.environ, env_patch, clear=False),
            mock.patch.object(storage, "DB_PATH", self.tmp_db),
            mock.patch.object(storage, "_connect", side_effect=lambda db_path=None: orig_connect(self.tmp_db)),
            mock.patch.object(analysis_base, "DB_PATH", self.tmp_db),
            mock.patch.object(analysis_base, "_carregar_sorteios_cached", _cached_on_tmp),
            mock.patch("collector.api.info_proximo_concurso", return_value=None),
        ):
            if admin_env is None:
                os.environ.pop("APOSTA_ENABLE_ADMIN", None)
            try:
                yield
            finally:
                orig_cached.cache_clear()

    def test_runtime_admin_disabled_hides_destructive_controls(self):
        with self._isolated_dashboard(admin_env=None):
            at = AppTest.from_file(str(DASHBOARD_PATH))
            at.run(timeout=30)

        self.assertFalse(at.exception, f"Exceções inesperadas no dashboard: {at.exception}")
        self.assertTrue(
            any("APOSTA_ENABLE_ADMIN=1" in info.value for info in at.info),
            "Aviso de ações administrativas desabilitadas não encontrado.",
        )

        button_keys = {b.key for b in at.button}
        for admin_key in ("ger_btn_todas", "ger_btn_sel", "ger_btn_refazer", "ger_btn_limpar"):
            self.assertNotIn(admin_key, button_keys)

        subheaders = [s.value for s in at.subheader]
        self.assertNotIn("Console de saída", subheaders)

    def test_runtime_admin_enabled_renders_controls_without_exposing_local_path(self):
        with self._isolated_dashboard(admin_env="1"):
            at = AppTest.from_file(str(DASHBOARD_PATH))
            at.run(timeout=30)

        self.assertFalse(at.exception, f"Exceções inesperadas no dashboard: {at.exception}")

        button_keys = {b.key for b in at.button}
        for admin_key in ("ger_btn_todas", "ger_btn_sel", "ger_btn_refazer", "ger_btn_limpar"):
            self.assertIn(admin_key, button_keys)

        subheaders = [s.value for s in at.subheader]
        self.assertIn("Console de saída", subheaders)

        code_blocks = [c.value for c in at.code]
        self.assertTrue(
            any("aposta-certa-update.timer" in block for block in code_blocks),
            "Snippet de systemd timer com 'aposta-certa-update.timer' não encontrado.",
        )
        self.assertTrue(
            any("aposta-certa-update.service" in block for block in code_blocks),
            "Snippet de systemd service com 'aposta-certa-update.service' não encontrado.",
        )
        local_root = str(PROJECT_ROOT)
        for block in code_blocks:
            self.assertNotIn(local_root, block)


if __name__ == "__main__":
    unittest.main()

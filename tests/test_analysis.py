import random
import time
import unittest
from datetime import date, timedelta
from unittest import mock

import numpy as np

from analysis import backtest as bt
from analysis import extrapolacao as ext
from analysis import generator as gen


def _make_sorteios(
    n_sorteios: int,
    tamanho: int,
    min_num: int,
    max_num: int,
    seed: int = 7,
) -> tuple[dict, ...]:
    """Gera sorteios sintéticos determinísticos cobrindo toda a faixa [min_num, max_num]."""
    rng = random.Random(seed)
    universo = list(range(min_num, max_num + 1))
    sorteios: list[dict] = []
    base_date = date(2020, 1, 1)

    # Primeiros sorteios garantem cobertura completa do universo
    idx = 0
    for concurso in range(1, n_sorteios + 1):
        if idx < len(universo):
            bloco = universo[idx: idx + tamanho]
            idx += tamanho
            if len(bloco) < tamanho:
                restantes = [n for n in universo if n not in bloco]
                bloco = sorted(bloco + rng.sample(restantes, tamanho - len(bloco)))
            dezenas = sorted(bloco)
        else:
            dezenas = sorted(rng.sample(universo, tamanho))

        sorteios.append({
            "concurso": concurso,
            "data": base_date + timedelta(days=concurso),
            "dezenas": dezenas,
            "acumulado": False,
            "valor_acumulado": 0.0,
            "valor_premio_principal": 1000000.0,
            "ganhadores_principal": 1,
        })
    return tuple(sorteios)


class TestGenerator(unittest.TestCase):
    def test_gerar_multiplos_jogos_quente_tamanho_20_caps_and_finishes_quickly(self):
        sorteios = _make_sorteios(n_sorteios=80, tamanho=6, min_num=1, max_num=60, seed=11)
        with mock.patch("analysis.base._carregar_sorteios_cached", return_value=sorteios):
            t0 = time.monotonic()
            jogos = gen.gerar_multiplos_jogos(
                "megasena", quantidade=20, tamanho=20, estrategia="quente"
            )
            elapsed = time.monotonic() - t0

        # Pool quente tem top_n=20 => comb(20, 20) == 1 combinação única possível
        self.assertEqual(len(jogos), 1)
        self.assertEqual(len(jogos[0]), 20)
        self.assertEqual(jogos[0], sorted(set(jogos[0])))
        self.assertLess(elapsed, 1.0)

    def test_lotomania_tamanho_50_runs_cleanly_without_spin(self):
        sorteios = _make_sorteios(n_sorteios=60, tamanho=20, min_num=0, max_num=99, seed=19)
        with mock.patch("analysis.base._carregar_sorteios_cached", return_value=sorteios):
            t0 = time.monotonic()
            jogo = gen.gerar_jogo("lotomania", tamanho=50, estrategia="balanceado", seed=42)
            jogos = gen.gerar_multiplos_jogos(
                "lotomania", quantidade=5, tamanho=50, estrategia="balanceado"
            )
            elapsed = time.monotonic() - t0

        self.assertEqual(len(jogo), 50)
        self.assertEqual(jogo, sorted(set(jogo)))
        self.assertTrue(all(0 <= n <= 99 for n in jogo))
        self.assertEqual(len(jogos), 5)
        self.assertEqual(len({tuple(j) for j in jogos}), 5)
        self.assertLess(elapsed, 1.0)


class TestBacktest(unittest.TestCase):
    def setUp(self):
        self.sorteios = _make_sorteios(n_sorteios=80, tamanho=6, min_num=1, max_num=60, seed=23)

    def test_does_not_mutate_global_random_state(self):
        random.seed(999)
        estado_antes = random.getstate()
        with mock.patch("analysis.base._carregar_sorteios_cached", return_value=self.sorteios):
            res = bt.backtest(
                "megasena",
                estrategia="balanceado",
                janela_historico=30,
                ultimos_n_concursos=15,
                seed=42,
            )
        self.assertEqual(random.getstate(), estado_antes)
        self.assertEqual(res["concursos_testados"], 15)

    def test_deterministic_for_fixed_seed_across_strategies(self):
        with mock.patch("analysis.base._carregar_sorteios_cached", return_value=self.sorteios):
            for estrategia in ("aleatorio", "quente", "frio", "atrasado", "balanceado"):
                with self.subTest(estrategia=estrategia):
                    r1 = bt.backtest(
                        "megasena",
                        estrategia=estrategia,
                        janela_historico=30,
                        ultimos_n_concursos=10,
                        seed=123,
                    )
                    r2 = bt.backtest(
                        "megasena",
                        estrategia=estrategia,
                        janela_historico=30,
                        ultimos_n_concursos=10,
                        seed=123,
                    )
                    self.assertEqual(r1, r2)
                    self.assertEqual(r1["concursos_testados"], 10)

    def test_rejects_invalid_bounds_and_strategy(self):
        for bad_val in (0, -1, True, False, "10"):
            with self.subTest(janela_historico=bad_val):
                with self.assertRaises(ValueError):
                    bt.backtest("megasena", janela_historico=bad_val, ultimos_n_concursos=10)
            with self.subTest(ultimos_n_concursos=bad_val):
                with self.assertRaises(ValueError):
                    bt.backtest("megasena", janela_historico=10, ultimos_n_concursos=bad_val)

        with self.assertRaises(ValueError):
            bt.backtest("megasena", estrategia="invalida", janela_historico=10, ultimos_n_concursos=10)


class TestExtrapolacao(unittest.TestCase):
    def test_rejects_invalid_parameters(self):
        for bad in (0, -3, True, False):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    ext.series_por_posicao("megasena", ultimos_n=bad)
                with self.assertRaises(ValueError):
                    ext.series_por_quantil("megasena", n_dezenas=bad)
                with self.assertRaises(ValueError):
                    ext.series_por_quantil("megasena", n_dezenas=6, ultimos_n=bad)
                with self.assertRaises(ValueError):
                    ext.extrapolar("megasena", n_dezenas=bad)
                with self.assertRaises(ValueError):
                    ext.extrapolar("megasena", n_dezenas=6, ultimos_n=bad)
                with self.assertRaises(ValueError):
                    ext.validar_extrapolacao("megasena", ultimos_n_treino=bad, ultimos_n_teste=5)
                with self.assertRaises(ValueError):
                    ext.validar_extrapolacao("megasena", ultimos_n_treino=10, ultimos_n_teste=bad)

        with self.assertRaises(ValueError):
            ext.extrapolar("megasena", n_dezenas=6, metodo="inexistente")

    def test_fit_lowess_caps_at_max_lowess_n(self):
        y = np.linspace(1.0, 60.0, 1250)
        proximo, ajuste, extras = ext._fit_lowess(y, frac=0.3)
        self.assertEqual(len(ajuste), ext.MAX_LOWESS_N)
        self.assertEqual(ext.MAX_LOWESS_N, 1000)
        self.assertIsInstance(proximo, float)
        self.assertEqual(extras, {})

        with self.assertRaises(ValueError):
            ext._fit_lowess(y, frac=0.0)
        with self.assertRaises(ValueError):
            ext._fit_lowess(y, frac=1.5)
        with self.assertRaises(ValueError):
            ext._fit_lowess(np.array([], dtype=float), frac=0.3)

    def test_extrapolar_lowess_keeps_serie_and_ajuste_aligned(self):
        sorteios = _make_sorteios(n_sorteios=1150, tamanho=6, min_num=1, max_num=60, seed=31)
        with mock.patch("analysis.base._carregar_sorteios_cached", return_value=sorteios):
            res = ext.extrapolar(
                "megasena",
                n_dezenas=3,
                metodo="lowess",
                ultimos_n=1150,
                frac=0.3,
            )

        self.assertEqual(res["n_treino"], ext.MAX_LOWESS_N)
        self.assertEqual(len(res["posicoes"]), 3)
        for pos in res["posicoes"]:
            self.assertEqual(len(pos["serie"]), ext.MAX_LOWESS_N)
            self.assertEqual(len(pos["ajuste"]), ext.MAX_LOWESS_N)
        self.assertEqual(len(res["jogo_sugerido"]), 3)
        self.assertEqual(res["jogo_sugerido"], sorted(set(res["jogo_sugerido"])))


if __name__ == "__main__":
    unittest.main()

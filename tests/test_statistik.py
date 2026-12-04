import itertools
import unittest

import numpy as np

from analitik_edukia import statistik as st


class StatistikTest(unittest.TestCase):
    def test_auc(self):
        self.assertEqual(st.auc([0, 0, 1, 1], [1, 2, 3, 4]), 1.0)
        self.assertEqual(st.auc([1, 1, 0, 0], [1, 2, 3, 4]), 0.0)
        self.assertEqual(st.auc([0, 1], [5, 5]), 0.5)
        self.assertTrue(np.isnan(st.auc([1, 1], [1, 2])))

    def test_poisson_binomial_sama_dengan_hitung_manual(self):
        p = [0.1, 0.5, 0.7, 0.3]
        for k in range(6):
            manual = sum(
                np.prod([pi if b else 1 - pi for pi, b in zip(p, bits)])
                for bits in itertools.product([0, 1], repeat=len(p)) if sum(bits) >= k
            )
            self.assertAlmostEqual(st.poisson_binomial_sf(p, k), manual, places=12)

    def test_logistik_memulihkan_koefisien(self):
        rng = np.random.default_rng(1)
        X = rng.normal(size=(4000, 2))
        y = (rng.random(4000) < st.sigmoid(-0.5 + 1.2 * X[:, 0] - 0.8 * X[:, 1])).astype(int)
        beta = st.logistik_ridge(X, y, lam=0.01)
        np.testing.assert_allclose(beta, [-0.5, 1.2, -0.8], atol=0.12)
        self.assertGreater(st.auc_validasi_silang(X, y), 0.75)

    def test_mantel_haenszel_mendeteksi_dif(self):
        rng = np.random.default_rng(2)
        n = 2000
        fokus = rng.random(n) < 0.5
        strata = rng.integers(0, 5, n)
        p_dasar = 0.3 + 0.1 * strata
        tanpa_dif = (rng.random(n) < p_dasar).astype(int)
        dengan_dif = (rng.random(n) < np.where(fokus, p_dasar - 0.25, p_dasar)).astype(int)
        netral = st.mantel_haenszel(tanpa_dif, fokus, strata)
        bias = st.mantel_haenszel(dengan_dif, fokus, strata)
        self.assertLess(abs(netral["delta"]), 0.6)
        self.assertLess(bias["delta"], -1.5)          # menguntungkan kelompok acuan
        self.assertLess(bias["p"], 0.001)

    def test_holt_mengikuti_tren_dan_tidak_negatif(self):
        ramal, galat = st.holt_teredam([10, 12, 14, 16, 18, 20, 22, 24], 3)
        self.assertGreater(ramal[0], 22)
        self.assertTrue(np.all(galat >= 0))
        ramal, _ = st.holt_teredam([30, 20, 10, 5, 2, 1, 0, 0], 6)
        self.assertTrue(np.all(ramal >= 0))


if __name__ == "__main__":
    unittest.main()

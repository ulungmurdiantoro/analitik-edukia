import unittest

import numpy as np
import pandas as pd

from analitik_edukia import integritas, psikometri
from analitik_edukia.statistik import korelasi, sigmoid


def simulasi_jawaban(n=300, k=25, opsi=4, benih=0, salin=None, ujian_id=1, sesi_id=1):
    """Jawaban PG sintetis dari model 2PL. salin=(penyalin, sumber, proporsi): penyalin meniru jawaban sumber."""
    rng = np.random.default_rng(benih)
    a = rng.uniform(0.6, 2.0, k)
    b = rng.normal(0, 1, k)
    theta = rng.normal(0, 1, n)
    benar = rng.random((n, k)) < sigmoid(a * (theta[:, None] - b))
    kunci = rng.integers(1, opsi + 1, k)
    # Pengecoh tidak seragam (seperti soal sungguhan): satu pengecoh lebih menarik.
    pilihan = np.where(benar, kunci, 0)
    for j in range(k):
        pengecoh = [o for o in range(1, opsi + 1) if o != kunci[j]]
        bobot = np.array([0.5] + [0.5 / (opsi - 2)] * (opsi - 2))
        salah = ~benar[:, j]
        pilihan[salah, j] = rng.choice(pengecoh, size=salah.sum(), p=bobot)
    if salin:
        penyalin, sumber, proporsi = salin
        tiru = rng.random(k) < proporsi
        pilihan[penyalin, tiru] = pilihan[sumber, tiru]
    baris = []
    for i in range(n):
        for j in range(k):
            baris.append({"sesi_id": sesi_id, "ujian_id": ujian_id, "soal_id": j + 1, "peserta_id": i + 1,
                          "pilihan": int(pilihan[i, j]), "benar": int(pilihan[i, j] == kunci[j]), "ragu": 0,
                          "nomor": j + 1, "kunci": int(kunci[j]), "jumlah_opsi": opsi, "cuplikan": f"Soal {j + 1}"})
    return pd.DataFrame(baris), a, b


class PsikometriTest(unittest.TestCase):
    def test_irt_2pl_memulihkan_parameter(self):
        df, a, b = simulasi_jawaban(n=1500, k=20, benih=3)
        X = df.pivot_table(index="peserta_id", columns="soal_id", values="benar").to_numpy()
        hasil = psikometri.irt_2pl(X)
        self.assertGreater(korelasi(hasil["b"], b), 0.95)
        self.assertGreater(korelasi(hasil["a"], a), 0.75)

    def test_kunci_salah_terdeteksi_dan_kr20_sesuai_rumus(self):
        df, _, _ = simulasi_jawaban(n=200, k=20, benih=4)
        # Soal 5: kunci di bank soal salah → yang "benar" justru peserta lemah.
        salah_kunci = df["soal_id"] == 5
        kunci_lain = (df.loc[salah_kunci, "kunci"] % 4) + 1
        df.loc[salah_kunci, "benar"] = (df.loc[salah_kunci, "pilihan"] == kunci_lain).astype(int)
        df.loc[salah_kunci, "kunci"] = kunci_lain
        ringkas, soal, pengecoh = psikometri.analisis_ujian(df)

        s5 = soal[soal["nomor"] == 5].iloc[0]
        self.assertEqual(s5["kategori"], "Revisi")
        self.assertIn("kunci", s5["catatan"])

        X = df.pivot_table(index="peserta_id", columns="soal_id", values="benar").to_numpy()
        p = X.mean(axis=0)
        kr20 = 20 / 19 * (1 - (p * (1 - p)).sum() / X.sum(axis=1).var())
        self.assertAlmostEqual(ringkas["kr20"], round(kr20, 4), places=4)
        self.assertEqual(ringkas["irt"], "2PL")
        self.assertEqual(set(pengecoh["opsi"]), {"Kosong", "A", "B", "C", "D"})

    def test_sampel_kecil_tidak_diberi_vonis_revisi(self):
        df, _, _ = simulasi_jawaban(n=8, k=10, benih=5)
        _, soal, _ = psikometri.analisis_ujian(df)
        self.assertEqual(set(soal["kategori"]), {"Sampel kecil"})


class IntegritasTest(unittest.TestCase):
    def test_pasangan_penyalin_terdeteksi(self):
        df, _, _ = simulasi_jawaban(n=30, k=60, benih=6, salin=(4, 11, 0.9))
        hasil = integritas.kemiripan_pg(df)
        pasangan = {(r.peserta_a, r.peserta_b): r.kategori for r in hasil.itertuples()}
        self.assertEqual(pasangan.get((5, 12)), "Sangat mencurigakan")
        lain = [k for p, k in pasangan.items() if p != (5, 12) and k == "Sangat mencurigakan"]
        self.assertEqual(lain, [])

    def test_tanpa_menyalin_tidak_ada_tanda_kuat(self):
        df, _, _ = simulasi_jawaban(n=40, k=60, benih=7)
        hasil = integritas.kemiripan_pg(df)
        self.assertFalse((hasil["kategori"] == "Sangat mencurigakan").any())


if __name__ == "__main__":
    unittest.main()

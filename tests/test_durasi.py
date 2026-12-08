"""Mart validasi durasi: status tiap percobaan, soal kosong, total efektif & keterangan per peserta."""

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from analitik_edukia import durasi
from analitik_edukia.muat import Ekspor
from tests.test_jalankan import tulis_ekspor


def data_durasi() -> dict[str, list[dict]]:
    mulai = pd.Timestamp("2026-10-05 09:00:00")

    def nilai(sesi, ujian, peserta, menit, geser=0):
        awal = mulai + pd.Timedelta(minutes=geser)
        return {"sesi_id": sesi, "ujian_id": ujian, "peserta_id": peserta, "mulai": awal,
                "selesai": awal + pd.Timedelta(minutes=menit), "nilai": 70, "jumlah_benar": 3}

    d = {
        "skema": [{"skema_id": 1, "kode": "HSE", "kode_skema": "001", "judul": "Skema HSE"}],
        "ujian": [
            {"ujian_id": 10, "kode": "exms-v2-hse-pg", "judul": "HSE PG V2", "tipe": "Pilihan Ganda", "skema_id": 1, "durasi_menit": 120, "versi_paket": "v2"},
            {"ujian_id": 11, "kode": "exms-v2-hse-esai", "judul": "HSE Esai V2", "tipe": "Essay", "skema_id": 1, "durasi_menit": 90, "versi_paket": "v2"},
        ],
        "soal_pg": [{"soal_id": 100 + j, "ujian_id": 10, "nomor": j + 1, "jumlah_opsi": 4, "kunci": 1} for j in range(4)],
        "soal_esai": [{"soal_id": 200 + j, "ujian_id": 11, "nomor": j + 1} for j in range(2)],
        "sesi": [{"sesi_id": 1, "judul": "HSE Oktober", "skema_id": 1, "mulai": "2026-10-05 08:00:00", "ujian_pg_id": 10, "ujian_esai_id": 11},
                 {"sesi_id": 2, "judul": "HSE impor", "skema_id": 1, "mulai": "2025-01-10 08:00:00", "ujian_pg_id": 10, "ujian_esai_id": 11}],
        "peserta": [{"peserta_id": p, "no_peserta": f"HSE.001.2026.{p:05d}", "skema_id": 1} for p in range(1, 8)],
        "nilai_ujian": [
            nilai(1, 10, 1, 60), nilai(1, 11, 1, 80, 70),
            nilai(1, 10, 2, 119.5, 3), nilai(1, 11, 2, 89, 130),     # keduanya sampai batas waktu
            nilai(1, 10, 3, 155, 5), nilai(1, 11, 3, 50, 170),       # PG melewati 120 + 30 menit
            nilai(1, 10, 4, 30, 8),                                  # diberi ulang; esai belum dikerjakan
            {"sesi_id": 1, "ujian_id": 11, "peserta_id": 4, "mulai": None, "selesai": None, "nilai": None, "jumlah_benar": None},
            # Sesi impor: jam seragam → bukan waktu nyata, tidak dipakai
            *[{**nilai(2, 10, p, 100), "mulai": "2025-01-10 09:00:00", "selesai": "2025-01-10 11:00:00"} for p in (5, 6, 7)],
        ],
        "jawaban_pg": [{"sesi_id": 1, "ujian_id": 10, "soal_id": 100 + j, "peserta_id": p, "pilihan": 0 if (p, j) == (1, 3) else 1,
                        "benar": 1, "ragu": 0} for p in (1, 2, 3, 4) for j in range(4)],
        "jawaban_esai": [
            {"sesi_id": 1, "ujian_id": 11, "soal_id": 200, "peserta_id": 1, "jumlah_kata": 40, "skor": 80},
            {"sesi_id": 1, "ujian_id": 11, "soal_id": 201, "peserta_id": 1, "jumlah_kata": 35, "skor": 0},
            {"sesi_id": 1, "ujian_id": 11, "soal_id": 200, "peserta_id": 2, "jumlah_kata": 50},
            {"sesi_id": 1, "ujian_id": 11, "soal_id": 201, "peserta_id": 2, "jumlah_kata": 0},     # disimpan kosong
            {"sesi_id": 1, "ujian_id": 11, "soal_id": 200, "peserta_id": 3, "jumlah_kata": 20},
            {"sesi_id": 1, "ujian_id": 11, "soal_id": 201, "peserta_id": 3, "jumlah_kata": 22},
        ],
        "kerjakan_ulang": [{"sesi_id": 1, "peserta_id": 4, "ujian_id": 10, "durasi_menit": None, "jawaban_tersimpan": 4,
                            "dibuat_pada": "2026-10-06 10:00:00"}],
        "tuk": [{"sesi_id": 1, "peserta_id": 1, "revisi": "Rev.1", "hasil_pemantauan": "ada", "jumlah_tidak_sesuai": 0,
                 "diverifikasi_pada": "2026-10-05 08:30:00"}],
    }
    return d


class DurasiTest(unittest.TestCase):
    def mart(self, data):
        with tempfile.TemporaryDirectory() as tmp:
            tulis_ekspor(Path(tmp), data)
            return durasi.jalankan(Ekspor(tmp))

    def test_status_kosong_dan_total(self):
        hasil = self.mart(data_durasi())
        m = hasil["mart_durasi_metode"]
        self.assertEqual(set(m["sesi_id"]), {1}, "sesi impor berjam seragam tidak dipakai")
        status = {(r.peserta_id, r.metode): r.status for r in m.itertuples()}
        self.assertEqual(status, {
            (1, "Pilihan ganda"): "Normal", (1, "Esai"): "Normal",
            (2, "Pilihan ganda"): "Habis waktu", (2, "Esai"): "Habis waktu",
            (3, "Pilihan ganda"): "Dipisah: melewati toleransi koneksi", (3, "Esai"): "Normal",
            (4, "Pilihan ganda"): "Dipisah: diberi ulang",
        })
        baris = m.set_index(["peserta_id", "metode"])
        self.assertEqual(baris.loc[(1, "Pilihan ganda"), "kosong"], 1)
        self.assertEqual(baris.loc[(1, "Esai"), "kosong"], 0)
        self.assertEqual(baris.loc[(2, "Esai"), "kosong"], 1)
        self.assertEqual(list(baris.loc[(3, "Pilihan ganda"), ["dipakai", "habis_waktu"]]), [0, 0])
        self.assertEqual(list(baris.loc[(2, "Esai"), ["dipakai", "habis_waktu"]]), [1, 1])
        self.assertEqual((baris.loc[(1, "Pilihan ganda"), "jumlah_soal"], baris.loc[(1, "Esai"), "jumlah_soal"]), (4, 2))
        # Nilai esai = rata-rata skor asesor (nilai 0 ikut), bukan grades.grade; belum dinilai = kosong
        self.assertEqual(baris.loc[(1, "Esai"), "nilai"], 40)
        self.assertTrue(pd.isna(baris.loc[(2, "Esai"), "nilai"]))
        self.assertEqual(baris.loc[(1, "Pilihan ganda"), "nilai"], 70)
        self.assertEqual(set(m["paket"]), {"v2"})
        self.assertEqual(set(m["bulan"]), {"2026-10"})

        p = hasil["mart_durasi_peserta"].set_index("peserta_id")
        self.assertEqual(p.loc[1, "total_efektif"], 140)
        self.assertEqual(p.loc[2, "total_efektif"], 208.5)
        self.assertTrue(pd.isna(p.loc[3, "total_efektif"]), "PG dipisah → tidak ada total efektif")
        self.assertTrue(pd.isna(p.loc[4, "esai_menit"]))
        self.assertEqual(p.loc[1, "keterangan"], "PG kosong 1; Pemantauan TUK: ada temuan")
        self.assertEqual(p.loc[2, "keterangan"], "PG habis waktu; Esai kosong 1; Esai habis waktu")
        self.assertEqual(p.loc[3, "keterangan"], "PG dipisah: melewati toleransi koneksi")
        self.assertEqual(p.loc[4, "keterangan"], "PG dipisah: diberi ulang")

    def test_ekspor_kosong_tetap_berkolom_lengkap(self):
        hasil = self.mart({})
        self.assertEqual(list(hasil["mart_durasi_metode"].columns), durasi.KOLOM_METODE)
        self.assertEqual(list(hasil["mart_durasi_peserta"].columns), durasi.KOLOM_PESERTA)


if __name__ == "__main__":
    unittest.main()

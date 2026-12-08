"""Uji ujung-ke-ujung: folder ekspor sintetis (kolom = EksporAnalitikService) → olah → gudang SQLite."""

import json
import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from analitik_edukia import gudang
from analitik_edukia.__main__ import main, olah
from analitik_edukia.kontrak import KOLOM_EKSPOR
from analitik_edukia.muat import Ekspor, EksporTidakValid

# Harus sama dengan kolom di App\Services\Analitik\EksporAnalitikService.
KOLOM = KOLOM_EKSPOR


def tulis_ekspor(folder: Path, data: dict[str, list[dict]], dibuat="2026-12-01 02:00:00"):
    for nama, kolom in KOLOM.items():
        pd.DataFrame(data.get(nama, []), columns=kolom).to_csv(folder / f"{nama}.csv", index=False)
    (folder / "manifest.json").write_text(json.dumps({
        "versi_format": 1, "minhash_versi": 1, "dibuat_pada": dibuat, "zona_waktu": "Asia/Jakarta",
        "dengan_nama": False, "tabel": {n: len(data.get(n, [])) for n in KOLOM}, "kolom": KOLOM,
    }))


def sidik_acak(rng) -> str:
    return rng.integers(0, 2**31 - 1, 128, dtype=np.uint32).astype(">u4").tobytes().hex()


def data_sintetis() -> dict[str, list[dict]]:
    rng = np.random.default_rng(10)
    d: dict[str, list[dict]] = {n: [] for n in KOLOM}
    d["skema"] = [{"skema_id": 1, "kode": "HSE", "kode_skema": "001", "judul": "Skema HSE"}]
    d["ujian"] = [
        {"ujian_id": 10, "kode": "exms-v2-hse-pg", "judul": "HSE PG", "tipe": "Pilihan Ganda", "skema_id": 1, "durasi_menit": 120, "versi_paket": "v2", "acak_soal": 1, "acak_opsi": 1},
        {"ujian_id": 11, "kode": "exms-v2-hse-esai", "judul": "HSE Esai", "tipe": "Essay", "skema_id": 1, "durasi_menit": 90, "versi_paket": "v2", "acak_soal": 0, "acak_opsi": 0},
    ]
    d["staf"] = [{"staf_id": 7, "nama": "Asesor A", "peran": "asesor"}, {"staf_id": 8, "nama": "Asesor B", "peran": "asesor"}]
    d["soal_pg"] = [{"soal_id": 100 + j, "ujian_id": 10, "nomor": j + 1, "jumlah_opsi": 4, "kunci": 1 + j % 4, "cuplikan": f"Soal {j}"} for j in range(20)]
    kunci_esai = sidik_acak(rng)
    d["soal_esai"] = [{"soal_id": 200, "ujian_id": 11, "nomor": 1, "ada_rubrik": 1, "cuplikan": "Jelaskan", "kunci_jumlah_kata": 40, "kunci_sidik": kunci_esai}]
    sidik_bersama = sidik_acak(rng)

    pid = 0
    for sesi in (1, 2, 3):
        d["sesi"].append({"sesi_id": sesi, "judul": f"Sesi {sesi}", "skema_id": 1, "kode_batch": "002",
                          "mulai": f"2026-0{sesi + 6}-10 08:00:00", "selesai": f"2026-0{sesi + 6}-12 17:00:00",
                          "ada_wawancara": 1, "verifikasi_tuk": 1, "ujian_pg_id": 10, "ujian_esai_id": 11,
                          "jumlah_peserta": 40, "dilacak": 1, "remidi": 0, "bobot_tulis": 70, "proporsi_pg": 65,
                          "bobot_wawancara": 30, "bobot_praktik_1": 0, "bobot_praktik_2": 0, "nilai_lulus": 60, "komposisi_beku": 0})
        for _ in range(40):
            pid += 1
            theta = rng.normal()
            d["peserta"].append({"peserta_id": pid, "pemohon_id": 1000 + pid, "no_peserta": f"HSE.002.2026.{pid:05d}", "skema_id": 1,
                                 "institusi": f"PT {pid % 5}", "jenis_kelamin": "L" if pid % 2 else "P",
                                 "pendidikan": ["SMA", "D3", "S1", "S2"][pid % 4], "kelompok_usia": "25-34", "aktif": 1})
            d["peserta_sesi"].append({"sesi_id": sesi, "peserta_id": pid})
            benar_total = 0
            for s in d["soal_pg"]:
                benar = rng.random() < sigmoid(1.2 * (theta - (s["nomor"] - 10) / 6))
                pilihan = s["kunci"] if benar else (s["kunci"] % 4) + 1
                benar_total += benar
                d["jawaban_pg"].append({"sesi_id": sesi, "ujian_id": 10, "soal_id": s["soal_id"], "peserta_id": pid,
                                        "pilihan": pilihan, "benar": int(benar), "ragu": 0})
            nilai_pg = benar_total / 20 * 100
            mulai = pd.Timestamp(f"2026-0{sesi + 6}-10 09:00:00") + pd.Timedelta(minutes=int(rng.integers(0, 60)))
            d["nilai_ujian"].append({"sesi_id": sesi, "ujian_id": 10, "peserta_id": pid, "mulai": mulai,
                                     "selesai": mulai + pd.Timedelta(minutes=int(rng.integers(40, 110))), "nilai": nilai_pg, "jumlah_benar": benar_total})
            d["nilai_ujian"].append({"sesi_id": sesi, "ujian_id": 11, "peserta_id": pid, "mulai": mulai + pd.Timedelta(hours=2),
                                     "selesai": mulai + pd.Timedelta(hours=3), "nilai": 0, "jumlah_benar": 0})
            asesor = 7 if pid % 2 else 8
            lunak = 12 if asesor == 8 else 0
            skor_esai = float(np.clip(40 + 0.5 * nilai_pg + lunak + rng.normal(0, 5), 0, 100))
            d["jawaban_esai"].append({"sesi_id": sesi, "ujian_id": 11, "soal_id": 200, "peserta_id": pid, "skor": round(skor_esai, 1),
                                      "asesor_id": asesor, "dinilai_pada": mulai + pd.Timedelta(days=2), "jumlah_kata": 60,
                                      "sidik": sidik_bersama if pid in (1, 2) else sidik_acak(rng), "ragu": 0})
            total_w = float(np.clip(50 + 0.4 * nilai_pg + rng.normal(0, 5), 0, 100))
            d["wawancara"].append({"sesi_id": sesi, "peserta_id": pid, "asesor_id": asesor, "gaya_wawancara": total_w,
                                   "penguasaan_materi": total_w, "kemampuan_hadapi_pertanyaan": total_w, "hasil_worksheet": total_w,
                                   "total": total_w, "dinilai_pada": mulai + pd.Timedelta(days=1)})
            d["penugasan_asesor"].append({"asesor_id": asesor, "sesi_id": sesi, "peserta_id": pid})
            akhir = 0.65 * 0.7 * nilai_pg + 0.35 * 0.7 * skor_esai + 0.3 * total_w
            lulus = akhir >= 60
            final = sesi < 3
            d["hasil"].append({"sesi_id": sesi, "peserta_id": pid, "terdaftar": 1, "percobaan": 1, "nilai_pg": nilai_pg,
                               "nilai_esai": skor_esai, "nilai_wawancara": total_w, "nilai_akhir": round(akhir, 2),
                               "keputusan": ("LULUS" if lulus else "TIDAK_LULUS") if final else None,
                               "pk_verifikasi_pada": "2026-08-20 10:00:00" if final else None,
                               "ms_verifikasi_pada": "2026-08-21 10:00:00" if final else None,
                               "final": int(final), "final_pada": "2026-08-22 10:00:00" if final else None,
                               "sk_terkirim_pada": "2026-08-25 10:00:00" if final and lulus else None,
                               "sp_terkirim_pada": "2026-08-25 10:00:00" if final else None,
                               "dokumen_tuntas": int(final), "punya_sertifikat": int(final and lulus),
                               "berlaku_sampai": "2027-02-01 00:00:00" if final and lulus else None,
                               "dengan_kan": 1, "fr_ak_14_ditandatangani": 1, "materai_status": "none"})
            d["permohonan"].append({"permohonan_id": pid, "pemohon_id": 1000 + pid, "peserta_id": pid, "skema_id": 1, "sesi_id": sesi,
                                    "status": "approved", "tujuan_asesmen": "Sertifikasi", "konteks_asesmen": "Sertifikasi Person",
                                    "dibuat_pada": f"2026-0{sesi + 5}-0{1 + pid % 9} 10:00:00",
                                    "diajukan_pada": f"2026-0{sesi + 5}-0{1 + pid % 9} 11:00:00",
                                    "disetujui_pada": f"2026-0{sesi + 5}-0{1 + pid % 9} 15:00:00", "materai_status": "none"})
            skor_awal = int(np.clip(10 + theta * 3 + rng.normal(0, 2), 0, 20))
            d["penilaian_awal"].append({"permohonan_id": pid, "skema_id": 1, "revisi": "Rev.04", "skor": skor_awal, "ambang": 8, "layak": int(skor_awal >= 8)})
            d["penilaian_awal_kriteria"].append({"permohonan_id": pid, "revisi": "Rev.04", "kriteria": "pendidikan", "label": "Pendidikan", "skor": skor_awal // 2, "skor_maks": 10})
    return d


class JalankanTest(unittest.TestCase):
    def test_pipeline_lengkap_ke_gudang_sqlite(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "ekspor").mkdir()
            tulis_ekspor(tmp / "ekspor", data_sintetis())
            eks = Ekspor(tmp / "ekspor")
            mart, snap = olah(eks)

            for nama in ["fakta_hasil", "mart_ujian_pg", "mart_soal_pg", "mart_pengecoh_pg", "mart_dif_pg",
                         "mart_kemiripan_pg", "mart_kemiripan_esai", "mart_waktu_ujian", "mart_asesor",
                         "mart_validitas_apl03", "mart_model_risiko", "mart_permohonan_bulanan", "mart_resertifikasi"]:
                self.assertIn(nama, mart)
                self.assertGreater(len(mart[nama].columns), 0, nama)

            fakta = mart["fakta_hasil"]
            self.assertEqual(len(fakta), 120)
            self.assertEqual(set(fakta.loc[fakta["sesi_id"] == 3, "tahap"]), {"Belum dinilai"})
            self.assertEqual(set(fakta.loc[fakta["sesi_id"] == 1, "tahap"]), {"Dokumen terkirim"})
            self.assertEqual(mart["mart_ujian_pg"].iloc[0]["n_peserta"], 120)

            esai = mart["mart_kemiripan_esai"]
            self.assertEqual(len(esai), 1)
            self.assertEqual((esai.iloc[0]["peserta_a"], esai.iloc[0]["peserta_b"], esai.iloc[0]["kemiripan"]), (1, 2, 1.0))

            asesor = mart["mart_asesor"]
            esai_b = asesor[(asesor["asesor_id"] == 8) & (asesor["komponen"] == "Esai") & (asesor["skema"] == "Semua")].iloc[0]
            self.assertEqual(esai_b["kategori"], "Cenderung lunak")

            model = mart["mart_model_risiko"].iloc[0]
            self.assertIsNotNone(model["status"])
            self.assertEqual(len(mart["mart_risiko_peserta"]) if model["auc_validasi_silang"] is not None else 40, 40)

            resert = mart["mart_resertifikasi"]
            self.assertTrue(set(resert["kategori"]) <= {"≤ 3 bulan", "3–6 bulan"})

            url = f"sqlite:///{tmp / 'gudang.db'}"
            for _ in range(2):          # dijalankan ulang di tanggal yang sama: snapshot diganti, bukan dobel
                gudang.simpan(mart, snap, eks.dibuat_pada, keluaran=tmp / "olah", url_gudang=url, info={"uji": 1})
            with closing(sqlite3.connect(tmp / "gudang.db")) as con:
                self.assertEqual(con.execute("SELECT COUNT(*) FROM snap_hasil").fetchone()[0], 120)
                self.assertEqual(con.execute("SELECT COUNT(*) FROM fakta_hasil").fetchone()[0], 120)
                self.assertEqual(con.execute("SELECT COUNT(*) FROM _pemuatan").fetchone()[0], 2)
            gudang.simpan(mart, snap, eks.dibuat_pada + pd.Timedelta(days=1), url_gudang=url)
            with closing(sqlite3.connect(tmp / "gudang.db")) as con:
                self.assertEqual(con.execute("SELECT COUNT(DISTINCT tanggal_snapshot) FROM snap_hasil").fetchone()[0], 2)

    def test_ekspor_kosong_tidak_membuat_pipeline_gagal(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "ekspor").mkdir()
            tulis_ekspor(tmp / "ekspor", {})
            kode = main(["jalankan", "--ekspor", str(tmp / "ekspor"), "--keluaran", str(tmp / "olah"),
                         "--gudang", f"sqlite:///{tmp / 'gudang.db'}"])
            self.assertEqual(kode, 0)
            with closing(sqlite3.connect(tmp / "gudang.db")) as con:
                tabel = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertIn("mart_soal_pg", tabel)
            self.assertIn("mart_resertifikasi", tabel)

    def test_versi_format_lain_ditolak(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            tulis_ekspor(tmp, {})
            manifest = json.loads((tmp / "manifest.json").read_text())
            manifest["versi_format"] = 99
            (tmp / "manifest.json").write_text(json.dumps(manifest))
            with self.assertRaises(EksporTidakValid):
                Ekspor(tmp)

    def test_kontrak_kolom_dicek_dari_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            tulis_ekspor(tmp, {})
            manifest = json.loads((tmp / "manifest.json").read_text())

            manifest["kolom"]["hasil"] = [k for k in KOLOM["hasil"] if k != "keputusan"] + ["kolom_baru"]
            del manifest["kolom"]["tuk"]
            (tmp / "manifest.json").write_text(json.dumps(manifest))
            with self.assertRaisesRegex(EksporTidakValid, r"hasil\.csv tanpa kolom keputusan.*tuk\.csv tidak ada"):
                Ekspor(tmp)

            manifest["kolom"] = {**KOLOM, "peserta": KOLOM["peserta"] + ["nama"], "file_baru": ["x"]}   # tambahan: boleh
            (tmp / "manifest.json").write_text(json.dumps(manifest))
            Ekspor(tmp)

            del manifest["kolom"]                           # ekspor lama tanpa daftar kolom: baris judul CSV
            (tmp / "manifest.json").write_text(json.dumps(manifest))
            Ekspor(tmp)
            (tmp / "skema.csv").write_text("skema_id,kode\n")
            with self.assertRaisesRegex(EksporTidakValid, "skema.csv tanpa kolom kode_skema, judul"):
                Ekspor(tmp)


def sigmoid(x):
    return 1 / (1 + np.exp(-x))


if __name__ == "__main__":
    unittest.main()


class KolomDashboardTest(unittest.TestCase):
    """Setiap kolom yang dipakai chart Superset harus ada di mart — juga saat ekspor kosong."""

    def kolom_dipakai(self):
        from analitik_edukia.superset import DASHBOARD
        for _, _, baris in DASHBOARD:
            for isi in baris:
                for item in isi:
                    if item[0] != "chart":
                        continue
                    _, nama, tabel_, form, _, _ = item
                    kolom = set(form.get("all_columns", [])) | set(form.get("groupby", []))
                    kolom |= {json.loads(k)[0] for k in form.get("order_by_cols", [])}
                    if form.get("x_axis"):
                        kolom.add(form["x_axis"])
                    yield nama, tabel_, kolom

    def periksa(self, data):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            tulis_ekspor(tmp, data)
            mart, snap = olah(Ekspor(tmp))
            semua = {**mart, **{n: df.assign(tanggal_snapshot=None) for n, df in snap.items()}}
            for nama, tabel_, kolom in self.kolom_dipakai():
                self.assertIn(tabel_, semua, f"{nama}: tabel {tabel_} tidak dibuat")
                hilang = kolom - set(semua[tabel_].columns)
                self.assertFalse(hilang, f"{nama}: kolom {hilang} tidak ada di {tabel_}")

    def test_data_sintetis(self):
        self.periksa(data_sintetis())

    def test_ekspor_kosong(self):
        self.periksa({})

    def test_kolom_filter_native_ada_di_semua_tabel_dashboardnya(self):
        """Filter native berlaku ke setiap chart dashboard lewat nama kolom: kolom yang tidak ada = chart galat."""
        from analitik_edukia.superset import DASHBOARD, FILTER_NATIVE
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            tulis_ekspor(tmp, {})
            mart, _ = olah(Ekspor(tmp))
        for _, slug, baris in DASHBOARD:
            tabel_dashboard = {i[2] for isi in baris for i in isi if i[0] == "chart"}
            for nama, target, kolom, _ in FILTER_NATIVE.get(slug, []):
                self.assertIn(target, tabel_dashboard, nama)
                for t in tabel_dashboard:
                    self.assertIn(kolom, mart[t].columns, f"filter {nama}: kolom {kolom} tidak ada di {t}")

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
from analitik_edukia.muat import KOLOM_SERTIFIKAT_LAMA, SUMBER_SERTIFIKAT_LAMA, Ekspor, EksporTidakValid

# Harus sama dengan kolom di App\Services\Analitik\EksporAnalitikService.
KOLOM = KOLOM_EKSPOR


def tulis_ekspor(folder: Path, data: dict[str, list[dict]], dibuat="2026-12-01 02:00:00", **manifest):
    for nama, kolom in KOLOM.items():
        pd.DataFrame(data.get(nama, []), columns=kolom).to_csv(folder / f"{nama}.csv", index=False)
    (folder / "manifest.json").write_text(json.dumps({
        "versi_format": 1, "minhash_versi": 1, "dibuat_pada": dibuat, "zona_waktu": "Asia/Jakarta",
        "dengan_nama": False, **manifest, "tabel": {n: len(data.get(n, [])) for n in KOLOM}, "kolom": KOLOM,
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

    def test_kolom_baru_di_tabel_tambah_gudang_lama(self):
        """Gudang dari versi sebelumnya: _pemuatan & snap_* sudah ada tanpa kolom baru → kolom ditambahkan, bukan gagal."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            db = tmp / "gudang.db"
            with closing(sqlite3.connect(db)) as con:
                con.execute('CREATE TABLE "_pemuatan" (versi_pengolah TEXT, dimuat_pada TIMESTAMP)')
                con.execute('CREATE TABLE "snap_uji" (a INTEGER, tanggal_snapshot TIMESTAMP)')
                con.commit()
            snap = {"snap_uji": pd.DataFrame({"a": [1], "b": ["x"]})}
            gudang.simpan({}, snap, pd.Timestamp("2026-12-11"), url_gudang=f"sqlite:///{db}",
                          info={"versi_pengolah": "x", "jumlah_arsip": 1})
            with closing(sqlite3.connect(db)) as con:
                self.assertEqual(con.execute("SELECT jumlah_arsip FROM _pemuatan").fetchone()[0], 1)
                self.assertEqual(con.execute("SELECT b FROM snap_uji").fetchone()[0], "x")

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


def data_arsip(cbt: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """Arsip CBT lama (analitik:ekspor-arsip): ID sesi/peserta digeser, bank soal sama dengan CBT (+ satu ujian lama),
    tanpa hasil/permohonan/wawancara/asesor."""
    rng = np.random.default_rng(3)
    d: dict[str, list[dict]] = {n: [] for n in KOLOM}
    d["skema"] = [{"skema_id": 1, "kode": "clsr-lama", "kode_skema": None, "judul": "Judul lama"}]
    d["ujian"] = [{**cbt["ujian"][0], "judul": "HSE PG (judul lama)", "versi_paket": "lama"},
                  {"ujian_id": 7, "kode": "exms-lama", "judul": "PG lama dihapus", "tipe": "Pilihan Ganda", "skema_id": 1,
                   "durasi_menit": 100, "versi_paket": "lama", "acak_soal": 1, "acak_opsi": 0}]
    d["soal_pg"] = list(cbt["soal_pg"]) + [{"soal_id": 505, "ujian_id": 7, "nomor": 1, "jumlah_opsi": 4, "kunci": 2, "cuplikan": "Lama"}]
    d["soal_esai"] = list(cbt["soal_esai"])
    d["sesi"] = [{**cbt["sesi"][0], "sesi_id": 1000012, "judul": "Sesi lama", "mulai": "2025-01-30 08:40:00",
                  "selesai": "2025-01-30 16:00:00", "ada_wawancara": 0, "verifikasi_tuk": 0, "dilacak": 0, "jumlah_peserta": 10,
                  "bobot_tulis": None, "proporsi_pg": None, "bobot_wawancara": None, "nilai_lulus": None}]
    sidik_peserta_1 = cbt["jawaban_esai"][0]["sidik"]
    for i in range(1, 11):
        pid = 1_000_000 + i
        d["peserta"].append({"peserta_id": pid, "no_peserta": f"HSE.2.2025.{i:05d}", "skema_id": 1, "institusi": "Univ",
                             "jenis_kelamin": "L" if i % 2 else "P", "aktif": 1})
        d["peserta_sesi"].append({"sesi_id": 1000012, "peserta_id": pid})
        benar_total = 0
        for s in cbt["soal_pg"]:
            benar = rng.random() < 0.6
            benar_total += benar
            d["jawaban_pg"].append({"sesi_id": 1000012, "ujian_id": 10, "soal_id": s["soal_id"], "peserta_id": pid,
                                    "pilihan": s["kunci"] if benar else (s["kunci"] % 4) + 1, "benar": int(benar), "ragu": 0})
        mulai = pd.Timestamp("2025-01-30 09:00:00")
        d["nilai_ujian"].append({"sesi_id": 1000012, "ujian_id": 10, "peserta_id": pid, "mulai": mulai,
                                 "selesai": mulai + pd.Timedelta(minutes=60 + i), "nilai": benar_total * 5, "jumlah_benar": benar_total})
        # peserta arsip 1 menulis esai yang sama dengan peserta CBT 1 → pasangan lintas sistem
        d["jawaban_esai"].append({"sesi_id": 1000012, "ujian_id": 11, "soal_id": 200, "peserta_id": pid, "jumlah_kata": 60,
                                  "sidik": sidik_peserta_1 if i == 1 else sidik_acak(rng), "ragu": 0})
    return d


class ArsipTest(unittest.TestCase):
    """--arsip: ekspor CBT Edukia lama ikut ke Psikometri PG & Integritas saja."""

    def siapkan(self, tmp: Path, arsip_data=None, sertifikat=None, **manifest_arsip):
        cbt = data_sintetis()
        (tmp / "ekspor").mkdir()
        (tmp / "arsip").mkdir()
        tulis_ekspor(tmp / "ekspor", cbt)
        tulis_ekspor(tmp / "arsip", arsip_data(cbt) if arsip_data else data_arsip(cbt), dibuat="2026-12-11 10:00:00",
                     **({"jenis": "arsip"} | manifest_arsip))
        if sertifikat is not None:
            pd.DataFrame(sertifikat, columns=KOLOM_SERTIFIKAT_LAMA).to_csv(tmp / "arsip" / "sertifikat_lama.csv", index=False)
        return Ekspor(tmp / "ekspor"), Ekspor(tmp / "arsip")

    def test_arsip_menambah_psikometri_dan_integritas_saja(self):
        with tempfile.TemporaryDirectory() as tmp:
            eks, arsip = self.siapkan(Path(tmp))
            tanpa, _ = olah(eks)
            mart, snap = olah(eks, [arsip])

            ujian = mart["mart_ujian_pg"].set_index("ujian_id")
            self.assertEqual(ujian.loc[10, "n_peserta"], 130)
            self.assertEqual(ujian.loc[10, "ujian"], "HSE PG")             # dimensi versi CBT
            self.assertEqual(ujian.loc[10, "jumlah_sesi"], 4)

            # Modul tanpa arsip tidak berubah: operasional, asesor, prediksi, durasi.
            for nama in ["fakta_hasil", "mart_waktu_proses", "mart_asesor", "mart_resertifikasi", "mart_durasi_metode"]:
                pd.testing.assert_frame_equal(tanpa[nama], mart[nama], obj=nama)
            self.assertEqual(len(snap["snap_hasil"]), 120)

            waktu = mart["mart_waktu_ujian"]
            self.assertEqual(waktu.groupby("sumber").size().to_dict(), {"Arsip (sistem lama)": 10, "CBT": 240})
            esai = mart["mart_kemiripan_esai"]
            lintas = esai[esai["sumber"] == "CBT + arsip"]
            self.assertEqual(len(lintas), 2)                                # peserta CBT 1 & 2 mirip peserta arsip 1
            self.assertEqual(set(lintas["peserta_b"]) | set(lintas["peserta_a"]), {1, 2, 1_000_001})
            self.assertEqual(set(tanpa["mart_waktu_ujian"]["sumber"]), {"CBT"})   # kolom tetap ada tanpa arsip

    def test_sertifikat_lama_masuk_resertifikasi(self):
        sertifikat = [
            # Ekspor CBT dibuat 2026-12-01: April 2027 = 121 hari lagi → 3–6 bulan.
            {"sertifikat_id": 1, "no_sertifikat": "001-0001-04-2024-00001", "skema_id": 1, "batch": 1,
             "terbit_pada": "2024-04-01 00:00:00", "berlaku_sampai": "2027-04-01 00:00:00"},
            {"sertifikat_id": 2, "no_sertifikat": "004-003-06-2025-00001", "skema_id": 1, "batch": 3,
             "terbit_pada": "2025-06-30 00:00:00", "berlaku_sampai": "2028-06-30 00:00:00"},
            {"sertifikat_id": 3, "no_sertifikat": "999", "skema_id": None, "batch": 1, "terbit_pada": None, "berlaku_sampai": None},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            eks, arsip = self.siapkan(Path(tmp), sertifikat=sertifikat)
            tanpa, _ = olah(eks)
            mart, _ = olah(eks, [arsip])

        r = mart["mart_resertifikasi"]
        lama = r[r["sumber"] == SUMBER_SERTIFIKAT_LAMA].set_index("no_sertifikat")
        self.assertEqual(list(lama.index), ["001-0001-04-2024-00001", "004-003-06-2025-00001"])    # tanpa tanggal: dilewati
        self.assertEqual(lama.loc["001-0001-04-2024-00001", "kategori"], "3–6 bulan")
        self.assertEqual(lama.loc["001-0001-04-2024-00001", "sisa_hari"], 121)
        self.assertEqual(lama.loc["004-003-06-2025-00001", "skema"], "HSE")
        self.assertEqual(int(lama["sudah_daftar_ulang"].sum()), 0)
        self.assertTrue(lama["no_peserta"].isna().all())
        self.assertEqual(len(r), len(tanpa["mart_resertifikasi"]) + 2)
        self.assertEqual(set(tanpa["mart_resertifikasi"]["sumber"]), {"CBT"})
        self.assertTrue(r["berlaku_sampai"].is_monotonic_increasing)

    def test_id_arsip_bentrok_ditolak(self):
        def bentrok(cbt):
            d = data_arsip(cbt)
            d["sesi"][0]["sesi_id"] = 1
            return d

        with tempfile.TemporaryDirectory() as tmp:
            eks, arsip = self.siapkan(Path(tmp), bentrok)
            with self.assertRaises(EksporTidakValid):
                olah(eks, [arsip])

    def test_folder_bukan_arsip_ditolak(self):
        with tempfile.TemporaryDirectory() as tmp:
            eks, _ = self.siapkan(Path(tmp), jenis="cbt")
            with self.assertRaises(EksporTidakValid):
                olah(eks, [eks])

    def test_cli_menerima_arsip(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            self.siapkan(tmp)
            kode = main(["jalankan", "--ekspor", str(tmp / "ekspor"), "--arsip", str(tmp / "arsip"),
                         "--gudang", f"sqlite:///{tmp / 'gudang.db'}"])
            self.assertEqual(kode, 0)
            with closing(sqlite3.connect(tmp / "gudang.db")) as con:
                self.assertEqual(con.execute("SELECT jumlah_arsip FROM _pemuatan").fetchone()[0], 1)
                self.assertEqual(con.execute("SELECT COUNT(*) FROM mart_waktu_ujian WHERE sumber = 'Arsip (sistem lama)'").fetchone()[0], 10)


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

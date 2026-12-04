r"""Kontrak dengan ekspor Laravel (cbt.sistemedu.com: php artisan analitik:ekspor, EksporAnalitikService).

Pengolah ini repo terpisah, jadi kolom yang dibutuhkannya dicatat di sini dan dicocokkan dengan daftar kolom di
manifest.json setiap ekspor (`Ekspor` di muat.py). Di repo CBT, daftar yang sama dikunci oleh
tests/Feature/AnalitikEksporTest.php (konstanta KOLOM).

- Kolom/file baru di ekspor: tidak apa-apa (diabaikan sampai dipakai di sini).
- Kolom diganti nama/dihapus/berubah arti: ekspor menaikkan VERSI_FORMAT → naikkan juga di sini dan sesuaikan daftar.
- Mengubah MinHash (App\Support\Analitik\MinHash::VERSI) → naikkan MINHASH_VERSI.
"""

from __future__ import annotations

VERSI_FORMAT = 1
MINHASH_VERSI = 1

# Kolom yang ada bila ekspor dijalankan dengan --dengan-nama.
KOLOM_OPSIONAL = {"peserta": ["nama"]}

KOLOM_EKSPOR: dict[str, list[str]] = {
    "skema": ["skema_id", "kode", "kode_skema", "judul"],
    "peserta_sesi": ["sesi_id", "peserta_id"],
    "sesi": ["sesi_id", "judul", "skema_id", "kode_batch", "mulai", "selesai", "ada_wawancara", "verifikasi_tuk",
             "ujian_pg_id", "ujian_esai_id", "ujian_praktik_id", "ujian_praktik2_id", "pengambil_keputusan_id",
             "jumlah_peserta", "dilacak", "remidi", "bobot_tulis", "proporsi_pg", "bobot_wawancara", "bobot_praktik_1",
             "bobot_praktik_2", "nilai_lulus", "komposisi_beku"],
    "ujian": ["ujian_id", "kode", "judul", "tipe", "skema_id", "durasi_menit", "versi_paket", "acak_soal", "acak_opsi"],
    "soal_pg": ["soal_id", "ujian_id", "nomor", "jumlah_opsi", "kunci", "cuplikan"],
    "jawaban_pg": ["sesi_id", "ujian_id", "soal_id", "peserta_id", "pilihan", "benar", "ragu"],
    "nilai_ujian": ["sesi_id", "ujian_id", "peserta_id", "mulai", "selesai", "nilai", "jumlah_benar"],
    "soal_esai": ["soal_id", "ujian_id", "nomor", "ada_rubrik", "cuplikan", "kunci_jumlah_kata", "kunci_sidik"],
    "jawaban_esai": ["sesi_id", "ujian_id", "soal_id", "peserta_id", "skor", "asesor_id", "dinilai_pada", "jumlah_kata", "sidik", "ragu"],
    "wawancara": ["sesi_id", "peserta_id", "asesor_id", "gaya_wawancara", "penguasaan_materi",
                  "kemampuan_hadapi_pertanyaan", "hasil_worksheet", "total", "dinilai_pada"],
    "praktik": ["sesi_id", "peserta_id", "bagian", "skor", "asesor_id", "dinilai_pada"],
    "praktik_percobaan": ["sesi_id", "peserta_id", "bagian", "ujian_id", "mulai", "durasi_menit", "diunggah_pada"],
    "penugasan_asesor": ["asesor_id", "sesi_id", "peserta_id"],
    "peserta": ["peserta_id", "pemohon_id", "no_peserta", "skema_id", "institusi", "jenis_kelamin", "pendidikan", "kelompok_usia", "aktif"],
    "hasil": ["sesi_id", "peserta_id", "terdaftar", "percobaan", "nilai_pg", "nilai_esai", "nilai_wawancara", "nilai_praktik",
              "nilai_akhir", "keputusan", "pk_verifikasi_pada", "ms_verifikasi_pada", "final", "final_pada",
              "sk_terkirim_pada", "sp_terkirim_pada", "dokumen_tuntas", "punya_sertifikat", "berlaku_sampai", "dengan_kan",
              "fr_ak_14_ditandatangani", "materai_status"],
    "permohonan": ["permohonan_id", "pemohon_id", "peserta_id", "skema_id", "sesi_id", "status", "tujuan_asesmen",
                   "konteks_asesmen", "dibuat_pada", "diajukan_pada", "disetujui_pada", "asesor_verifikasi_pada",
                   "rekomendasi_asesor", "materai_status", "materai_biaya", "materai_dibayar_pada", "materai_dibubuhkan_pada"],
    "penilaian_awal": ["permohonan_id", "skema_id", "revisi", "skor", "ambang", "layak"],
    "penilaian_awal_kriteria": ["permohonan_id", "revisi", "kriteria", "label", "skor", "skor_maks"],
    "tuk": ["sesi_id", "peserta_id", "revisi", "lokasi", "kesimpulan_awal", "kesimpulan_ulang", "kesimpulan_akhir",
            "hasil_pemantauan", "jumlah_tidak_sesuai", "diverifikasi_pada"],
    "kerjakan_ulang": ["sesi_id", "peserta_id", "ujian_id", "durasi_menit", "jawaban_tersimpan", "dibuat_pada"],
    "staf": ["staf_id", "nama", "peran"],
}


def selisih(kolom_ekspor: dict[str, list[str]]) -> list[str]:
    """Daftar masalah (file/kolom yang dibutuhkan tetapi tidak ada di ekspor). Kosong = cocok."""
    masalah = []
    for nama, wajib in KOLOM_EKSPOR.items():
        if nama not in kolom_ekspor:
            masalah.append(f"{nama}.csv tidak ada")
            continue
        hilang = [k for k in wajib if k not in kolom_ekspor[nama]]
        if hilang:
            masalah.append(f"{nama}.csv tanpa kolom {', '.join(hilang)}")
    return masalah

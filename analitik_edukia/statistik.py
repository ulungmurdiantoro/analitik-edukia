"""Fungsi statistik dasar dengan numpy saja (tanpa SciPy/scikit-learn): korelasi, AUC, regresi logistik ridge,
sebaran Poisson-binomial, uji Mantel-Haenszel, dan peramalan Holt teredam."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd


def norm_sf(z: float) -> float:
    """P(Z > z) untuk Z ~ N(0, 1)."""
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def chi2_1_sf(x: float) -> float:
    """P(X > x) untuk X ~ chi-kuadrat 1 derajat bebas."""
    return math.erfc(math.sqrt(max(x, 0.0) / 2.0))


def sigmoid(x: np.ndarray) -> np.ndarray:
    return 0.5 * (1.0 + np.tanh(0.5 * x))


def korelasi(x, y) -> float:
    """Pearson; NaN bila data < 3 atau salah satu tidak bervariasi."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    ok = ~(np.isnan(x) | np.isnan(y))
    x, y = x[ok], y[ok]
    if len(x) < 3 or x.std() == 0 or y.std() == 0:
        return float("nan")
    return float(np.corrcoef(x, y)[0, 1])


def spearman(x, y) -> float:
    x = pd.Series(np.asarray(x, dtype=float))
    y = pd.Series(np.asarray(y, dtype=float))
    ok = x.notna() & y.notna()
    return korelasi(x[ok].rank(), y[ok].rank())


def auc(y, skor) -> float:
    """Luas di bawah kurva ROC (Mann-Whitney, ties = setengah). y: 1 = positif."""
    y = np.asarray(y, dtype=float)
    s = np.asarray(skor, dtype=float)
    ok = ~(np.isnan(y) | np.isnan(s))
    y, s = y[ok], s[ok]
    n1 = int((y == 1).sum())
    n0 = int((y == 0).sum())
    if n1 == 0 or n0 == 0:
        return float("nan")
    r = pd.Series(s).rank().to_numpy()
    return float((r[y == 1].sum() - n1 * (n1 + 1) / 2.0) / (n1 * n0))


def poisson_binomial_sf(p, k: int) -> float:
    """P(X >= k) untuk X = jumlah Bernoulli independen berpeluang p_i (dihitung tepat)."""
    p = np.asarray(p, dtype=float)
    if k <= 0:
        return 1.0
    if k > len(p):
        return 0.0
    dist = np.zeros(len(p) + 1)
    dist[0] = 1.0
    for i, pi in enumerate(p, start=1):
        dist[1 : i + 1] = dist[1 : i + 1] * (1 - pi) + dist[0:i] * pi
        dist[0] *= 1 - pi
    return float(min(1.0, max(0.0, dist[k:].sum())))


def logistik_ridge(X: np.ndarray, y: np.ndarray, lam: float = 1.0, maks_iter: int = 100) -> np.ndarray:
    """Regresi logistik ber-penalti L2 (intersep tidak dipenalti), IRLS/Newton. Mengembalikan [intersep, koef...].
    X sebaiknya sudah distandarkan supaya penalti adil antar-fitur."""
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)
    Xb = np.column_stack([np.ones(len(X)), X])
    pen = np.full(Xb.shape[1], lam)
    pen[0] = 0.0
    beta = np.zeros(Xb.shape[1])
    for _ in range(maks_iter):
        p = sigmoid(Xb @ beta)
        w = np.clip(p * (1 - p), 1e-9, None)
        grad = Xb.T @ (y - p) - pen * beta
        hess = Xb.T @ (Xb * w[:, None]) + np.diag(pen)
        langkah = np.linalg.solve(hess, grad)
        beta += langkah
        if np.max(np.abs(langkah)) < 1e-8:
            break
    return beta


def prediksi_logistik(beta: np.ndarray, X: np.ndarray) -> np.ndarray:
    X = np.asarray(X, dtype=float)
    return sigmoid(beta[0] + X @ beta[1:])


def auc_validasi_silang(X: np.ndarray, y: np.ndarray, lipatan: int = 5, lam: float = 1.0, benih: int = 0) -> float:
    """AUC dari prediksi di luar lipatan (k-fold terstratifikasi): perkiraan kinerja model pada peserta baru."""
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=int)
    rng = np.random.default_rng(benih)
    lipat = np.empty(len(y), dtype=int)
    for kelas in (0, 1):
        idx = np.flatnonzero(y == kelas)
        rng.shuffle(idx)
        lipat[idx] = np.arange(len(idx)) % lipatan
    pred = np.empty(len(y))
    for f in range(lipatan):
        latih = lipat != f
        mu = X[latih].mean(axis=0)
        sd = X[latih].std(axis=0)
        sd[sd == 0] = 1.0
        beta = logistik_ridge((X[latih] - mu) / sd, y[latih], lam)
        pred[~latih] = prediksi_logistik(beta, (X[~latih] - mu) / sd)
    return auc(y, pred)


def mantel_haenszel(benar: np.ndarray, fokus: np.ndarray, strata: np.ndarray) -> dict:
    """Uji DIF Mantel-Haenszel satu butir. benar: 0/1, fokus: True = kelompok fokus, strata: skor total.
    Mengembalikan alpha (rasio odds umum; > 1 = menguntungkan kelompok acuan), delta ETS, chi-kuadrat & p."""
    benar = np.asarray(benar, dtype=float)
    fokus = np.asarray(fokus, dtype=bool)
    strata = np.asarray(strata)
    pembilang = penyebut = jumlah_a = harapan_a = varians_a = 0.0
    for s in np.unique(strata):
        m = strata == s
        n = m.sum()
        if n < 2:
            continue
        acuan = m & ~fokus
        fok = m & fokus
        n_r, n_f = acuan.sum(), fok.sum()
        if n_r == 0 or n_f == 0:
            continue
        a = benar[acuan].sum()
        b = n_r - a
        c = benar[fok].sum()
        d = n_f - c
        m1 = a + c
        m0 = n - m1
        pembilang += a * d / n
        penyebut += b * c / n
        jumlah_a += a
        harapan_a += n_r * m1 / n
        varians_a += n_r * n_f * m1 * m0 / (n * n * (n - 1))
    if pembilang == 0 or penyebut == 0 or varians_a == 0:
        return {"alpha": float("nan"), "delta": float("nan"), "chi2": float("nan"), "p": float("nan")}
    alpha = pembilang / penyebut
    chi2 = (abs(jumlah_a - harapan_a) - 0.5) ** 2 / varians_a
    return {"alpha": alpha, "delta": -2.35 * math.log(alpha), "chi2": chi2, "p": chi2_1_sf(chi2)}


def holt_teredam(y, h: int) -> tuple[np.ndarray, np.ndarray]:
    """Peramalan Holt (tren teredam) dengan pencarian grid parameter. Mengembalikan (perkiraan, galat baku per langkah).
    Ringan & cukup untuk deret bulanan pendek; bukan pengganti model musiman bila data sudah bertahun-tahun.
    Peredam φ sengaja ≤ 0,9: deret pendek mudah memberi tren semu, jadi tren cepat mendatar."""
    y = np.asarray(y, dtype=float)
    if len(y) < 3:
        rata = float(y.mean()) if len(y) else 0.0
        sd = float(y.std()) if len(y) > 1 else rata
        return np.full(h, rata), np.full(h, sd)
    terbaik = None
    for alpha in (0.1, 0.2, 0.3, 0.5, 0.7, 0.9):
        for beta in (0.0, 0.05, 0.1, 0.2, 0.3):
            for phi in (0.7, 0.8, 0.9):
                lvl, tren = y[0], y[1] - y[0]
                galat = []
                for t in range(1, len(y)):
                    ramal = lvl + phi * tren
                    galat.append(y[t] - ramal)
                    lvl_baru = alpha * y[t] + (1 - alpha) * ramal
                    tren = beta * (lvl_baru - lvl) + (1 - beta) * phi * tren
                    lvl = lvl_baru
                sse = float(np.sum(np.square(galat)))
                if terbaik is None or sse < terbaik[0]:
                    terbaik = (sse, alpha, phi, lvl, tren, len(galat))
    sse, alpha, phi, lvl, tren, n = terbaik
    sd = math.sqrt(sse / max(n - 1, 1))
    langkah = np.arange(1, h + 1)
    redam = np.array([sum(phi**j for j in range(1, m + 1)) for m in langkah])
    ramalan = np.maximum(lvl + redam * tren, 0.0)
    galat_baku = sd * np.sqrt(1 + (langkah - 1) * alpha**2)
    return ramalan, galat_baku

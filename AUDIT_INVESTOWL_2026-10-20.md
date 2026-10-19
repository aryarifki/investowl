# LAPORAN AUDIT TEKNIS INVESTOWL / SMTRACKER

**Tanggal audit:** 20 Oktober 2026
**Cakupan:** `SMtracker` (scanner, ML, cron) + `investowl/backend` (FastAPI) + `investowl/frontend` (Next.js)
**Sifat:** Read-only forensic audit — tidak ada perubahan kode. Satu-satunya operasi tulis adalah `ANALYZE` pada 4 tabel (refresh statistik planner, bukan perubahan data).
**Basis data:** `bandarmology` @ PostgreSQL 5432 (589 MB, 28 tabel), 928.719 baris `prices`, 1.903.451 baris `broker_activity`.
**Metode:** pembacaan kode, verifikasi numerik terhadap referensi textbook, replay state machine 1.031 sesi, `EXPLAIN (ANALYZE, BUFFERS)`, pengukuran latensi endpoint live, audit metadata model.

---

## A. EXECUTIVE SUMMARY

### A.1 Skor Kesehatan Keseluruhan: **35 / 100**

| Dimensi | Bobot | Skor | Kontribusi | Kesimpulan |
|---|---:|---:|---:|---|
| Matematika & Logika | 35% | 38 | 13,3 | Indikator dasar benar; state machine & scoring engine rusak secara struktural |
| Performa | 25% | 52 | 13,0 | Query berat dapat diperbaiki 4–8×; dua endpoint tidak ter-cache (10–25 dtk) |
| ML & Kualitas Data | 40% | 22 | 8,8 | Model aktif lebih buruk dari acak, dataset tidak valid, retraining tidak pernah jalan |
| **Total** | 100% | — | **35,1** | **Tidak layak produksi tanpa perbaikan P0** |

### A.2 Temuan Kritis (8)

| # | Temuan | Dampak Langsung |
|---|---|---|
| K1 | **Nol sinyal BUY sejak 2026-10-09.** Regime `CRASH` memberi multiplier 0,65 → skor maksimum 65, sedangkan threshold = 75. Secara matematis tidak ada sinyal yang bisa lolos. | Aplikasi menampilkan "tidak ada sinyal" 7 sesi berturut-turut |
| K2 | **State machine terkunci `CRASH` selama 151 hari bursa** (2026-03-02 → 2026-10-19). `CONFIRMED_BOTTOM` **0 kejadian dalam 1.031 sesi** karena syaratnya mustahil dipenuhi. | Tidak ada fase pemulihan; radar selalu merah |
| K3 | **`ml_win_prob` tercemar di 61% baris** (5.574/9.196): jika model tidak menghasilkan probabilitas, sistem memakai `composite_score` sebagai "probabilitas". | Angka "win probability" di UI adalah skor mentah, bukan probabilitas |
| K4 | **Training–serving skew ekstrem:** 91,5% data latih (495/541) berada di rentang skor 20–63, sedangkan scanner sekarang hanya memancarkan skor ≥65. | Model belajar dari populasi yang tidak pernah dilihat saat inferensi |
| K5 | **Model produksi v2.0 lebih buruk daripada acak**: ROC-AUC 0,4388; PR-AUC 0,1265 < baseline 0,1438; win-rate@threshold 5,0% vs base 13,7%. Model ini menjadi *hard veto*. | Sinyal bagus ditolak; model tidak menambah nilai |
| K6 | **Data foreign flow kosong 879 dari 1.031 sesi** (2022-07-01 → 2025-12-31, Apr & Mei 2026). Klaim "kalibrasi 1.031 hari bursa" tidak valid. | Seluruh ambang exodus dikalibrasi pada 152 sesi |
| K7 | **`auto_retrain.py` selalu gagal** (argparse exit 2) dan tidak ada acceptance gate/rollback; model ditimpa di tempat. | Retraining otomatis tidak pernah berhasil sejak dibuat |
| K8 | **Pipeline produksi gagal 3 dari 4 hari bursa terakhir** (15, 16, 19 Okt). Kegagalan ETL diperlakukan non-fatal. | Data dan sinyal tidak ter-update tanpa alarm yang memadai |

### A.3 Estimasi Usaha Perbaikan

| Prioritas | Jumlah Item | Estimasi |
|---|---:|---:|
| P0 (blocker) | 8 | 22 person-day |
| P1 (high) | 11 | 20 person-day |
| P2 (medium/low) | 10 | 12 person-day |
| **Total** | **29** | **±54 person-day** (±11 minggu 1 engineer, ±4 minggu 3 engineer) |

### A.4 Yang Sudah Benar

Perlu ditegaskan agar perbaikan fokus pada hal yang salah:

- **RSI, ATR, CMF, OBV, VWAP** cocok dengan referensi textbook hingga **0,000000** pada 5 emiten × 400 bar (BBCA, BBRI, TLKM, ASII, ANTM).
- **Bobot composite berjumlah tepat 1,00** (0,30/0,35/0,15/0,10/0,10) dan guardrail big-cap (`ts >= 55`) bekerja.
- **Formula Kelly** `(p·b − q)/b`, half-Kelly ×0,5, dan cap 0,25 benar; pembagian nol sudah dijaga.
- **Label `signal_outcomes` konsisten** (tidak ada WIN dengan PnL negatif, tidak ada double-hit TP/SL).
- **Unit data terverifikasi**: `volume` dalam lembar, `value` dalam Rupiah, `foreign_buy/sell` dalam lembar — formula VWAP berdimensi benar.

---

## B. TEMUAN MATEMATIKA & LOGIKA

### B.1 Indikator Teknikal

**Metode:** implementasi `scanner.py` dibandingkan dengan implementasi referensi independen (Wilder RMA eksplisit, bukan `ewm`) pada 400 bar terakhir, 5 emiten.

| Indikator | Lokasi | Hasil | Selisih Maks | Status |
|---|---|---|---:|---|
| RSI(14) | `scanner.py:745` | Cocok | 0,000000 | ✅ |
| ATR(14) | `scanner.py:737` | Cocok | 0,000000 | ✅ |
| CMF(14) | `scanner.py:717` | Cocok | 0,000000 | ✅ |
| OBV | `scanner.py:725` | Cocok | 0,000000 | ✅ |
| VWAP (`value/volume`) | turunan | Korelasi 0,9983 dgn close; rasio 0,99977 | — | ✅ |
| **MFI(14)** | `scanner.py:729` | **Salah pada seri naik monoton** | **50 vs 100** | ❌ |

**Edge case terverifikasi:**

| Kasus | Output | Seharusnya | Verdict |
|---|---:|---:|---|
| CMF, H==L sepanjang window | 0 | 0 (tidak ada range) | ✅ |
| ATR, harga flat | 0 | 0 | ✅ |
| RSI, harga flat | 50 | 50 | ✅ |
| MFI, seri turun monoton | 0 | 0 | ✅ |
| **MFI, seri naik monoton** | **50,0** | **100,0** | ❌ |

**Akar masalah MFI** (`scanner.py:729`):

```python
neg = neg.replace(0, np.nan)          # hari tanpa penurunan → NaN
mf_ratio = pos.rolling(p).sum() / neg.rolling(p).sum()   # → NaN
mfi = 100 - (100 / (1 + mf_ratio))
return mfi.fillna(50)                 # NaN dipaksa jadi netral 50
```

Pada 14 hari yang seluruhnya naik, `neg == 0` sehingga rasio menjadi `NaN` dan `.fillna(50)` mengubah kondisi **jenuh beli ekstrem menjadi netral**.

**Dampak terukur** (MFI dipakai di dua tempat):

```python
# scanner.py:1273-1278 — Technical Score
ts = 50.0 + clip(cmf_v * 120, -24, 24)
if   mfi_v < 30: ts += 15
elif mfi_v < 45: ts += 7
elif mfi_v > 70: ts -= 15        # TIDAK PERNAH KENA saat MFI bug
```

```python
# scanner.py:955-956 — soft gate
if mfi_v > 75: soft_penalty += 10   # TIDAK PERNAH KENA saat MFI bug
```

Total bias maksimum: **+15 poin `ts` (×0,30 = +4,5) + 10 poin penalti yang lolos = +14,5 poin composite** untuk saham momentum parabolik — justru saham yang paling berbahaya dibeli di puncak.

**Severity: High.** Bukan karena formulasinya salah, tetapi karena biasnya sistematis dan searah (selalu menaikkan skor ekstrem).

**Temuan tambahan (Medium):** `ts` — 30% dari composite — sebenarnya **hanya ditentukan oleh CMF (rentang ±24) dan MFI (±15)**. RSI, OBV, dan ATR dihitung tetapi hanya dipakai sebagai gate, tidak memberi kontribusi skor. Secara statistik, komponen 30% ini adalah fungsi dua variabel, bukan lima.

**Wilder seeding (Low):** `ewm(alpha=1/p, adjust=False)` menyimpang dari RMA Wilder sejati:

| Bar | Selisih RSI |
|---:|---:|
| 14 | 12,48 poin |
| 100 | 0,040 poin |
| 200 | 0,000019 poin |

Karena produksi memakai window ~239 bar, konvergensinya sudah tercapai. **Tidak perlu diperbaiki**, cukup didokumentasikan.

---

### B.2 Deteksi Fase Wyckoff

**Distribusi 965 emiten (2026-10-19):**

| Fase | Jumlah | Porsi | Interpretasi kode |
|---|---:|---:|---|
| UNKNOWN | 529 | 54,8% | Tidak terklasifikasi |
| A | 257 | 26,6% | "Selling climax" |
| B | 167 | 17,3% | Akumulasi |
| E | 8 | 0,8% | Markup |
| D | 2 | 0,2% | Markup awal |
| C | 2 | 0,2% | Spring/test |

**Temuan kritis: Phase A adalah proksi downtrend, bukan selling climax.**

Rata-rata return 60 hari untuk saham ber-fase A = **−17,2%**. Artinya classifier menandai saham yang **sedang jatuh** sebagai "climax", tanpa membedakan apakah volume penjualan sudah klimaks dan berbalik. Akibatnya:

- 26,6% universe mendapat `phase_bonus = −30` (lihat B.6), bukan bonus akumulasi.
- Fase lanjutan (D/E) yang justru sinyal beli hanya 1,0% gabungan.
- `UNKNOWN` 54,8% membuat bonus −5 berlaku pada mayoritas universe.

**Severity: High.** Distribusi ini bukan distribusi Wyckoff yang sehat; ia ≈ classifier "saham turun vs tidak".

---

### B.3 Deteksi VCP

**Distribusi:** 961/965 `NONE`, 3 `C`, 1 `B`, 0 `A`.

**Penyebab:** syarat kontraksi jauh lebih ketat daripada Minervini.

```python
# scanner.py:802 — detect_vcp_grade
contracting = (r15 < r30 * 0.75) and (r30 < r60 * 0.85)
```

Minervini mendefinisikan kontraksi sebagai **penyusutan rentang bertahap** (umumnya 2–3 kontraksi berurutan, rasio ~0,5–0,8 antar-leg). Kode mensyaratkan **dua kontraksi sekaligus** dengan ambang 0,75 **dan** 0,85 pada periode 15/30/60 hari — kombinasi yang secara empiris hampir tidak pernah terjadi pada 965 emiten.

**Konsekuensi:** komponen VCP berbobot **10%** dan nilainya `0` untuk 99,6% universe (lihat B.6). Bobot itu secara efektif mati, bukan netral.

**Bug laten (Medium): fallback MA yang menciptakan double-counting.**

```python
# Untuk n < 200: ma200 = ma150 ; untuk n < 150: ma50 = ... ma150
tscore = sum([lp > ma50, lp > ma150, lp > ma200])
```

Ketika `n < 200`, `ma200` identik dengan `ma150`, sehingga satu kondisi yang sama dihitung dua kali. Untuk `n < 150`, tiga kondisi bisa identik. Saham dengan histori pendek (IPO baru) mendapat `tscore` yang terlalu tinggi atau terlalu rendah secara artifisial. Per 2026-10-19 dampaknya kecil karena sebagian besar emiten punya histori panjang, tetapi ini bug yang akan aktif saat universe diperluas.

**Severity: High (dead weight) / Medium (latent bug).**

---

### B.4 Foreign Exodus State Machine v3.2

Ini adalah komponen paling rusak dalam sistem.

#### B.4.1 Distribusi state — 1.031 sesi (2022-07-01 → 2026-10-19)

| State | Hari | Porsi |
|---|---:|---:|
| NORMAL | 854 | 82,8% |
| **CRASH** | **167** | **16,2%** |
| RECOVERY_TESTING | 4 | 0,39% |
| WARNING | 5 | 0,48% |
| BOTTOMING | 1 | 0,10% |
| **CONFIRMED_BOTTOM** | **0** | **0,00%** |

#### B.4.2 CRITICAL — State `CRASH` terkunci 151 hari bursa

`CRASH` aktif kontinu dari **2026-03-02 sampai 2026-10-19** (151 sesi). Tidak pernah keluar. Selama 7 bulan itu, seluruh UI menampilkan rezim krisis dan seluruh sinyal terkena penalti regime.

**Akar masalah 1 — exit dari CRASH tidak pernah terpenuhi.**

Transisi keluar mensyaratkan `cumulative_recovery_flow >= 0.05 × bottom_reference_exodus`. Dengan `bottom_reference_exodus` 80–90 T, ambangnya **4,0–4,5 T**. Inflow 5-hari terbaik yang pernah tercatat sepanjang 1.031 sesi adalah **+3,351 T**. Secara matematis, **ambang ini tidak pernah bisa dicapai** — bukan "belum tercapai", tetapi mustahil dengan distribusi data yang ada.

**Akar masalah 2 — `CONFIRMED_BOTTOM` mustahil.**

Butuh kombinasi: (a) inflow kumulatif ≥5% exodus, (b) state BOTTOMING, (c) konfirmasi harga. Karena (a) mustahil, state ini **0 kejadian dalam 1.031 sesi**. Seluruh jalur pemulihan (BOTTOMING → RECOVERY_TESTING → CONFIRMED_BOTTOM) praktis mati; `BOTTOMING` hanya muncul 1 hari.

**Severity: Critical.**

#### B.4.3 CRITICAL — Multiplier regime vs threshold: sinyal mustahil

```python
final = int(np.clip(raw * regime_multiplier, 0, 100))
if final >= threshold: emit_signal()
```

| Regime | Multiplier | Skor maksimum teoretis | Threshold | Syarat `raw` agar lolos |
|---|---:|---:|---:|---:|
| CRASH | 0,65 | **65** | 75 | **tidak mungkin** |
| BEAR | 0,85 | 85 | 75 | raw ≥ 88,2 |
| RISK_OFF | 0,75 | 75 | 75 | raw ≥ 100,0 |
| NORMAL | 1,00 | 100 | 75 | raw ≥ 75 |

Diverifikasi pada data live: 2026-10-16 dan 2026-10-19 menghasilkan `max_possible = 65 < threshold = 75` → **nol sinyal**. Ini konsisten dengan log scanner `Sinyal BUY Lolos AI: 0` dan tabel `signals` yang kosong sejak 2026-10-09.

**Severity: Critical.** Ini adalah penyebab langsung K1.

#### B.4.4 HIGH — Divergensi window 45 hari vs full history

API `_evaluate_market_state` mengevaluasi state pada window 45 hari, sedangkan scanner mengevaluasi pada seluruh histori. Hasil replay:

| Window | Ketidakcocokan vs full history |
|---:|---:|
| 45 hari | **73,3%** (33/45 hari) |
| 60 hari | 80,0% |
| 90 hari | 16,7% |
| 120 hari | 20,8% |
| 250 hari | 0,0% |

Artinya: **panel "Foreign Exodus" di API dan keputusan scanner dapat menyatakan regime berbeda pada hari yang sama** selama 3 dari 4 hari. Ini bukan sekadar kosmetik — pengguna melihat state yang tidak dipakai oleh mesin sinyal.

**Severity: High.**

#### B.4.5 MEDIUM — Dokumen vs kode tidak sinkron

| Parameter | Docstring | Kode | Selisih |
|---|---|---|---|
| WARNING 5D | −3,0 T | **−2,00e12** | 1,0 T (50% lebih longgar) |
| Komentar inline `:186` | −3,0 T | — | kontradiksi internal |

Dampak empiris pada 1.031 sesi:

| Aturan | Frekuensi |
|---|---:|
| 1D ≤ −2,5 T | 0,68% |
| 3D ≤ −3,0 T | 2,13% |
| 5D ≤ −2,0 T (kode) | **7,66%** |
| 5D ≤ −3,0 T (dokumen) | 5,04% |

Kode memicu WARNING **52% lebih sering** daripada yang didokumentasikan. Selain itu, kejadian 1D ≤ −2,5 T hanya 0,68% (≈7 hari dalam 4 tahun diminta jadi pemicu utama) — pemicu ini lebih tepat disebut *tail event detector*, bukan indikator operasional.

**Severity: Medium** (dampak sinyal), **High** (kredibilitas dokumentasi).

#### B.4.6 HIGH — Dua sumber foreign flow saling bertentangan

Perbandingan `prices` (foreign_buy − foreign_sell) vs `broker_flow.foreign_net_broker`, 97 sesi sejak 2026-06-01:

| Metrik | Nilai |
|---|---|
| Korelasi | 0,7932 |
| Rata-rata selisih absolut | 0,397 T/hari |
| Total `prices` | **−51,35 T** |
| Total `broker_flow` | **−33,46 T** (65,2% dari `prices`) |
| **Pembalikan tanda** | **15 sesi** |

Contoh paling berbahaya: **2026-10-16** — `prices` = **−3,408 T** (memicu CRASH), `broker_flow` = **−1,288 T** (tidak memicu). State machine memakai sumber yang berbeda dari yang ditampilkan di UI, sehingga keputusan CRASH bergantung pada pilihan tabel, bukan pada fenomena pasar.

**Severity: High.**

---

### B.5 Sector Rotation / RRG

**Snapshot live 2026-10-19 (11 sektor):**

| Kuadran | Jumlah |
|---|---:|
| Leading | 4 |
| Lagging | 5 |
| Weakening | 2 |
| Improving | **0** |

| Sektor | Kuadran | Foreign state | RS-Ratio | RS-Mom | Ret-20d | Foreign 20d |
|---|---|---|---:|---:|---:|---:|
| IDXPROPERT | Leading | NORMAL | 105,66 | 104,50 | −14,83% | −0,14 T |
| IDXTECHNO | Leading | NORMAL | 105,32 | 106,98 | −24,75% | −1,18 T |
| IDXFINANCE | **Leading** | **SECTOR EXODUS** | 105,31 | 102,70 | −14,65% | **−4,94 T** |
| IDXNONCYC | Leading | NORMAL | 102,97 | 101,29 | −16,09% | −0,17 T |
| IDXHEALTH | Weakening | NORMAL | 101,93 | 99,39 | −16,05% | −0,02 T |
| IDXTRANS | Weakening | NORMAL | 101,69 | 98,75 | −18,01% | −0,01 T |
| IDXINDUST | Lagging | NORMAL | 97,61 | 99,13 | −23,93% | −0,05 T |
| IDXCYCLIC | Lagging | NORMAL | 97,47 | 98,05 | −23,73% | −0,37 T |
| IDXBASIC | Lagging | NORMAL | 97,23 | 98,59 | −23,36% | −0,78 T |
| IDXENERGY | Lagging | NORMAL | 97,12 | 96,66 | −21,25% | −1,28 T |
| IDXINFRA | Lagging | SECTOR EXODUS | 95,48 | 97,62 | −26,69% | −1,77 T |

**Temuan 1 (Medium) — Kuadran murni relatif, menyesatkan saat pasar turun serempak.**
Seluruh 11 sektor turun 14,65%–26,69% dalam 20 hari, tetapi 4 sektor dilabeli **"Leading"**. Dalam RRG, "Leading" berarti *outperform relatif*, bukan *naik*. UI tidak membedakan keduanya, sehingga pengguna membaca "Leading" sebagai sinyal bullish pada pasar yang sedang jatuh >20%.

**Temuan 2 (Medium) — Kontradiksi internal antar-panel.**
`IDXFINANCE` berstatus **Leading** (RS-Ratio 105,31, tertinggi ke-3) sekaligus **SECTOR EXODUS** dengan outflow 20 hari **−4,94 T** (terbesar). Dua panel di halaman yang sama memberi rekomendasi berlawanan. Tidak ada aturan presedensi yang terdokumentasi.

**Yang sudah benar:** perhitungan RS memakai `rolling(14, min_periods=3)` dan momentum 5-hari dihaluskan 3 — konsisten secara internal; `min_periods=3` hanya memengaruhi warm-up. Range RS-Ratio 95,5–105,7 masih wajar untuk normalisasi 100.

**Temuan 3 (Low, laten):** `SECTOR_INDEX_MAP` memakai pencocokan substring yang *order-fragile*. Disimulasikan terhadap 11 nama sektor di DB: **saat ini benar semua**, tetapi penambahan sektor baru (mis. "Keuangan Syariah") berpotensi salah map.

---

### B.6 Scoring Engine

**Struktur (terverifikasi):**

```python
raw_composite = (
    ts  * 0.30 +   # Technical
    sm  * 0.35 +   # Smart Money
    sec * 0.15 +   # Sector
    vcp * 0.10 +   # VCP
    rs  * 0.10     # Relative Strength
)                                                    # total = 1.00 ✅
raw = clip(round(raw_composite + phase_bonus + big_cap_bonus
                 - fund_penalty - gate_penalty), 0, 100)
```

**Temuan 1 (High) — `vcp_s` memetakan `NONE → 0`, bukan 50.**

```python
vcp_s = {"A": 100, "B": 75, "C": 55}.get(grade, 0)   # NONE → 0
```

Karena 99,6% universe ber-grade `NONE`, komponen berbobot 10% itu **selalu nol** untuk hampir semua saham. Ini bukan "netral"; ini penalti −5 poin seragam yang menyusutkan seluruh skor.

**Temuan 2 (High) — `phase_bonus` seluruhnya negatif.**

| Fase | Bonus | Porsi universe |
|---|---:|---:|
| UNKNOWN | −5 | 54,8% |
| A | −30 | 26,6% |
| B/C/D/E | 0 atau positif | 18,6% |

Tidak ada satu pun fase yang memberi bonus positif signifikan, padahal tujuan Wyckoff adalah **menemukan akumulasi**. Kombinasi "A = downtrend" (B.2) + bonus −30 berarti 26,6% universe mendapat hukuman setara 10 poin composite.

**Temuan 3 (High) — Erosi skor terukur pada 2026-10-19:**

| Komponen | Rata-rata | Bobot | Kontribusi |
|---|---:|---:|---:|
| `ts` | 49,6 | 0,30 | 14,88 |
| `sm` | 54,8 | 0,35 | 19,18 |
| `sec` | 18,9 | 0,15 | 2,84 |
| `vcp` | **0,0** | 0,10 | **0,00** |
| `rs` | — | 0,10 | — |
| **Subtotal terukur** | | | **36,9** |
| Jika VCP & RS netral (50) | | | 46,9 |
| **Skor final aktual** | | | **16,7** |

**Rasio erosi = 16,7 / 36,9 = 0,454.** Lebih dari separuh skor hilang sebelum sampai ke pengguna, terutama karena VCP=0, `phase_bonus`, dan penalti gate.

**Temuan 4 (Low) — `sec` rata-rata 18,9** menunjukkan komponen sektor hampir selalu bearish, konsisten dengan 9/11 sektor berstatus NORMAL tetapi seluruhnya turun >14% dalam 20 hari.

**Yang sudah benar:** bobot berjumlah 1,00; guardrail big-cap `ts >= 55` mencegah bluechip downtrend mendapat bonus likuiditas; clipping 0–100 diterapkan setelah semua bonus/penalti.

---

### B.7 Kelly Criterion

**Formula (terverifikasi benar):**

```python
b = exp_upside / exp_downside
kelly = (p * b - q) / b            # ≡ (p·b − q)/b  ✅
kelly *= 0.5                        # half-Kelly ✅
kelly = min(kelly, 0.25)            # cap ✅
```

Guardrail pembagian nol: `b >= 0.5` dan `exp_downside >= 1.0` — benar.

**Temuan (Medium) — dua dari tiga guardrail likuiditas adalah dead code.**

```python
spread   = r.get("spread", 0)      # tidak pernah di-set
turnover = r.get("turnover", 0)    # yang di-set adalah "turnover_today"
```

`storage`/`scanner` menyimpan kunci `turnover_today`, bukan `turnover`. Akibatnya:

- Guardrail spread → selalu 0 → tidak pernah aktif.
- Guardrail turnover → selalu 0 → tidak pernah aktif.
- Hanya guardrail ketiga yang berfungsi.

Saham dengan likuiditas rendah tetap bisa mendapat alokasi penuh 25% selama guardrail ketiga lolos. **Severity: Medium** (bukan bug formula, tetapi kontrol risiko yang diklaim ada ternyata tidak berjalan).

---

## C. TEMUAN PERFORMA

### C.1 Profil Query SQL (`EXPLAIN ANALYZE, BUFFERS`)

| # | Query | Waktu | Plan | Temuan |
|---|---|---:|---|---|
| 1 | `get_macro_exodus_regime()` — full history | **449–490 ms** | Parallel Seq Scan 928.719 baris + **14 MB external merge sort spill** | Tidak ada predikat tanggal |
| 2 | `/foreign-exodus` `q_macro` (CTE 45 hari) | **226–284 ms** | Seq Scan seluruh `prices` | Predikat tidak sargable |
| 3 | `q_culprits` | 65–83 ms | — | Wajar |
| 4 | `q_brokers` | 95 ms | — | Wajar |
| 5 | `query_ff_and_top` (sector summary) | 22–43 ms | — | ✅ |
| 6 | `q_sector_flow` | 5 ms | — | ✅ |
| 7 | `idx_index_summary` 75 hari | 0,67 ms | Index Scan | ✅ |

**Rewrite yang diuji untuk query #2:**

| Varian | Waktu | Perbaikan |
|---|---:|---:|
| Asli (CTE) | 226–284 ms | — |
| ALT-B: `date >= MAX(date) - INTERVAL '65 days'` | **60 ms** | 3,8–4,7× |
| ALT-C: `date = ANY(ARRAY[...])` | **54 ms** | 4,2–5,3× |

Catatan: query #1 masih akan menyentuh seluruh histori karena sifatnya (perlu baseline exodus), tetapi dapat dipangkas ke window 250 sesi + materialized daily aggregate.

### C.2 Audit Indeks (77 indeks)

**Redundan — prefix dari indeks lain:**

| Indeks | Ukuran | Alasan |
|---|---:|---|
| `idx_prices_ticker` | 6,6 MB | Prefix dari `idx_prices_ticker_date` |
| `idx_prices_date` | 6,6 MB | Prefix dari `prices_pkey` |
| `idx_broker_activity_ticker` | **13 MB** | Prefix dari `idx_broker_activity_ticker_date` |
| `idx_broker_flow_ticker` | 816 kB | Prefix dari `idx_broker_flow_ticker_date` |

Total dapat dihapus: **±27 MB** + biaya maintenance write pada 1,9 juta baris `broker_activity`.

**Tidak terpakai (`idx_scan`):**

| Indeks | Scan |
|---|---:|
| `idx_signal_outcomes_ticker` | **0** |
| `idx_tickers_board` | **0** |
| `idx_signal_outcomes_status` | 2 |

**Temuan tambahan:** sebelum audit, `last_analyze` = NULL dan `n_live_tup` = 0 untuk tabel utama — **statistik planner tidak pernah dikumpulkan**. Ini menjelaskan kenapa planner memilih seq scan pada query yang seharusnya index-only. `db_daily_audit.py --vacuum` menjalankan VACUUM tetapi tidak konsisten melakukan ANALYZE pada semua tabel.

### C.3 Caching

**Arsitektur:** dua lapis — L1 `TTLCache` in-process (OrderedDict + Lock) dan L2 Redis (`ttl:*`).

**Temuan 1 (High) — Endpoint terberat tidak ter-cache sama sekali.**

| Endpoint | Waktu dingin | Cache |
|---|---:|---|
| `/api/bandar/stocks/{t}/metrics` | — | **tidak ada decorator** |
| `/api/bandar/detail/{t}` | **9,6–14,0 dtk** | manual `detail_cache` TTL 300 |
| `/api/bandar/causality/{t}` | **18,5–24,6 dtk** | tidak ada |

Cache warm-up pipeline mencatat **12 rute >9,5 detik**; delapan terberat:

| Rute | Waktu |
|---|---:|
| `/api/bandar/causality/MDKA` | **24.613 ms** |
| `/api/bandar/causality/TLKM` | 18.516 ms |
| `/api/bandar/detail/GOTO` | 13.956 ms |
| `/api/bandar/detail/BMRI` | 13.492 ms |
| `/api/bandar/detail/TLKM` | 13.270 ms |
| `/api/bandar/validation-v2/BBRI` | 12.629 ms |
| `/api/bandar/detail/BRPT` | 11.295 ms |
| `/api/bandar/detail/BBRI` | 11.050 ms |

Warm-up 68 rute memakan **103,19 detik**, dengan **8 rute gagal**. Penyebab: `/metrics` dan `/causality` memanggil `read_prices`, `read_broker_flow`, `read_broker_activity`, `broker_alpha_scan` (yang membaca ulang prices), dan `causality_foreign_vs_price` secara berurutan — semuanya tanpa cache.

**Temuan 2 (High) — Invalidasi tidak konsisten antar-lapis.**

- Endpoint `/api/*/refresh` menghapus Redis + cache tertentu, tetapi **tidak menyentuh L1** pada instance lain (multi-worker) dan tidak menyentuh `detail_cache`/`summary_cache` di `bandarmology_service.py`.
- `run_daily.sh` step 7 menjalankan `redis-cli flushdb` — menghapus **seluruh database Redis**, bukan hanya namespace aplikasi. Jika Redis dipakai komponen lain (session, rate limit), semuanya ikut terhapus.
- Setelah `flushdb`, L1 in-process **tetap menyimpan data lama hingga TTL habis** (hingga 3600 detik). Ini menghasilkan campuran data lama/baru antar-request.

**Temuan 3 (Medium) — TTL tidak seragam tanpa alasan terdokumentasi:** 300 s, 1800 s, 3600 s, 7200 s tersebar tanpa kebijakan freshness per jenis data.

### C.4 Latensi API (live, `127.0.0.1:8001`)

| Endpoint | Dingin | Hangat | Catatan |
|---|---:|---:|---|
| `/api/forensic/foreign-exodus?days=90` | 243 ms | **7 ms** | 35× speedup cache |
| `/api/foreign-flow/sectors/summary` | 905 ms* | 10 ms | *setelah cache purge |
| `/api/foreign-flow/sectors/history` | 106 ms | 5,6 ms | — |
| `/api/foreign-flow/BBCA` | 71 ms | 22 ms | — |
| `/api/bandar/detail/{t}` | 9,6–14,0 s | — | **P1** |
| `/api/bandar/causality/{t}` | 18,5–24,6 s | — | **P1** |

### C.5 Frontend Bundle

| Metrik | Nilai |
|---|---|
| Total `.next/static` | **3,1 MB** |
| Chunk terbesar | **1,2 MB** (`2xv-0hcnom_rv.js` — echarts) |
| Chunk kedua | **400 kB** (`3npwwl_pwqlc9.js` — recharts) |
| Chunk framework | 224 kB |
| Root main files | 5 chunk |

**Temuan (Medium) — dua library charting sekaligus.**

| Library | Ukuran | Dipakai di |
|---|---:|---|
| ECharts (`echarts` 6.1.0 + `echarts-for-react` 3.0.6) | ±1,2 MB | `VARChart`, `HMMChart`, `BrokerNetworkGraph`, `BrokerHeatmap`, `OwnershipNetworkGraph` |
| Recharts 3.10.1 | ±400 kB | `[ticker]/page.tsx`, `SectorRotationDashboard`, `ValidationTab`, `BrokerFlowTab`, `ForeignExodusRadar` |

Hanya `OwnershipNetworkGraph` yang memakai `dynamic(..., { ssr: false })`. Empat komponen ECharts lain diimpor **statis**, sehingga 1,2 MB masuk ke bundle route — bukan lazy.

**Rekomendasi ringkas:** pilih satu library (ECharts untuk heatmap/network/graph, Recharts untuk time-series sederhana), atau pertahankan keduanya tetapi wajib `dynamic()` untuk semua komponen ECharts. Potensi penghematan: **0,4–1,2 MB** pada first load.

**Catatan positif:** Next.js 16.3.3 + Turbopack, React 19.2, SWR + Zustand — stack modern dan tidak ada dependency usang yang mencolok.

### C.6 Pipeline Cron

**Durasi terukur (2026-10-14, run sukses terakhir yang lengkap):**

| Tahap | Durasi |
|---|---:|
| [1/7] Backfill | **14 m 49 s** |
| [2/7] DB audit | 9 s |
| [3/7] Auditor | 6 s |
| [4/7] ETL Foreign Flow | **23 m 26 s** |
| [5/7] Scanner | 52 s |
| [6/7] Backup | 2 m 15 s |
| [7/7] Cache purge + warm | 103 s |
| **Total** | **41 m 37 s** |

**Temuan 1 (Critical) — Kegagalan berulang dan tidak terdeteksi.**

| Tanggal | Hasil |
|---|---|
| 2026-10-13 | Sukses |
| 2026-10-14 | Sukses (41 m 37 s) |
| 2026-10-15 | **GAGAL** — backfill exit 1 |
| 2026-10-16 | **GAGAL 2×** — backfill exit 1 (15:29 UTC, 22:35 WIB) |
| 2026-10-16 | Sukses (run ketiga, 22:41 → 23:28) |
| 2026-10-19 | **GAGAL** — ETL `connection refused` ke PostgreSQL 5432; pipeline berhenti, tidak ada baris "SELESAI" |

Pada 2026-10-19, ETL gagal karena **database tidak dapat diakses**, tetapi skrip memperlakukan kegagalan ETL sebagai **peringatan non-fatal** (`⚠️ ... melanjutkan ke tahap berikutnya`). Hanya backfill dan scanner yang bersifat fatal. Artinya database mati dapat menghasilkan pipeline yang "sukses" dengan data analitik basi.

**Temuan 2 (High) — Logika dead-man's switch tidak konsisten.** `trigger_failure_alert` dipanggil untuk ETL yang gagal, tetapi pipeline tetap lanjut; alert dikirim untuk kondisi yang oleh skrip sendiri dianggap tidak fatal.

**Temuan 3 (Medium) — Dua run dapat tumpang tindih.** Pada 2026-10-19 terdapat run manual 17:49–18:42 dan run cron 22:00 yang menulis ke file log yang sama. Tidak ada file lock. Dua proses scanner/backfill bersamaan akan berebut koneksi DB dan menulis `signals` duplikat.

**Temuan 4 (Low) — Log ganda.** Log scanner menampilkan baris identik dua kali (mis. "Loaded successfully..."), indikasi handler logging terpasang ganda.

---

## D. TEMUAN ML

### D.1 Kualitas Data

| Temuan | Bukti | Severity |
|---|---|---|
| **`foreign_buy`, `foreign_sell`, `value` NULL pada 879/1.031 sesi** | 2022-07-01 → 2025-12-31 + Apr & Mei 2026 kosong; hanya 152 sesi (Jan–Mar, Jun–Okt 2026) berisi | **Critical** |
| Klaim "kalibrasi 1.031 hari bursa" tidak valid | Docstring vs cakupan data aktual | **High** |
| `broker_flow` hanya 830–870 ticker/hari | Bukan 962 ticker universe | Medium |
| Apr–Mei 2026 hanya **10 ticker/hari** | Gap besar tepat di periode yang dipakai kalibrasi | High |
| `broker_activity` baru mulai 2026-03 | Tidak ada histori untuk backtest multi-tahun | Medium |
| `idx_index_summary` hanya **152 hari**, 45 kode indeks | `get_market_regime` mengklaim drawdown 252 hari → efektif 152 hari | Medium |
| `analytics_daily_signals` hanya 2026-09-19 → 10-19 | 9.196 baris, 1 bulan | Medium |
| **19 tanggal bursa hilang** (Sen–Jum, 2026-01-01 → kini) | Termasuk 2026-03-18/19/20/23/24, 2026-04-03, 2026-05-14/15/27/28, 2026-06-01, 2026-08-17/25 | High |
| Tabel mati | `daily_prices`, `broker_transactions`, `broker_flow_metrics`, `prices_archive`, `broker_flow_archive` — 0 baris | Low |

**Dampak langsung:** seluruh ambang state machine (B.4) diturunkan dari 152 sesi yang memiliki foreign flow, bukan 1.031. Distribusi "P1/P3" yang diklaim tidak punya basis statistik yang memadai.

### D.2 Feature Engineering

| Temuan | Detail | Severity |
|---|---|---|
| **16 dari 31 fitur ≥95% konstan** | 11 fitur **selalu** bernilai default | **High** |
| 15 fitur importance = 0,0 | `vr`, `atr_pct`, `obv_up`, `wyckoff_phase_ord`, `wyckoff_conf`, `vcp_score`, `phase_bonus`, `foreign_zscore`, `foreign_hhi`, `hmm_acc_prob`, `hmm_dist_prob`, `persistence_5d`, `sec_score`, `rs_score`, `regime_mult`, `composite_score`, `gate_penalty`, `fund_penalty` | **High** |
| `_feature_columns` dimuat tetapi **tidak divalidasi** | Tidak ada pengecekan schema/urutan terhadap vektor inferensi | **High** |
| Ordinal map terduplikasi | `export_ml_dataset.py:133-134` vs `scanner.py:158-159` | Medium |
| Fitur turunan skor dimasukkan sebagai fitur | `composite_score`, `regime_mult`, `gate_penalty` → model belajar meniru skor, bukan belajar dari pasar | **High** (target leakage konseptual) |

Model dengan 31 fitur tetapi 15 di antaranya nol-importance pada dasarnya adalah model 16 fitur dengan noise.

### D.3 Purged Cross-Validation

| Temuan | Detail | Severity |
|---|---|---|
| **Dataset hanya 16 sesi**, horizon label 15–30 sesi | **100% label-window overlap di setiap fold** | **Critical** |
| Purge memakai **hari kalender**, label memakai **hari bursa** | `days_held` ≠ hari kalender | **High** |
| Embargo = 6 sampel ≈ **0,13 sesi** | Tidak cukup memisahkan label yang tumpang tindih | **High** |
| Tiga horizon hidup bersamaan | Classifier adaptif 15/20/30, regressor fixed-20, purge `days_held` | High |

Konsekuensi: **seluruh metrik CV tidak dapat dipercaya sebagai estimasi out-of-sample.** Angka ROC-AUC 0,4388 pun kemungkinan *optimistis*, bukan pesimistis.

### D.4 Training

| Temuan | Detail | Severity |
|---|---|---|
| Threshold 0,48 dituning pada probabilitas **in-sample belum terkalibrasi**, lalu diterapkan pada probabilitas **terkalibrasi** | Hanya 4/525 baris mencapai ≥0,48 | **High** |
| Kalibrasi diterapkan setelah pemilihan threshold | Urutan pipeline salah | High |
| `scale_pos_weight` 6,29 pada 525 sampel | Kelas minoritas ±81 sampel | Medium |
| Tidak ada baseline naive | Tidak ada perbandingan "selalu BUY" / "acak" | Medium |

### D.5 Model Produksi

**v2.0 (aktif, `models/`, dibuat 2026-10-19 20:20):**

| Metrik | Nilai | Pembanding | Verdict |
|---|---:|---|---|
| Sampel | 525 | — | — |
| Fitur | 31 | — | — |
| ROC-AUC | **0,4388** | 0,50 (acak) | ❌ lebih buruk dari acak |
| PR-AUC | **0,1265** | 0,1438 (base rate) | ❌ lebih buruk dari baseline |
| Brier | **0,1541** | 0,1231 (prediksi konstan) | ❌ lebih buruk |
| Win-rate @ threshold | **5,0%** | 13,7% (base) | ❌ 2,7× lebih buruk |
| Threshold | 0,48 | — | — |

**v1.5 (backup, `models_backup_v1.5/`, dibuat 2026-10-12):**

| Metrik | Nilai |
|---|---:|
| Sampel | 417 |
| Fitur | 28 |
| ROC-AUC | 0,4904 |
| PR-AUC | 0,237 |
| Win-rate @ optimal | 28,57% |

**Temuan (Critical):** v2.0 **dipromosikan menggantikan v1.5 meskipun seluruh metrik lebih buruk**. Tidak ada acceptance gate yang membandingkan model baru dengan model aktif; file ditimpa di tempat (`models/*.joblib` mtime 2026-10-19 20:20).

### D.6 Inference & Gate

| Temuan | Detail | Severity |
|---|---|---|
| **`ml_win_prob` fallback ke `composite_score`** | `storage.py:887-893`: `min(99, max(1, composite_score))` ketika `ai_prob_win_pct is None` | **Critical** |
| Skala polusi | **5.574/9.196 (61%)** baris `ml_win_prob == composite_score`; 5.574 baris `ai_prob_win` NULL | **Critical** |
| Polusi menyeluruh | 2026-10-08 & 10-09: **semua** baris tercemar | Critical |
| `ml_label` diturunkan dari probabilitas palsu | WIN ≥50 / HOLD ≥35 / LOSS | High |
| **AI gate sebagai hard veto** | `MEDC` skor 73 ditolak karena P(WIN)=14,4% | **High** |
| `/api/signal/daily` mengembalikan semua `score > 0` | Termasuk skor 16, diberi label "Top AI Signals" | High |
| `/api/signal/daily` membagi `ml_win_prob` dengan 100 jika >1 | Skor 77 tampil sebagai "77% win probability" | High |

Kombinasi ini menghasilkan UI yang menampilkan **angka probabilitas yang bukan probabilitas**, dari model yang **lebih buruk dari acak**, yang **memveto sinyal**.

### D.7 Monitoring

| Temuan | Detail | Severity |
|---|---|---|
| `check_concept_drift()` menghitung rata-rata kolom tercemar | Log: "Prediksi 42,9% vs Realisasi 12,6%, Gap +30,3%" → drift palsu | **High** |
| `ai_signal_audit` **0 baris, tanpa writer** | Tabel ada, tidak pernah diisi | Medium |
| Tidak ada monitoring distribusi fitur | 16 fitur konstan tidak pernah dilaporkan | High |
| Tidak ada monitoring kalibrasi | Brier/ECE tidak dilacak per waktu | Medium |
| Tidak ada alert performa model | Model worse-than-random berjalan 8 hari tanpa alarm | **Critical** |

### D.8 Retraining

| Temuan | Detail | Severity |
|---|---|---|
| **`auto_retrain.py` memanggil CLI yang tidak valid** | `train_models.py --model-type all --calibrate --export` → **argparse exit 2**; retraining selalu gagal | **Critical** |
| Tidak ada acceptance gate | Model baru langsung menimpa | Critical |
| Tidak ada rollback otomatis | Backup manual `models_backup_v1.5` | High |
| Cron mingguan Minggu 02:00 | Selalu gagal, tidak ada alert sukses/gagal yang terlihat | High |
| Retraining manual 2026-10-19 20:20 | Menghasilkan model worse-than-random, langsung aktif | Critical |

---

## E. PRIORITIZED ACTION PLAN

| # | Prioritas | Masalah | Komponen | Usaha | Dampak | Risiko jika tidak diperbaiki |
|---|---|---|---|---|---|---|
| 1 | **P0** | Multiplier regime (0,65) < threshold (75) → nol sinyal di CRASH | `scanner.py` scoring | 1 h | Sinyal kembali muncul | Aplikasi tidak pernah memberi sinyal saat pasar krisis |
| 2 | **P0** | `CONFIRMED_BOTTOM` mustahil (5% × 80 T > inflow maksimum 3,35 T) | State machine | 2 d | Jalur pemulihan hidup | Radar permanen merah, kredibilitas hilang |
| 3 | **P0** | `CRASH` terkunci 151 sesi | State machine | 2 d | Exit CRASH berfungsi | Regime salah 7 bulan |
| 4 | **P0** | `ml_win_prob = composite_score` fallback | `storage.py:887` | 0,5 d | Angka probabilitas jujur | 61% UI menampilkan probabilitas palsu |
| 5 | **P0** | Model v2.0 worse-than-random + hard veto | `train_models.py` | 2 d | Rollback ke v1.5 + gate | Sinyal bagus ditolak |
| 6 | **P0** | Training-serving skew 91,5% | Dataset + threshold | 3 d | Model belajar populasi yang benar | Model tidak pernah relevan |
| 7 | **P0** | Foreign flow NULL 879/1.031 sesi | ETL backfill | 3 d | Kalibrasi valid | Semua ambang tanpa basis |
| 8 | **P0** | `auto_retrain` CLI exit 2 + tanpa gate/rollback | `auto_retrain.py` | 1 d | Retraining berfungsi | Model tidak pernah diperbarui dengan benar |
| 9 | P1 | MFI bug (naik monoton → 50, bukan 100) | `scanner.py:729` | 0,5 d | Penalti overbought aktif | Momentum ekstrem over-score +14,5 |
| 10 | P1 | Divergensi window 45 hari (73,3%) | `forensic.py` | 1 d | UI = mesin | Pengguna melihat regime berbeda |
| 11 | P1 | Dua sumber foreign flow (15 sign flip) | ETL | 2 d | Satu sumber kebenaran | Keputusan CRASH tidak stabil |
| 12 | P1 | VCP `NONE → 0` + ambang terlalu ketat | `scanner.py:802` | 2 d | 10% bobot hidup | Skor erosi 45% |
| 13 | P1 | `phase_bonus` seluruhnya negatif | `scanner.py` | 1 d | Wyckoff bermakna | 54,8% universe dihukum |
| 14 | P1 | Purged CV bocor 100% | `purged_cv.py` | 2 d | Metrik bisa dipercaya | Semua evaluasi model invalid |
| 15 | P1 | `/detail` 9,6–14 s, `/causality` 18,5–24,6 s | Backend | 3 d | Latensi <1 s | UX rusak, warm-up 103 s |
| 16 | P1 | Pipeline gagal 3/4 hari; ETL non-fatal | `run_daily.sh` | 1 d | Pipeline andal | Data basi tanpa alarm |
| 17 | P1 | `q_macro` 226–284 ms (seq scan 928 k baris) | SQL | 1 d | 54–60 ms (4–5×) | Beban DB tinggi |
| 18 | P1 | `/api/signal/daily` salah label & skala | `signal.py` | 0,5 d | UI benar | Skor 16 tampil sebagai "Top AI" |
| 19 | P1 | Cache L1/L2 tidak konsisten; `flushdb` global | `core/cache.py` | 2 d | Invalidasi benar | Data lama setelah pipeline |
| 20 | P2 | Indeks redundan 27 MB + 3 indeks 0 scan | DB | 0,5 d | Write lebih cepat | Maintenance overhead |
| 21 | P2 | Statistik planner tidak pernah dikumpulkan | `db_daily_audit.py` | 0,5 d | Plan stabil | Planner salah pilih |
| 22 | P2 | Dua library charting (1,6 MB) | Frontend | 2 d | −0,4–1,2 MB | First load lambat |
| 23 | P2 | Kelly guardrail `spread`/`turnover` dead code | `scanner.py` | 0,5 d | Kontrol risiko aktif | Alokasi terlalu besar di saham tipis |
| 24 | P2 | `idx_index_summary` 152 hari vs klaim 252 | Dokumentasi/kode | 0,5 d | Ekspektasi benar | Drawdown under-estimate |
| 25 | P2 | VCP `ma200 = ma150` double-count | `scanner.py:802` | 0,5 d | Skor benar untuk IPO | Bug laten |
| 26 | P2 | Ordinal map terduplikasi | Export + scanner | 0,5 d | Single source | Drift diam-diam |
| 27 | P2 | `ai_signal_audit` kosong | Backend | 1 d | Audit trail | Tidak ada forensik model |
| 28 | P2 | Log handler ganda | `scanner.py` | 0,2 d | Log bersih | Diagnosis sulit |
| 29 | P2 | `SECTOR_INDEX_MAP` substring order-fragile | `foreign_flow.py` | 0,5 d | Aman saat sektor baru | Salah map laten |

---

## F. REKOMENDASI ARSITEKTUR

### F.1 Jangka Pendek (1–2 minggu) — *stop the bleeding*

1. **Pisahkan `regime_multiplier` dari threshold.** Terapkan multiplier sebagai penalti pada *ranking*, bukan pada skor yang dibandingkan dengan threshold absolut. Alternatif: threshold adaptif `75 × multiplier`. Tanpa ini, CRASH = nol sinyal secara permanen.
2. **Ganti syarat pemulihan state machine** dari persentase exodus absolut ke **persentase relatif terhadap inflow maksimum historis** (mis. ≥60% dari inflow 5-hari terbaik) atau **z-score terhadap distribusi inflow**. Tambahkan unit test yang memverifikasi `CONFIRMED_BOTTOM` dapat tercapai dari data sintetis.
3. **Hapus fallback `ml_win_prob = composite_score`.** Jika model tidak menghasilkan probabilitas, set `NULL` dan tampilkan "N/A". Jangan pernah mensubstitusi skor.
4. **Rollback model ke v1.5** dan ubah AI gate dari *hard veto* menjadi *soft penalty* sampai model punya ROC-AUC > 0,55 pada data out-of-sample.
5. **Perbaiki `auto_retrain.py`** agar memanggil signature argparse yang benar; tambahkan acceptance gate (ROC-AUC, PR-AUC, Brier vs model aktif) dan rollback otomatis.
6. **Perbaiki MFI** (`np.where(neg == 0, 100, ...)` untuk kasus tanpa hari turun) dan tambahkan unit test untuk seri monoton naik/turun/flat.
7. **Satu sumber kebenaran foreign flow.** Pilih `broker_flow` (per-broker, dapat direkonsiliasi) atau `prices` (per-emiten), lalu dokumentasikan. Jangan biarkan dua panel memakai sumber berbeda.

### F.2 Jangka Menengah (1–3 bulan) — *make it trustworthy*

8. **Bangun ulang dataset ML** dengan horizon tunggal (20 hari bursa), purge berbasis **hari bursa**, embargo ≥ horizon, dan minimal 60 sesi lintas-regime. Target: ≥2.000 sampel dengan label valid.
9. **Hapus fitur turunan skor** (`composite_score`, `regime_mult`, `gate_penalty`, `phase_bonus`) dari feature set. Ganti dengan fitur pasar murni. Target: ≤20 fitur, tidak ada yang konstan >90%.
10. **Bangun feature store** (tabel `ml_features` dengan `(ticker, date)` sebagai PK) sehingga training dan inference membaca **baris yang sama**. Ini menghilangkan training–serving skew secara struktural.
11. **Pindahkan query berat ke materialized view** yang di-refresh di akhir pipeline: `mv_market_flow_daily`, `mv_sector_flow_daily`, `mv_foreign_exodus_state`. Endpoint membaca MV, bukan `prices` 928 k baris.
12. **Satukan lapisan cache.** Satu decorator dengan namespace + versi; invalidasi berbasis **generation counter** (naikkan versi → semua L1/L2 otomatis miss), bukan `flushdb`.
13. **Pisahkan worker berat.** `/bandar/detail` dan `/causality` (10–25 s) dipindahkan ke job queue dengan hasil di-cache; endpoint mengembalikan `202 + job_id` atau hasil cache. Jangan blocking request.
14. **Tambahkan observability**: latency per endpoint (p50/p95/p99), durasi per tahap pipeline, freshness `MAX(date)` per tabel, alert jika >1 sesi bursa tertinggal.

### F.3 Jangka Panjang (3–12 bulan) — *make it defensible*

15. **Pisahkan "market regime" menjadi layer eksplisit** dengan tiga output independen: (a) risk-on/off, (b) fase likuiditas asing, (c) fase harga. Saat ini ketiganya dilebur menjadi satu state machine yang secara struktural tidak dapat menyatakan pemulihan.
16. **Ganti scoring aditif dengan model terkalibrasi.** Skor aditif dengan bobot manual sulit diaudit dan rentan dead weight (VCP 0%). Latih model ranking (LambdaMART / logistic terkalibrasi) dengan fitur yang sama, lalu gunakan skor aditif hanya sebagai *explainability layer*.
17. **Bangun backtest yang jujur**: walk-forward, biaya transaksi (komisi + slippage + tick size IDX), survivorship-bias-free universe, dan benchmark IHSG. Tanpa ini, tidak ada klaim performa yang bisa dipertahankan.
18. **Kontrak data formal**: skema tabel + unit (lembar vs Rupiah vs lot), constraint `NOT NULL` pada kolom kritis, dan data-quality checks yang gagal keras di pipeline (bukan warning).
19. **Versioning model end-to-end**: registry (MLflow atau tabel `model_registry`), signature fitur, metrik per versi, dan kemampuan rollback satu perintah.
20. **Pisahkan environment** (dev/staging/prod) dan hentikan praktik menimpa `models/` langsung dari cron produksi.

---

## G. DOKUMENTASI YANG PERLU DIPERBARUI

| # | Lokasi | Klaim saat ini | Kenyataan | Tindakan |
|---|---|---|---|---|
| 1 | `scanner.py` docstring `get_macro_exodus_regime` | WARNING 5D = −3,0 T | Kode memakai −2,0 T | Samakan angka; tambahkan tabel ambang |
| 2 | `scanner.py:186` komentar inline | −3,0 T | −2,0 T | Hapus/duplikasi komentar |
| 3 | Docstring kalibrasi | "kalibrasi atas 1.031 hari bursa" | Hanya **152 sesi** punya foreign flow | Tulis ulang dengan cakupan aktual |
| 4 | Dokumen ML / README | "XGBoost" / `train_xgboost.py` | `train_models.py` + `HistGradientBoostingClassifier`; xgboost tidak terpasang | Perbaiki nama file & algoritma |
| 5 | `get_market_regime` | Drawdown 252 hari | `idx_index_summary` hanya 152 hari | Dokumentasikan keterbatasan atau backfill |
| 6 | `SECTOR_RADAR_THRESHOLDS` | Tanpa dokumentasi | Ambang hard-coded | Tambahkan tabel ambang + rasional |
| 7 | `/api/signal/daily` | "Top AI Signals" | Mengembalikan semua `score > 0`, termasuk skor 16 | Perbaiki nama/deskripsi + filter |
| 8 | `ml_win_prob` | "probabilitas win" | Fallback ke composite score | Dokumentasikan semantik + hilangkan fallback |
| 9 | `ai_signal_audit` | Tabel audit | 0 baris, tanpa writer | Dokumentasikan atau drop |
| 10 | Header crontab | "[1/5] … [5/5]" | Skrip punya **7 tahap** | Perbaiki komentar |
| 11 | `_feature_columns` | Kontrak fitur | Dimuat, tidak divalidasi | Dokumentasikan urutan + validasi runtime |
| 12 | `detect_vcp_grade` | "VCP Minervini" | Ambang jauh lebih ketat (0,75/0,85, dua kontraksi) | Dokumentasikan deviasi + alasan |
| 13 | Kelly | Tiga guardrail likuiditas | Dua di antaranya dead code (`spread`, `turnover`) | Implementasikan atau hapus klaim |
| 14 | Data dictionary | Tidak ada | Unit: `volume` lembar, `value` Rupiah, `foreign_*` lembar | Tambahkan tabel unit & constraint |
| 15 | `run_daily.sh` | ETL gagal = warning | DB mati tetap dianggap lanjut | Dokumentasikan kebijakan fatal/non-fatal |

---

## LAMPIRAN — ARTEFAK VERIFIKASI

| Berkas | Isi |
|---|---|
| `/tmp/opencode/investowl_audit/verify_math.py` | Perbandingan RSI/ATR/CMF/MFI/OBV vs referensi textbook |
| `/tmp/opencode/investowl_audit/verify_state.py` | Replay 1.031 sesi state machine |
| `/tmp/opencode/investowl_audit/calib.py` | Distribusi ambang & frekuensi empiris |
| `/tmp/opencode/investowl_audit/regime_cap.py` | Bukti `max_possible < threshold` |
| `/tmp/opencode/investowl_audit/vcp_wyck.py` | Distribusi Wyckoff/VCP + return per fase |
| `/tmp/opencode/investowl_audit/explain.sql` | `EXPLAIN (ANALYZE, BUFFERS)` untuk query utama |

**Cara reproduksi cepat:**

```bash
# 1. Indikator
/root/SMtracker/venv/bin/python /tmp/opencode/investowl_audit/verify_math.py

# 2. State machine
/root/SMtracker/venv/bin/python /tmp/opencode/investowl_audit/verify_state.py

# 3. Query plan
PGPASSWORD=adryan psql -h localhost -U adryan -d bandarmology -f /tmp/opencode/investowl_audit/explain.sql
```

---

*Laporan ini dihasilkan secara read-only. Tidak ada kode aplikasi yang diubah. Satu-satunya operasi tulis adalah `ANALYZE` pada `prices`, `broker_activity`, `broker_flow`, `idx_index_summary` untuk menyegarkan statistik planner.*

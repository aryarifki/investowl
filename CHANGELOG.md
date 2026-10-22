# Changelog & Laporan Dokumentasi Perubahan 📝

Seluruh perubahan penting pada proyek **Re-Tracker (The Investowl)** didokumentasikan di berkas ini. Format mengacu pada prinsip [Keep a Changelog](https://keepachangelog.com/id/1.0.0/) dan mengikuti konvensi [Semantic Versioning](https://semver.org/).

---

## [Unreleased]

### 🧩 Signal Episode Read-Only View (2026-10-22)

#### Ditambahkan (Added)
- **`/api/signal/active` menampilkan satu episode per ticker (`backend/signal_episodes.py`, `routers/signal.py`)**
  - Masalah: sinyal harian yang berulang untuk ticker yang sama tampil sebagai beberapa baris OPEN dan dapat dianggap posisi/sampel terpisah.
  - Solusi: query read-only mengelompokkan baris OPEN per ticker; entry/TP/SL memakai anchor pertama, ditambah `confirmation_count` dan `last_confirmed_date`. Raw `signals`/`signal_outcomes` tidak diubah.
  - Flag: `SIGNAL_EPISODE_VIEW=true`; rollback `FLAG_SIGNAL_EPISODE_VIEW=0` + restart backend.
  - UI: badge `N× konfirmasi` pada kartu aktif.
  - Verifikasi: test endpoint memastikan satu baris per ticker dan jumlah konfirmasi sama dengan total baris OPEN mentah.
  - Rencana `episode_id` + cooldown: `SMtracker/docs/SIGNAL_EPISODES.md` (setelah canary).

### 🔧 Perbaikan Cache Redis: SCAN+UNLINK, bukan FLUSHDB (2026-10-21)

#### Diperbaiki (Fixed)
- **Cache purge tidak lagi menghapus state runtime (`core/cache.py`, `routers/system.py`)**
  - Masalah: `UnifiedCache.clear()` dan endpoint `/api/logs/cache/purge?pattern=*` memakai `FLUSHDB`, sehingga `rate_limit:*` dan `setting:require_login_full_feature` ikut terhapus.
  - Solusi: `_safe_purge_redis()` melakukan `SCAN` + `UNLINK` per key dan melewati prefix `rate_limit:*` / `setting:*`; `invalidate_by_pattern("*")` juga memakai filter yang sama.
  - Verifikasi: backend **90/90** pytest lulus; unit test baru untuk `clear`/`invalidate_by_pattern`; integrasi Redis DB15 mempertahankan 2 key protected dan menghapus 2 key cache.
  - Rollback: `git revert`; cache ephemeral, tidak ada perubahan skema/data.

---

## [1.9.3] - 2026-10-20

### 🔧 Pemulihan Sinyal: Skor Kelayakan & Exit CRASH (Audit P0-1, P0-3)

#### Diperbaiki (Fixed)
- **P0-4 — Probabilitas ML karangan (`storage.py`, `signal.py`, UI)**
  - Masalah: 5.574/9.196 baris menyimpan `ml_win_prob = composite_score` saat model AI tidak tersedia; label WIN/HOLD/LOSS ikut diturunkan dari angka palsu.
  - Solusi: simpan `NULL` + label `NULL`, UI menampilkan **N/A**; API mengembalikan `null` (bukan `0.0`). Feature flag `ML_PROB_HONEST_NULL`.
  - Data historis: 5.613 baris dikoreksi dengan backup `analytics_daily_signals_p04_backup`.
  - Temuan sampingan: `ml_label VARCHAR(10)` terlalu pendek untuk `HIGH_CONVICTION` → dilebarkan ke `VARCHAR(20)`.
  - ADR: `SMtracker/docs/adr/0003-ml-prob-honest-null.md`.
- **P0-1 — Sinyal mustahil saat CRASH (`scanner.py`, repo SMtracker)**
  - Masalah: `score = raw × regime_multiplier` (0,65 saat CRASH) dibandingkan dengan threshold absolut 75 → skor maksimum 65, nol sinyal sejak 2026-10-09.
  - Solusi: kelayakan memakai `raw_score`; `regime_score` disimpan untuk ranking. Feature flag `SCORING_THRESHOLD_FIX`.
  - Verifikasi: replay 2026-10-15 → 3 sinyal (sebelumnya 0); flag off identik 247/247 baris.
- **P0-3 — `CRASH` terkunci 151 sesi (`backend/routers/forensic.py`)**
  - Masalah: latch CRASH hanya lepas lewat syarat pemulihan 5% × ekodus (4,0–4,5 T) yang mustahil (inflow 5-hari terbaik 3,351 T).
  - Solusi: exit ke WARNING setelah 8 sesi tanpa crash-trigger **dan** tanpa low harga baru; re-entry bila harga tembus low episode > 2%. Feature flag `EXODUS_EXIT_FIX`.
  - Verifikasi: distribusi 1.031 sesi CRASH 16,20% → 8,15%, episode terpanjang 151 → 22 sesi; parity backend↔scanner 42 tanggal tanpa beda.
  - ADR: `SMtracker/docs/adr/0002-exodus-exit-crash.md`.
- **P0-2 — Jalur pemulihan `BOTTOMING → CONFIRMED_BOTTOM` mati (`backend/routers/forensic.py`)**
  - Masalah: conviction masuk BOTTOMING `3% × |exodus|` dan konfirmasi `5% × exodus` tumbuh mengikuti kedalaman krisis; pada eksodus 60–72 T menjadi 1,8–3,6 T, di atas inflow 5-hari terbaik (3,351 T). `CONFIRMED_BOTTOM` 0/1.031 sesi.
  - Solusi: jangkar point-in-time `best_5d_inflow`; konfirmasi `max(1,0 T, 60% × anchor)`; conviction `max(0,3 T, 15% × anchor)`. Syarat harga tidak diubah. Flag `EXODUS_RECOVERY_FIX`.
  - Verifikasi: 5 unit test sintetis baru (konfirmasi tercapai pada eksodus 42 T, gagal di aturan lama; entry eksodus 60 T hanya hidup dengan flag ON; arus tipis tidak konfirmasi; harga jebol membatalkan; tanpa lookahead). Replay 1.031 sesi flag OFF = baseline P0-3 persis; parity scanner↔backend 1.031/1.031 untuk kedua nilai flag; suite backend 86 lulus.
  - ADR: `SMtracker/docs/adr/0007-recovery-relative-threshold.md`.

#### Catatan
- `CONFIRMED_BOTTOM` historis tetap 0: satu-satunya episode BOTTOMING (2026-02-23) gagal karena harga benar-benar jebol pada 2026-03-02 — bukan karena ambang. Mekanisme kini terbukti hidup lewat unit test sintetis.
- Threshold per regime tidak berubah (60/65/70/75); yang diperbaiki adalah skala skor yang dibandingkan.

---

## [1.9.2] - 2026-10-19

### 🦉 Universal Deep Purge Cache Synchronization, Master "Sync" Button & Radar Edge Case Hardening

Pembaruan komprehensif pada sistem caching multi-tier (In-Memory L1, Redis L2, dan Cloudflare Edge CDN), peremajaan tombol Master "Sync" terpadu di navbar yang menyinkronkan seluruh tab dan halaman antarmuka secara instan, eliminasi distorsi `cumulative_exodus` pada pemicu 3-hari, serta penajaman `WARNING_5D_THRESHOLD` untuk mendeteksi *slow bleed* distribusi tersembunyi lebih dini.

#### Ditambahkan (Added)
- **Master "Sync" Button & Universal Synchronizer (`RefreshButton.tsx`)**:
  - Mengubah label tombol navbar dari `"Sync DB"` menjadi **`"Sync"`** (dengan status interaktif `"Syncing..."` $\rightarrow$ `"Synced!"` $\rightarrow$ `"Sync"`).
  - Menghubungkan seluruh tab dan halaman antarmuka ke tombol tersebut melalui:
    - **Global SWR Revalidation**: Mengeksekusi `mutate(() => true, undefined, { revalidate: true })` untuk merevalidasi seluruh query data aktif di browser.
    - **Zustand Store Reactivity**: Penambahan state `lastSyncTimestamp` dan aksi `triggerSync()`.
    - **Cross-Component Event Broadcast**: Memancarkan event standar `window.dispatchEvent(new CustomEvent("investowl:sync"))`.
  - Komponen kunci (`ForeignExodusRadar`, `SectorRotationDashboard`, dan hook `useForeignFlowAnalytics`) mendengarkan event tersebut dan seketika memicu pembaruan instan tanpa jeda.
- **Universal Deep Purge Backend & Cloudflare CDN Edge (`system.py`)**:
  - Mengupgrade endpoint `POST /api/logs/cache/purge?pattern=*`:
    - Mengosongkan seluruh cache in-memory Python LRU: `forensic_cache`, `detail_cache`, `brokerflow_cache`, `summary_cache`, `screener_cache`, dan `UnifiedCache._fallback`.
    - Membersihkan seluruh key Redis (termasuk keys tanpa prefix seperti `sector_rotation_summary*` dan `ff_deepdive*`).
    - Memanggil Cloudflare API `purge_cloudflare_cache(purge_everything=True)` untuk mengosongkan Cloudflare Edge CDN cache, melenyapkan latensi stale response (`s-maxage=1800`).

#### Diperbaiki (Fixed)
- **Perbaikan Akumulasi Eksodus (`cumulative_exodus` di `forensic.py`)**:
  - Mengeliminasi bug di mana inflow hari positif kecil dapat terakumulasi ke dalam `cumulative_exodus` saat pemicu 3-day crash aktif. Logika disempurnakan sehingga hanya arus keluar riil (`flow < 0`) yang diakumulasikan ke dalam memori krisis.
- **Deteksi Slow-Bleed Dini (`WARNING_5D_THRESHOLD`)**:
  - Menurunkan ambang batas distribusi 5-hari tersembunyi dari `-3.00 Triliun IDR` menjadi **`-2.00 Triliun IDR`** guna mengeliminasi blindspot 10 hari status "NORMAL" sebelum krisis terbuka dan mendeteksi distribusi institusional bertahap lebih awal.

---

## [1.9.1] - 2026-10-19

### 🦉 Quantitative Threshold Recalibration & Cumulative 3-Day Crash Trigger (State Machine v3.2)

Rekalibrasi ambang batas kuantitatif berbasis distribusi empiris 1.031 hari perdagangan bursa (2022 s.d. 19 Oktober 2026) guna mengeliminasi risiko *false alarm alert fatigue* dan penambahan pemicu *Cumulative 3-Day Crash* untuk mendeteksi krisis *slow bleed*.

#### Ditambahkan (Added)
- **Pemicu Krisis Kumulatif 3-Hari (*Cumulative 3-Day Slow Bleed Crash*)**:
  - Mendeteksi krisis likuidasi bertahap di mana tekanan jual tidak langsung menyentuh ekstrem satu hari, namun arus keluar 3 hari berturut-turut menembus $\le -3.00\text{ Triliun IDR}$ (seperti pada pemicu MSCI Downgrade 30 Sep s.d. 2 Okt 2026: -3.11 T).
- **Rekalibrasi Ambang Batas Berbasis Persentil Riil (Statistically Sound)**:
  - **`CRASH_1D_THRESHOLD`**: Dipatok pada **`-2.50 Triliun IDR`** (P3, $\sim 3\%$ hari bursa terburuk / 8 hari per tahun), hanya memicu pada peristiwa kepanikan dan kapitulasi sejati (misal: 16 Okt 2026 sebesar -3.41 T).
  - **`WARNING_1D_THRESHOLD`**: Dipatok pada **`-1.00 Triliun IDR`** (P15, $\sim 15\%$ hari tekanan jual institusi / 37 hari per tahun).
  - **`WARNING_5D_THRESHOLD`**: Dipatok pada **`-3.00 Triliun IDR`** (akumulasi 5 hari saat IHSG tertahan $< 3\%$, indikator *hidden distribution* riil).
  - **`CONVICTION_FLOOR`**: Dinaikkan menjadi **`300 Miliar IDR`** (P75 inflow hari normal) untuk menyaring *noise* pembelian kecil dan mencegah *false bottoming*.
  - **`CLIMACTIC_THRESHOLD`**: Ditetapkan pada **`+1.20 Triliun IDR`** (P99 inflow, 1% hari akumulasi terbaik).
- **Penyelarasan Ambang Batas Sektoral (`SECTOR_RADAR_THRESHOLDS`)**:
  - `EXODUS_1D`: Disesuaikan menjadi **`-250 Miliar IDR`** (P95 outflow sektoral).
  - `EXODUS_5D`: Disesuaikan menjadi **`-500 Miliar IDR`** (P90 outflow 5 hari sektoral).

---

## [1.9.0] - 2026-10-19

### 🦉 Foreign Exodus Radar State Machine v3.1, Value-Weighted Flow (VWAP) & Macro-Sector Synchronization

Pembaruan arsitektur kuantitatif pada modul Foreign Exodus Radar yang menambal celah distorsi volume saham gocap (perbaikan formula kalkulasi SQL dari unit mentah menjadi Value-Weighted VWAP Flow), mengimplementasikan State Machine v3.1 dengan 6 status pasar (termasuk fase pemantauan `RECOVERY_TESTING` dan `CONFIRMED_BOTTOM`), perlindungan memori anti-amnesia saat terjadi *False Bottom*, serta sinkronisasi status makro dengan modul Rotasi Sektor RRG di halaman `/foreign`.

#### Ditambahkan (Added)
- **Market State Machine v3.1 (6 Status Pasar)**:
  - Memperluas siklus deteksi krisis modal asing dari 4 status menjadi 6 status: `NORMAL`, `WARNING`, `CRASH`, `BOTTOMING`, `RECOVERY_TESTING`, dan `CONFIRMED_BOTTOM`.
  - **Jendela Pengujian Pemulihan 5 Hari Bursa (`RECOVERY_TESTING`)**: Memantau konsistensi aliran dana masuk dan ketahanan harga penutupan IHSG setelah fase capitulation absorption.
  - **Ambang Batas Adaptif Konfirmasi (`CONFIRMED_BOTTOM`)**: Mensyaratkan akumulasi recovery flow $\ge 5\%$ dari total akumulasi eksodus krisis dan harga penutupan IHSG bertahan di atas harga referensi bottoming.
  - **Mekanisme Anti-Amnesia saat False Bottom**: Jika harga penutupan IHSG jebol menembus batas toleransi 2% di bawah harga bottoming reference (`ihsg < bottom_ref * 0.98`), status seketika dipulangkan ke `CRASH`, kunci krisis diaktifkan kembali (`in_crash_mode = True`), memori kumulatif eksodus dipulihkan penuh (`cumulative_exodus = -bottom_reference_exodus`), dan counter konsekutif direset.
- **Injeksi Status Makro ke Rotasi Sektor**:
  - Menyematkan `macro_market_state` ke endpoint `/api/foreign-flow/sectors/summary` untuk menginformasikan kondisi pasar makro ke analisis sektoral.
  - Komponen visual **Badge Status Makro IHSG** di header overview `SectorRotationDashboard.tsx` yang tersinkronisasi langsung dengan kartu Foreign Exodus Radar Beranda.
  - Perlindungan pemicuan sektoral (*sector gating*): sektor individual tidak dapat memicu status `BOTTOMING` semu jika pasar makro sedang dalam kondisi `CRASH`.
- **Pembaruan Visual Frontend (`ForeignExodusRadar.tsx`)**:
  - Penambahan badge status baru `RECOVERY_TESTING` (oranye amber) dan `CONFIRMED_BOTTOM` (hijau emerald).
  - Badge ringkas `TEST` dan `CONFIRM` pada kolom Market Status tabel historis 45-hari.
- **Unit Test Komprehensif (`backend/tests/test_forensic.py`)**:
  - Penambahan suite pengujian pytest untuk menguji State Machine v3.1, skenario false bottom recovery failure, transisi confirmed bottom, dan verifikasi formula value-weighted flow.

#### Diperbaiki (Fixed)
- **Akar Masalah Unit Konversi SQL (`forensic.py`)**:
  - Memperbaiki query SQL penghitungan arus dana asing harian dari formula lama `SUM(p.foreign_buy - p.foreign_sell) * 1000` (salah mengalikan lembar saham dengan 1.000) menjadi **Value-Weighted Foreign Flow (VWAP)**:
    `SUM((p.foreign_buy - p.foreign_sell) * CASE WHEN p.volume > 0 AND p.value > 0 THEN p.value / p.volume ELSE COALESCE(p.close, 0) END)`.
- **Eliminasi Distorsi Saham Receh (*Penny Stocks*)**:
  - Menghilangkan anomali fatamorgana arus modal asing +Rp 12,08 Triliun pada 16 Oktober 2026 yang diakibatkan oleh transaksi 11,89 miliar lembar saham GOTO seharga Rp 25 (yang nilai riilnya hanya +Rp 297 Miliar), mengembalikan kalkulasi pasar riil ke net sell asing -Rp 3,41 Triliun.
- **Preservasi Arsitektur Performa**:
  - Menjaga seluruh mekanisme performa tinggi yang telah ada: Redis caching L2, in-memory LRU cache L1 `forensic_cache`, single-CTE PostgreSQL query, `BoundedSemaphore(3)` concurrency control, dan vectorized RRG rolling window.

#### Dokumentasi (Documentation)
- **Buku Panduan Pengguna (`PANDUAN_PENGGUNAAN.md`)**:
  - Dokumentasi metodologi Value-Weighted Foreign Flow (VWAP).
  - Dokumentasi studi kasus empiris bursa Oktober 2026 (MSCI Rebalancing 2 Okt, Fatamorgana GOTO 16 Okt, False Bottom Breakdown 19 Okt).
  - Panduan Praktis Entry 3-Level (Level 1 Aggressive 20%, Level 2 Moderate Watch, Level 3 Conservative Confirmed).
  - Penjelasan sinkronisasi makro dengan 4 kuadran Relative Rotation Graph (RRG) sektor.
- **Ringkasan Proyek (`README.md`)**:
  - Pembaruan deskripsi fitur Foreign Exodus Radar v3.1 dan tabel referensi API.

---

## [1.8.0] - 2026-10-18

### 🦉 Telegram Supergroup Forum Topics, Community Link & Cloudflare Traffic Analytics

Pembaruan integrasi notifikasi terdistribusi berbasis Telegram Supergroup Forum Topics, migrasi saluran komunitas resmi, serta penambahan engine analitik pelaporan trafik pengunjung Cloudflare otomatis.

#### Ditambahkan (Added)
- **Komunitas Telegram Supergroup Baru**:
  - Saluran resmi komunitas InvestOwl dimigrasikan ke [https://t.me/theinvestowl_id](https://t.me/theinvestowl_id) (`@theinvestowl_id`).
- **Arsitektur Perutean 4 Forum Topics Telegram (`message_thread_id`)**:
  - 🎯 **Topik `signal` (Topic ID: 3)**: Pengiriman otomatis sinyal beli momentum Wyckoff, High-Conviction Picks, dan evaluasi diagnostik pasar sepi (*No-Signals Report*).
  - 📊 **Topik `stats & audit` (Topic ID: 4)**: Audit sinyal tertutup harian (`WIN`/`LOSS`/`EXP`), MLOps AI lifecycle retrain report, telemetri pipeline cronjob harian (`run_daily.sh`), SRE Dead Man's Switch alerts, dan laporan statistik trafik Cloudflare.
  - 📰 **Topik `News & Report` (Topic ID: 13)**: Portal kurasi berita bursa dan riset makro.
  - 💬 **Topik `General` (Topic ID: 1)**: Diskusi umum dan interaksi tanya jawab asisten bot 24/7.
- **Engine Pelaporan Trafik Cloudflare (`backend/scripts/cloudflare_traffic_reporter.py`)**:
  - Mengambil data analitik edge Cloudflare GraphQL API untuk zone `investowl.avenia.my.id`.
  - Pelaporan otomatis berkala via Crontab:
    - Mingguan: Setiap hari Senin pukul 08:00 WIB.
    - Bulanan: Setiap tanggal 1 pukul 08:00 WIB.
  - Metrik: Total Requests, Pengunjung Unik IP, Page Views, Bandwidth, Cache Hit Ratio %, Beban Origin, Top 5 Negara (dengan bendera emoji), Top 5 Endpoints, Distribusi Kode HTTP (2xx/3xx/4xx/5xx), dan Mitigasi Ancaman WAF.

#### Diperbarui (Changed)
- **Penyelarasan Tautan Telegram**:
  - Memperbarui tombol Telegram di navbar beranda frontend (`app/page.tsx`) dan landing page Adryan (`avenia.my.id`) menjadi `https://t.me/theinvestowl_id`.
- **Konsolidasi Bot Master**:
  - Mengintegrasikan seluruh notifikasi sistem di bawah bot master `@IDXadryanBot`.

---

## [1.7.0] - 2026-10-11

### 🚀 Quantitative Scanner v1.4.1 Refinements & AI Outcome Tracking Engine (Langkah B)

Pembaruan strategis yang menyelaraskan backend FastAPI dengan mesin kuantitatif SMtracker v1.4.1 dan mengintegrasikan fondasi pelacakan kinerja sinyal trading multi-horizon (*AI Outcome Tracking Foundation*) guna menyediakan dataset pelatihan machine learning yang siap-pakai (institutional ML-ready dataset).

#### Ditambahkan (Added)
- **Endpoint Ringkasan Kinerja Outcome (`GET /api/signal/outcomes/summary`)**:
  - Menyediakan metrik ringkasan komprehensif atas seluruh sinyal yang telah dievaluasi:
    - Penghitungan status posisi (`win`, `loss`, `active`, `expired`).
    - Imbal hasil rata-rata multi-horizon (*Forward Returns*): $T+1, T+3, T+5, T+10, T+20$ hari perdagangan bursa.
    - Win-Rate acuan $T+5$ terukur (misal: 27.46% pada periode koreksi bursa).
    - Metrik ekskursi harga ekstrim 20-hari: *Average Maximum Favorable Excursion* (MFE / `max_runup_pct` +7.30%) dan *Average Maximum Adverse Excursion* (MAE / `max_drawdown_pct` -9.48%).
    - Rata-rata laba terealisasi (*Realized PnL*).
- **Endpoint Ekspor Dataset Pembelajaran AI (`GET /api/signal/outcomes/export`)**:
  - Menyediakan endpoint ekspor dataset terstruktur JSON untuk pelatihan model Machine Learning (XGBoost, LightGBM, Random Forest, atau Neural Networks).
  - Dilengkapi parameter filter: `status` (`ALL`, `ACTIVE`, `WIN`, `LOSS`), `outcome` (`ALL`, `WIN`, `LOSS`, `NEUTRAL`), rentang tanggal `start_date` & `end_date`, `min_score`, serta paginasi aman `limit` dan `offset`.
  - Menggabungkan label target evaluasi (`outcome_label`, forward returns, MFE, MAE, realized PnL, days held) berdampingan langsung dengan snapshot 20+ fitur kuantitatif mentah (`features`: skor teknikal, volume ratio, CMF, MFI, RSI, OBV, Wyckoff phase, VCP score, hard cap/penalties, dan market regime).
- **Infrastruktur Tabel Database Terpusat (`signal_outcomes`)**:
  - Tabel PostgreSQL baru dengan 14 kolom metrik performa sinyal, relasi kunci asing ke `signals`, serta indeks performa tinggi pada kolom `(signal_date)`, `(status)`, dan `(outcome_label)`.

#### Diperbaiki & Diselaraskan (Changed & Refined)
- **Penyelarasan Scanner v1.4.1**:
  - Sinkronisasi filter data indeks sektoral minimum 50 bar data historis.
  - Pemadatan jendela lookback Wyckoff Phase A dari 180 hari menjadi 75 hari bursa guna mencegah bias akumulasi lama.
  - Penambahan penalti soft *Smart Money Bearish Divergence* (-12 poin) saat harga naik namun diiringi lonjakan distribusi broker bandar.
  - Penambahan guardrail kualitas teknikal (`ts >= 55`) untuk alokasi bonus kapitalisasi pasar besar (*Big Cap Bonus*).
  - Penerapan ambang batas kelulusan sinyal dinamis mengikuti rezim pasar IHSG (`BULL`: 60, `BEAR`: 70, `CRASH`: 75, `NORMAL`: 65).
- **Otomasi Sinkronisasi Harian (`auditor.py`)**:
  - Integrasi evaluasi otomatis outcomes sinyal 30 hari terakhir langsung ke dalam proses audit harian tanpa perlu eksekusi manual terpisah.

#### Kualitas & Verifikasi
- **Uji Integrasi Endpoint API**:
  - `GET /api/signal/outcomes/summary` merespon HTTP 200 OK dengan ringkasan 541 sinyal tervalidasi.
  - `GET /api/signal/outcomes/export?limit=3` merespon HTTP 200 OK dengan payload dataset fitur & label yang valid.
- **Layanan Systemd**: `investowl-backend.service` berhasil direstart dan berjalan stabil (*active/running*).

---

## [1.6.0] - 2026-10-11

### 🚀 Quantitative Engine v1.4 Synchronization, Instant Cache Invalidation & Rich Signal UI

Pembaruan strategis yang menyinkronkan backend FastAPI dan antarmuka Next.js dengan perombakan mesin kuantitatif SMtracker v1.4, mencakup integrasi nama tahapan Wyckoff, persistensi aliran dana Smart Money 5-hari, tag rotasi multi-faktor sektor, rasio Risk-to-Reward dinamis, perbaikan normalisasi probabilitas model ML, serta sistem webhook invalidasi cache instan.

#### Ditambahkan (Added)
- **Endpoint Webhook Cache Invalidation (`backend/routers/signal.py`)**:
  - `POST /api/signal/refresh`: Membersihkan seluruh kunci cache berseri `signal:*` secara instan seketika proses scan harian selesai tanpa perlu menunggu kedaluwarsa TTL.
- **Eksposur Atribut Kuantitatif Lanjutan (`backend/routers/signal.py`)**:
  - Menyediakan `wyckoff_name` (*Markup*, *Spring ⭐*, *Selling Climax*, *Sign of Strength*, *Building Cause*), `smart_money_notes`, `sector_notes`, `persistence_5d`, `turnover_idr`, dan `rr_ratio` dinamis pada endpoint `/api/signal/daily`, `/api/signal/active`, dan `/api/signal/backtest/history`.
- **Penyempurnaan Visual Antarmuka Sinyal (`frontend/components/signal/DailyAlgoSignalsTab.tsx`)**:
  - **Kartu Actionable Setups (Open Position)**:
    - Chip status fase Wyckoff informatif yang menyertakan nama tahapan (contoh: `Phase E · Markup`, `Phase C · Spring ⭐`).
    - Badge konsistensi akumulasi Smart Money 5-hari (`🟢 80% 5D Flow`, `🔴 40% 5D Flow`, `⚪ 50% 5D Flow`).
    - Chip catatan sentimen dan rotasi sektoral emiten.
    - Menampilkan ringkasan catatan aksi Smart Money (contoh: `⚡ SM: Bandar Akumulasi · Asing Buy 58.2%`).
  - **Tabel Daily Algorithmic Market Ranking**:
    - Filter fase Wyckoff yang lebih lengkap mencakup `ALL`, `A`, `B`, `C`, `D`, `E`, dan `UNKNOWN`.
    - Kolom **Wyckoff** dengan label fase utama dan sub-label nama fase.
    - Kolom **Smart Money** dengan nilai skor dan persentase persistensi aliran dana 5-hari.
    - Kolom **Sector** dengan nilai skor dan tag status sektoral emiten.

#### Diperbaiki (Fixed)
- **Bug Normalisasi Nilai ML Win Probability (`ml_win_prob`)**:
  - Memperbaiki bug visual di antarmuka frontend yang sebelumnya menampilkan probabilitas kemenangan sebesar `7700.0%` akibat perbedaan skala (0..100 vs 0..1). Backend kini secara otomatis menormalisasi nilai ke skala desimal `0.0 .. 1.0` (ditampilkan akurat sebagai `77.0%`), dengan guardrail proteksi ganda pada frontend.
- **Pemendekan Cache TTL**:
  - Mengurangi cache TTL pada endpoint `/api/signal/daily`, `/api/signal/active`, dan `/api/signal/backtest/history` dari 3600 detik (1 jam) menjadi 300 detik (5 menit) guna menjamin kesegaran data sinyal.

#### Kualitas & Verifikasi
- **Frontend Turbopack Build**: Lulus kompilasi Next.js 16.3.3 tanpa galat tipe TypeScript (`0 errors`).
- **Uji Integrasi Endpoint**: Endpoint `/api/signal/refresh`, `/api/signal/daily`, `/api/signal/active`, dan `/api/signal/backtest/history` terverifikasi merespon status `200 OK` dengan payload data kuantitatif lengkap.

---

## [1.5.0] - 2026-10-06

### 🚀 Full SMtracker Runner Suite, Dynamic Parameter Modals & Log Management

Pembaruan besar yang mengintegrasikan seluruh skrip eksekusi dan otomasi data SMtracker langsung ke dalam dasbor antarmuka InvestOwl (`/logs`), melengkapi kontrol parameter dinamis per jenis pekerjaan, mode simulasi aman (*dry-run*), serta tombol manajemen pembersihan file log secara langsung dari browser.

#### Ditambahkan (Added)
- **Integrasi 9 Skrip Otomasi SMtracker (`backend/routers/system.py` & `frontend/app/logs/page.tsx`)**:
  - `Daily Backfill` (`backfill_daily.py`): Penarikan harian transaksi broker dan harga saham (IDX + Stockbit).
  - `DB Health Audit` (`db_daily_audit.py`): Audit integritas data, deteksi bolong/anomali, vacuuming, dan notifikasi Telegram.
  - `ETL Foreign Flow` (`etl_foreign_flow.py`): Komputasi multi-core analitik Foreign Flow (HMM, VAR, Network Graph).
  - `Scanner AI` (`scanner.py`): Pemindaian momentum Wyckoff & Smart Money harian.
  - `Auditor Telegram` (`auditor.py`): Evaluasi sinyal aktif, penutupan WIN/LOSS/EXP, dan pengiriman digest ke Telegram.
  - `Full Pipeline` (`run_daily.sh`): Eksekusi berurutan seluruh rantai pipeline harian pasca-market (Tahap 1–7).
  - `Monthly Backfill` (`backfill_monthly.py`): Penarikan historis bulanan dengan injeksi otomatis flag `-y` (non-interaktif anti-hang).
  - `Fundamentals & Governance` (`backfill_fundamentals.py`): Penarikan data Company Details, Direksi, Rasio Finansial (PER, PBV, ROE), dan Corporate Actions.
  - `Database Backup` (`auto_backup.sh`): Pencadangan PostgreSQL dump dan sinkronisasi cloud Google Drive.
- **Modal Konfigurasi Dinamis & Kontekstual**:
  - Parameter fleksibel yang menyesuaikan jenis tugas yang dipilih:
    - *Fundamentals*: Checklist komponen (Governance, Ratios, Corporate Actions, Only Missing) dan input Tahun/Kuartal otomatis.
    - *Monthly Backfill*: Pilihan universe saham dan rentang bulan (`last3`, `last6`, `all`).
    - *DB Health Audit*: Pilihan Mode Aman (*Alert-Only Read-Only*) atau kombinasi Autofix, Vacuum & Telegram Notify.
    - *Daily Backfill*: Pilihan universe saham, jumlah hari, dan toggle `--force`.
    - *ETL Flow*: Pilihan universe dan preset lookback windows (`[20, 60]` vs `[20, 30, 60, 90, 180]`).
- **Fitur Hapus Log / Clear Logs (`DELETE /api/logs/clear`)**:
  - Tombol **"Hapus Log"** bersertifikasi konfirmasi pada bilah alat terminal emulator UI.
  - Endpoint backend aman dengan proteksi *path traversal* untuk menghapus file log aktif, seluruh riwayat pekerjaan tertentu, maupun pembersihan total folder debug.
- **Mode Simulasi Aman (*Dry-Run*)**:
  - Dukungan parameter `dry_run: true` pada `JobRunRequest` untuk memvalidasi penyusunan sintaks CLI tanpa menyentuh atau memodifikasi database aktif.

#### Diperbaiki (Fixed)
- **Eliminasi Terminal Hang pada Skrip Interaktif**:
  - `backfill_monthly.py` otomatis diberikan argumen `-y` saat dipicu dari web sehingga tidak macet menunggu penekanan tombol keyboard.
  - `backfill_fundamentals.py` otomatis menyertakan argumen `--year` dan `--quarter` saat opsi rasio finansial dipilih sehingga tidak memicu prompt `input()` di terminal.

#### Kualitas & Verifikasi
- **Unit Test Suite**: 8/8 skenario pengujian endpoint, command builder, dan delete log lulus 100% (`test_system_jobs.py`).
- **Frontend Turbopack Build**: Sukses terkompilasi tanpa galat TypeScript (`npm run build`).

---

## [1.4.0] - 2026-10-05

### ⚡ System Logs & Interactive Job Control Center, Concurrency Guard & History Picker

Pembaruan besar pada fitur observabilitas sistem dan manajemen eksekusi job background, mengubah halaman log pasif menjadi Interactive Job Control Center yang memungkinkan pemicuan manual langsung dari browser, pemantauan status proses real-time, proteksi anti-tabrakan proses (*concurrency lock*), penjelajahan riwayat file log historis, dan penyelarasan urutan eksekusi pipeline harian.

#### Ditambahkan (Added)
- **Interactive Job Control Center (`frontend/app/logs/page.tsx`)**:
  - Tombol aksi **"Jalankan Sekarang"** di setiap tab job (Backfill, Auditor, ETL Flow, Scanner, Full Pipeline).
  - Modal konfigurasi parameter fleksibel (pemilihan Universe: `watchlist`, `idx80`, `all`; pemilihan Lookback Windows).
  - Tombol penghentian aman **"Hentikan"** untuk membatalkan proses yang sedang berjalan (`SIGTERM`/`SIGKILL`) tanpa perlu SSH ke server.
  - Indikator status badge dinamis: `IDLE / SIAP`, `RUNNING (PID, Durasi)` beranimasi pulse, `SUCCESS`, dan `FAILED`.
  - Dropdown **Riwayat Log (History Picker)** untuk beralih antara log terkini (*Live*) dan file log tanggal-tanggal sebelumnya.
  - Fitur terminal tambahan: *Auto-scroll lock toggle*, *Copy Log* satu klik, dan *Adaptive Polling* (cepat saat ada proses aktif, melambat saat idle).
- **Backend Job Management Endpoints (`backend/routers/system.py`)**:
  - `GET /api/logs/jobs/status`: Memeriksa status real-time seluruh tugas otomatisasi beserta PID dan durasi aktif (dilengkapi deteksi proses eksternal via `/proc`).
  - `POST /api/logs/jobs/{job_name}/run`: Endpoint pemicu eksekusi subprocess di latar belakang dengan penulisan stdout/stderr ke file log.
  - `POST /api/logs/jobs/{job_name}/stop`: Menghentikan proses background secara aman.
  - `GET /api/logs/history`: Mengambil daftar file log historis berdasarkan nama job beserta ukuran file dan waktu modifikasi.
  - `GET /api/logs/view`: Membaca isi file log spesifik dengan sanitasi keamanan path traversal.
- **Proteksi Konkurensi & Collision Guard**:
  - Sistem mengunci eksekusi job jika job yang sama atau Full Pipeline sedang berjalan, mencegah lonjakan CPU 100% dan tabrakan transaksi database.
- **Penyelarasan Alur Kerja Visual**:
  - Penomoran tab antarmuka diselaraskan persis dengan urutan pipeline harian: `1. Backfill -> 2. Auditor -> 3. ETL Flow -> 4. Scanner -> Full Pipeline`.

#### Kualitas & Verifikasi
- **Backend Test Suite**: 34/34 skenario karakterisasi backend lulus 100% (`34 passed in 16.99s`).
- **Frontend Build**: Sukses terkompilasi melalui Next.js Turbopack (`npm run build`) dengan 14 rute teroptimasi.

---

## [1.3.0] - 2026-09-29

### 🎨 Material Design 3 Expressive Pastel, Guest Mode, Cloud Watchlist Sync, Peta Jejaring Interaktif & PWA

Pembaruan komprehensif pada antarmuka pengguna (UI/UX) dan sistem autentikasi, mengembalikan identitas visual pastel original yang bersih dan profesional tanpa AI-slop, memberikan akses publik terbuka (*Guest Mode*), sinkronisasi watchlist cloud via Google OAuth, navigasi jejaring graf konglomerasi horizontal tree dengan fitur pencarian autocomplete, serta kemampuan instalasi aplikasi instan sebagai Progressive Web App (PWA).

#### Ditambahkan (Added)
- **Guest Mode & Akses Publik Bebas Hambatan (`frontend/middleware.ts`)**:
  - Seluruh rute analitik (Beranda, Detail Emiten, Konglo, Foreign Flow, Whales, Backtest, Signal) kini dapat diakses secara instan oleh publik tanpa diwajibkan melakukan autentikasi login terlebih dahulu. Proteksi akses hanya diberlakukan untuk rute khusus administrator (`/admin`).
- **Autentikasi Google OAuth Fleksibel & Sinkronisasi Watchlist Cloud**:
  - Tombol login Google OAuth ditempatkan secara ergonomis di kanan atas header (`frontend/components/layout/LogoutButton.tsx`), memungkinkan pengguna masuk kapan saja untuk menyimpan data pribadi.
  - Setiap pengguna yang masuk melalui Google otomatis berstatus terverifikasi (`is_approved = True`).
  - Kolom `watchlist` (JSONB) ditambahkan pada model database PostgreSQL `users` (`backend/models.py`, `backend/schemas.py`).
  - Penambahan endpoint RESTful `GET /api/users/{email}/watchlist` dan `PUT /api/users/{email}/watchlist` (`backend/routers/auth.py`) untuk pertukaran data daftar pantau saham secara aman.
  - Beranda (`frontend/app/page.tsx`) secara otomatis mensinkronkan daftar pantau saham pengguna dengan cloud database saat pengguna login.
- **Tombol Bookmark Bintang di Header Emiten (`frontend/app/[ticker]/page.tsx`)**:
  - Tombol bintang interaktif di samping kode saham (misal: `BBCA ★`) untuk menambahkan atau menghapus emiten dari daftar pantau secara instan.
  - Terkoneksi otomatis dengan state global watchlist, `localStorage`, dan sinkronisasi server bila pengguna dalam keadaan login.
- **Peta Jejaring Kepemilikan Interaktif & Autocomplete Search (`frontend/components/konglo/OwnershipNetworkGraph.tsx`)**:
  - Visualisasi jejaring kepemilikan saham dirancang ulang sepenuhnya menggunakan tata letak hierarki horizontal tree yang mudah dibaca (Konglomerasi $\rightarrow$ Entitas Induk/Holding $\rightarrow$ Emiten Publik BEI).
  - Kolom pencarian cerdas dengan dropdown autocomplete untuk mencari emiten, perusahaan holding, atau grup konglomerasi, lengkap dengan fokus visual dan auto-centering canvas.
  - Kontrol navigasi canvas terintegrasi (Zoom In, Zoom Out, Reset Pan/Zoom, Fit View) dan kartu inspeksi detail entitas.
- **Progressive Web App (PWA) Support**:
  - Rute manifest dinamis Next.js App Router (`frontend/app/manifest.ts`) pada `/manifest.webmanifest`.
  - Icon PWA beresolusi tinggi 192px dan 512px serta Apple Touch Icon (`frontend/public/icon-192.png`, `frontend/public/icon-512.png`, `frontend/public/apple-touch-icon.png`) berlatar pastel.
  - Konfigurasi meta tag viewport dan `appleWebApp` pada `frontend/app/layout.tsx` untuk pengalaman fullscreen layaknya native app.

#### Diubah & Ditingkatkan (Changed)
- **Restorasi Tema Warna Pastel Material Design 3 Expressive (Anti AI-Slop)**:
  - Mengembalikan palet warna pastel asli (*seed color* `#F9EDE1`) di `frontend/app/globals.css` untuk mode terang (*light*) dan mode gelap (*dark*).
  - Menghilangkan secara menyeluruh seluruh garis pelangi (*rainbow bars* / multicolored gradient borders) di semua halaman aplikasi (`signal`, `foreign`, `konglo`, `whales`, `backtest`, `login`, `pending`).
  - Standarisasi kontainer header di seluruh halaman dengan `rounded-3xl` dan border `var(--md-sys-color-outline-variant)/60`.
- **Penyederhanaan Header Beranda (`frontend/app/page.tsx`)**:
  - Menghapus keterangan teknis yang padat (*Universe Assets*, *Watchlist Active*, *Engine Regime*, *Matching Algorithm*, serta tombol *Parameter Mode*).
  - Mengganti status database menjadi Assist Chip MD3 yang ringkas dan informatif: `Data Terkini: 28 Sep 2026`.

#### Verifikasi Kualitas
- **Backend Test Suite**: 61 skenario pengujian unit & integrasi lulus 100% (`61 passed, 2 warnings in 80.73s`).
- **Frontend Build**: Sukses terkompilasi melalui Turbopack (`npm run build`) dengan 0 TypeScript error.

---

## [1.2.0] - 2026-09-25

### 🧹 Eliminasi Dead Code, Restrukturisasi Folder, Fitur Konglomerasi & Verifikasi Penuh

Pembaruan besar (*major polish & consolidation*) pada arsitektur Investowl untuk mencapai keterbacaan kode maksimal, performa secepat kilat, dan kompatibilitas 100% tanpa mengubah data PostgreSQL atau logika matematis mesin SMtracker.

#### Ditambahkan (Added)
- **Fitur Matriks Konglomerasi IDX (`frontend/app/konglo/page.tsx`)**:
  - Halaman analitik pelacakan rotasi modal dan aliran Smart Money untuk 8 grup konglomerasi ekonomi terbesar di Indonesia:
    1. **Grup Djarum** (BBCA, TOWR, BELI, RANC)
    2. **Grup Barito** (BREN, BRPT, TPIA, CUAN, PTRO)
    3. **Grup Astra** (ASII, UNTR, AUTO, ASGR, AALI)
    4. **Grup Salim** (INDF, ICBP, LSIP, SIMP, AMMN)
    5. **Grup Sinarmas** (INKP, TKIM, SMMA, BSDE, DMAS)
    6. **Grup Bakrie** (BUMI, BRMS, DEWA, ENRG, VKTR)
    7. **BUMN Perbankan** (BBRI, BMRI, BBNI, BBTN)
    8. **BUMN Sumber Daya Alam** (PGAS, ANTM, PTBA, TINS, ELSA)
  - Integrasi kartu mini analitik per emiten dengan akumulasi Smart Money dan net flow 20 hari.
- **Suite Regresi Karakterisasi API Golden (`backend/tests/test_golden_characterization.py`)**:
  - 34 skenario pengujian komprehensif untuk memvalidasi kelengkapan endpoint, bentuk skema JSON, tipe data, status HTTP, dan nullability kontrak API.
- **Konsolidasi Komponen Analitik Asing (`frontend/components/foreign/`)**:
  - Menyatukan modul `BrokerHeatmap.tsx`, `BrokerNetworkGraph.tsx`, `ForeignFlowDeepDiveTab.tsx`, `HMMChart.tsx`, dan `VARChart.tsx`.

#### Dihapus (Removed)
- **Eliminasi 8 Komponen & Modul Mati di Frontend**:
  - `frontend/components/BrokerDetails.tsx` (tidak direferensikan)
  - `frontend/components/Watchlist.tsx` (duplikat lama beranda)
  - `frontend/components/MainChart.tsx` (digantikan chart canvas/ECharts)
  - `frontend/lib/api.ts` (fetcher usang yang tidak digunakan)
  - `frontend/app/components/MetricCard.tsx` (dipusatkan di `components/ui/MetricCard.tsx`)
  - `frontend/app/components/fmt.ts` (dipusatkan di `lib/format.ts`)
  - `frontend/app/components/ui/Tabs.tsx` (komponen tab redundan)
  - `frontend/types/index.ts` (file type kosong tanpa referensi)
- **Pembersihan Dependensi Frontend**:
  - Menghapus pustaka `lightweight-charts` dari `package.json` yang tidak terpakai sehingga memangkas bundle dependencies.
- **Eliminasi File Mati & Direktori Kosong Backend**:
  - Menghapus `backend/app/idx_bridge.py` dan `backend/idx_api_wrapper.py`.
  - Menghapus direktori kosong: `backend/app/`, `backend/src/`, `backend/data/`, `frontend/app/components/`, `frontend/lib/`, `frontend/types/`.

#### Diubah & Direstrukturisasi (Changed)
- **Penyelarasan Router Backend**:
  - Menempatkan seluruh 7 router FastAPI secara rapi dan datar di `backend/routers/`:
    `stocks.py`, `broker.py`, `auth.py`, `signal.py`, `system.py`, `foreign_flow.py`, `bandarmology.py`.
- **Preservasi Modul Analitik Asing**:
  - Mempertahankan `foreign_analytics.py` secara aman di `backend/services/foreign_analytics.py` sesuai instruksi khusus pengguna.
- **Konfigurasi Port Backend**:
  - Menetapkan port default backend Investowl ke **`8001`** (`PORT=8001`) untuk mencegah tabrakan port dengan service lokal lain di port `8000`.

#### Dioptimalkan (Performance)
- **PostgreSQL 60-Day Date Push-Down**:
  - Menambahkan filter klausa `WHERE date >= :start_date` langsung pada level kueri SQL di `bandarmology.py`, memangkas latensi eksekusi kueri hingga **11x lebih cepat** dan menghemat I/O memori server.
- **Dynamic Code-Splitting Tab Analitik**:
  - Mengimplementasikan `next/dynamic` dengan skeleton placeholder untuk 5 tab analitik di `frontend/app/[ticker]/page.tsx`, mereduksi bobot JavaScript inisial dan mempercepat *First Contentful Paint*.
- **Eliminasi Delay Buatan Beranda**:
  - Menghilangkan `setTimeout(1200)` buatan di `page.tsx` menjadi 0 ms *instant render*.

#### Verifikasi Kualitas
- **Backend**: 38 passed, 1 skipped dalam 37.27 detik (100% green).
- **Frontend**: 0 ESLint errors, `npm run build` sukses mengompilasi 11 rute dalam 13.7 detik.

---

## [1.1.1] - 2026-09-23

### ⚡ Pemulihan Arsitektur Stabil & Responsif (Rollback Optimasi Eksperimental)
- **Pemulihan Kecepatan Penuh**: Mengembalikan seluruh codebase backend dan frontend ke kondisi runtime stabil semula yang terbukti berkinerja sangat cepat (*instant*).
- **Penghapusan Bottleneck Frontend**:
  - Menghapus `experimental.optimizePackageImports` dari `next.config.ts` yang sebelumnya menyebabkan AST parsing lag puluhan detik pada modul grafik (`echarts` & `recharts`).
  - Mengembalikan static bundle import pada seluruh tab analitik emiten di `frontend/app/[ticker]/page.tsx` sehingga perpindahan tab kembali instan (0 ms).
  - Mengembalikan transisi render dan SWR data fetching pada `frontend/app/page.tsx`.
- **Pemulihan Koneksi Database Backend**:
  - Mengembalikan connection pool independen SQLAlchemy berukuran besar di `storage.py` (`pool_size=20`) untuk mencegah *connection starvation* saat request paralel.
  - Menghapus mekanisme thread lock pada cache in-memory untuk concurrency maksimal.
- **Klarifikasi Arsitektur**:
  - Re-Tracker beroperasi murni sebagai **Presentation & Analytical Viewer Layer** untuk menyajikan data yang ditarik dan diolah oleh [SMtracker](https://github.com/aryarifki/SMtracker).

---

## [1.1.0] - 2026-09-23

### ⚡ Ringkasan Pembaruan (Performance & Architecture Overhaul)
Pembaruan komprehensif tanpa mengubah logika bisnis, rumus matematis, atau tampilan visual antarmuka pengguna:
- **Performa Ekstrem**: Pemuatan halaman utama instan (eliminasi 1.200 ms artificial delay), dynamic code-splitting pada tab analitik emiten, lazy proxying library visualisasi (<1 ms vs 988 ms), dan push-down SQL query filtering.
- **Pencegahan Memory Leak**: Mengganti dictionary global unbounded dengan thread-safe `BoundedTTLCache` (LRU + TTL) pada modul bandarmologi dan klien API broker.
- **Pembersihan Kode & Refactoring**: Menghapus dead code komponen dan asset SVG boilerplate, menyatukan fungsi pemformatan angka (DRY) di `frontend/lib/format.ts`.
- **Restrukturisasi Direktori**: Memindahkan komponen foreign flow ke `frontend/components/foreign/`, memindahkan service analitik asing ke `backend/services/`, dan merapikan router backend.
- **Sinkronisasi Fitur Upstream**: Integrasi router `backend/routers/system.py`, halaman web terminal log emulator `frontend/app/logs/page.tsx`, dan toggle filter layer pada `SignalDashboard.tsx`.
- **Suite Pengujian Regresi**: Penambahan pengujian otomatis endpoint, cache eviction, router validation, dan profil broker (`backend/tests/test_api_regression.py`).

---

### 1. Refactor & Code Cleanup (Commit `94485c4`)
#### Ditambahkan
- *Tidak ada (fokus eliminasi dead code)*

#### Dihapus
- **Komponen Frontend yang Tidak Digunakan**:
  - `frontend/components/BrokerDetails.tsx` (komponen lama tidak terpasang)
  - `frontend/components/MainChart.tsx` (chart lama yang digantikan Lightweight Charts)
  - `frontend/components/Watchlist.tsx` (duplikat lama dari beranda)
  - `frontend/components/ConditionalBottomNav.tsx` (navigasi usang)
  - `frontend/components/GlobalSearch.tsx` (pencarian modal lawas)
  - `frontend/app/components/ui/Tabs.tsx` (komponen tab duplikat)
- **Asset Boilerplate Statis**:
  - `frontend/public/file.svg`
  - `frontend/public/globe.svg`
  - `frontend/public/next.svg`
  - `frontend/public/vercel.svg`
  - `frontend/public/window.svg`
- **Artefak Backend Usang**:
  - `backend/app/idx_bridge.py` (jembatan impor yang tidak lagi dipakai)
  - Dependensi `plotly` dihapus dari `backend/requirements.txt` karena tidak digunakan pada runtime API produksi.

---

### 2. Restrukturisasi Struktur Direktori & Formatter DRY (Commit `a3d4c4b`)
#### Diubah / Direstrukturisasi
- **Sentralisasi Formatter (`frontend/lib/format.ts`)**:
  - Mengekstrak fungsi `fmtRp`, `fmtPct`, `signedColor`, `signalColor`, dan `getProfileTextColor` menjadi modul utilitas terpusat.
  - Menghapus duplikasi logika pemformatan angka yang sebelumnya tersebar di 6 file: `BrokerFlowTab.tsx`, `RawTablesTab.tsx`, `ScreenerTab.tsx`, `ValidationTab.tsx`, `[ticker]/page.tsx`, dan `frontend/app/components/fmt.ts`.
- **Relokasi Komponen Foreign Flow**:
  - Memindahkan seluruh komponen analitik asing dari `frontend/app/components/ff/` ke `frontend/components/foreign/` (`BrokerHeatmap.tsx`, `BrokerNetworkGraph.tsx`, `ForeignFlowDeepDiveTab.tsx`, `HMMChart.tsx`, `VARChart.tsx`).
  - Memindahkan `frontend/app/components/MetricCard.tsx` ke `frontend/components/ui/MetricCard.tsx`.
  - Menghapus folder `frontend/app/components/` agar `app/` murni hanya berisi file rute (Next.js App Router convention).
- **Penyelarasan Router Backend**:
  - Memindahkan `backend/app/routers/bandarmology.py` ke `backend/routers/bandarmology.py`.
  - Membuat stub re-export kompatibilitas mundur pada `backend/app/routers/bandarmology.py` agar tidak memutus impor modul legacy.
  - Memindahkan `backend/src/services/foreign_analytics.py` ke `backend/services/foreign_analytics.py` dan mengeliminasi manipulasi `sys.path.insert(0, ...)` di runtime.

---

### 3. Optimasi Performa Ekstrem (Commit `132109f`)
#### Dioptimalkan
- **Frontend Code-Splitting Tab Analitik (`next/dynamic`)**:
  - Mengonversi tab analitik berat pada `frontend/app/[ticker]/page.tsx` (`BrokerFlowTab`, `AccumulationTab`, `RawTablesTab`, `ForeignFlowDeepDiveTab`, `ValidationTab`) menjadi dynamic import dengan loading fallback skeleton.
  - Mempercepat *First Contentful Paint* (FCP) dan *Total Blocking Time* (TBT) halaman ticker secara signifikan.
- **Penghapusan Delay Buatan di Beranda**:
  - Menghapus `setTimeout(1200)` pada `frontend/app/page.tsx`, membuat rendering data beranda menjadi instan tanpa jeda 1,2 detik buatan.
- **SWR Request Deduplication**:
  - Menambahkan konfigurasi `dedupingInterval: 60000` pada hook data beranda untuk mencegah spamming network request ke backend.
- **Next.js & Turbopack Compiler Settings**:
  - Menambahkan `experimental.optimizePackageImports: ["@iconify/react"]` dan `compiler.removeConsole` (mode production) di `frontend/next.config.ts`.
- **Thread-Safe Bounded TTL Cache (`backend/core/cache.py`)**:
  - Membuat kelas cache `BoundedTTLCache` dengan algoritma penggusuran LRU (*Least Recently Used*) dan TTL (*Time-To-Live*).
  - Menggantikan 4 dictionary `dict()` tak terbatas di `backend/routers/bandarmology.py` dan `backend/idx_bandarmology/broker_api.py`, sepenuhnya meniadakan risiko kebocoran memori (OOM).
- **Lazy Module Proxying Library Plotting**:
  - Mengganti impor eager `matplotlib.pyplot` dan `plotly.express` di `backend/idx_bandarmology/analysis.py` dengan proxy `_LazyModule`.
  - Waktu inisialisasi modul terpangkas dari **988 ms menjadi < 1 ms**.
- **PostgreSQL Push-Down Query Filtering**:
  - Memfilter rentang tanggal (`start_date`) langsung pada klausa `WHERE` kueri SQL di endpoint `ticker_detail`, menghindari transfer ribuan baris data yang tidak relevan ke memori server.
- **Database Connection Pooling**:
  - Menyelaraskan koneksi database di `backend/idx_bandarmology/storage.py` dengan engine pool terpusat dari `backend/database.py`.

---

### 4. Integrasi Fitur Upstream (Rebase Commits `9cee4eb..e8ec3cd`)
#### Ditambahkan
- **System Router Backend (`backend/routers/system.py`)**:
  - Endpoint `/api/system/logs/{type}` untuk membaca file log runtime sistem secara real-time.
- **Terminal Log Emulator Frontend (`frontend/app/logs/page.tsx`)**:
  - Antarmuka visual web bertema emulator terminal macOS/Linux untuk memantau log aplikasi.
- **Multi-Layer Scanner Toggle Pills (`frontend/components/signal/SignalDashboard.tsx`)**:
  - Komponen tombol toggle untuk memfilter emiten berdasarkan lapisan: *Technical*, *Smart Money*, *Sector*, dan *Fundamental*.

---

### 5. Suite Pengujian Regresi Otomatis (Commit `471707b`)
#### Ditambahkan
- Berkas pengujian baru `backend/tests/test_api_regression.py` yang mencakup:
  1. `test_root_endpoint`: Memvalidasi status respons root `/`.
  2. `test_registered_routes`: Memvalidasi kelengkapan seluruh prefix router API (`/api/v1/stocks`, `/api/v1/broker`, `/api/v1/auth`, `/api/bandar`, `/api/foreign-flow`, `/api/signal`, `/api/system`).
  3. `test_broker_profile_classification`: Memverifikasi keakuratan klasifikasi broker ritel vs institusi.
  4. `test_bounded_ttl_cache_eviction`: Menguji mekanisme penggusuran LRU dan kedaluwarsa TTL cache secara deterministik.
  5. `test_universe_resolution`: Memvalidasi resolusi universe saham LQ45, IDX30, dan All Tickers.

---

## [1.0.0] - Versi Awal
- Rilis awal migrasi platform dari Streamlit ke arsitektur decoupled FastAPI + Next.js.
- Modul kalkulasi bandarmologi, integrasi API IDX & Stockbit, model HMM dan VAR IRF.

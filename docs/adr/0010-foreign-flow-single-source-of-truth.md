# ADR 0010: Single Source of Truth Foreign Flow (P1 #11)

## Status
Accepted

## Konteks & Masalah
Audit InvestOwl (B.4.6) mengidentifikasi bahwa terdapat divergensi antara dua sumber foreign flow:
1. Tabel `public.prices`: Berisi data resmi transaksi investor asing per emiten dari BEI (`foreign_buy`, `foreign_sell`, `volume`, `value`, `close`). Agregasi pasar mencakup seluruh 900+ emiten di Bursa Efek Indonesia.
2. Tabel `public.broker_flow`: Berisi data ringkasan broker dari Stockbit per emiten (`foreign_net_broker`). Karena data ini hanya mencakup saham yang di-scrape dan tidak mencakup seluruh transaksi nego/crossing non-broker regular, total nilainya adalah ~65,2% dari `prices` dan memiliki 15 pembalikan tanda arah aliran pada rentang pengujian 97 sesi.

Sebelum perbaikan ini, panel Foreign Exodus Radar dan Scanner Makro menggunakan `prices`, sedangkan panel IHSG Makro di modul Kepemilikan (`ownership.py`) menggunakan `broker_flow`, sehingga menimbulkan angka yang kontradiktif bagi pengguna pada tanggal yang sama.

## Keputusan
Menetapkan kontrak data **Single Source of Truth** yang tegas dan terpisah berdasarkan domain analisis:

1. **Macro Market-Wide Foreign Flow (Tingkat Pasar / IHSG):**
   - **Sumber Tunggal:** `public.prices`
   - **Formula:** $\sum_{\text{emiten}} (\text{foreign\_buy} - \text{foreign\_sell}) \times \text{VWAP}$
   - **Cakupan:** 100% emiten BEI (seluruh pasar).
   - **Konsumen:**
     - State Machine Foreign Exodus (`forensic.py`, `scanner.py:get_macro_exodus_regime`).
     - Canary Makro IHSG (`hybrid_p5_p15`).
     - Kartu "Foreign Flow Pasar" di Tab IHSG Kepemilikan (`ownership.py`).

2. **Ticker-Level Microstructure & Bandar Attribution (Tingkat Saham Individual):**
   - **Sumber Tunggal:** `public.broker_flow` dan `public.broker_activity`.
   - **Cakupan:** Saham individual dan profil broker directional (AK, BK, KZ, CS, dsb.).
   - **Konsumen:**
     - Smart Money score & broker persistence.
     - Analisis kausalitas per-broker & per-partisipan.
     - Broker Distribution & Broker Alpha Scan.

## Konsekuensi
- Menghilangkan kontradiksi internal di mana dua panel makro menampilkan angka berbeda pada tanggal yang sama.
- Menjaga integritas evaluasi Canary Makro IHSG yang sedang berjalan (formula kalkulasi makro tetap konsisten dengan data historis).
- Memberikan transparansi label UI kepada pengguna bursa.

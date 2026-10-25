"use client";

import React, { useDeferredValue, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import useSWR from "swr";
import { Icon } from "@iconify/react";

import {
  Badge,
  Card,
  DataNote,
  Donut,
  EmptyState,
  ErrorBlock,
  LoadingBlock,
  MiniLine,
  SectionTitle,
  StatCard,
} from "@/components/research/ui";
import {
  categoryLabel,
  fmtDate,
  fmtNumber,
  fmtPct,
  fmtRupiah,
  fmtSignedPct,
  toneFor,
} from "@/components/research/format";

interface SearchResult {
  ticker: string;
  name: string;
  sector: string;
}

interface PriceSnapshot {
  date: string | null;
  close: number;
  previous_close: number | null;
  change_1d_pct: number | null;
  month_start_close: number | null;
  mtd_pct: number | null;
}

interface CompositionItem {
  key: string;
  label: string;
  pct: number;
  color: string;
  description: string;
}

interface Composition {
  basis:
    | "monthly_ownership_metrics"
    | "company_shareholders_snapshot"
    | "ct_baseline_pct_history";
  period_label: string;
  period_date: string | null;
  total_pct: number;
  items: CompositionItem[];
  note: string;
}

interface Holder {
  name: string;
  pct: number;
  is_controlling: boolean;
  category: string;
}

interface CtHolder {
  name: string;
  lf: string | null;
  sl_mei: number | null;
  pct_mei: number | null;
  sl_jun: number | null;
  pct_jun: number | null;
  status: string | null;
}

interface T5Transaction {
  ticker?: string;
  date: string | null;
  broker: string | null;
  name: string | null;
  action: string | null;
  change_lot: number | null;
  value_m: number | null;
  lot_after: number | null;
  pct_juli: number | null;
}

interface T5Summary {
  count: number;
  buy_count: number;
  sell_count: number;
  buy_value_m: number;
  sell_value_m: number;
  net_value_m: number;
}

interface SidPoint {
  period: string;
  sid: number;
  change: number | null;
  change_pct: number | null;
}

interface MonthlyPoint {
  period_label: string;
  period_date: string | null;
  total_sid: number | null;
  sid_change_mom: number | null;
  sid_change_pct: number | null;
  foreign_named_pct: number;
  foreign_hidden_pct: number;
  retail_pct: number;
  local_non_retail_pct: number;
}

interface StockOwnership {
  ticker: string;
  name: string;
  sector: string;
  price: PriceSnapshot | null;
  profile: {
    market_cap: number | null;
    market_cap_b?: number | null;
    shares_outstanding: number | null;
    free_float_pct: number | null;
    ct_free_float_pct?: number | null;
    total_sid: number | null;
    smtracker_total_sid?: number | null;
    avg_retail_shares: number | null;
    conglomerate?: string | null;
    badge?: string | null;
    scripless_lot?: number | null;
    pct_scrip?: number | null;
    source?: string;
  };
  summary: {
    holder_count: number;
    total_pct: number;
    controlling_pct: number;
    public_pct: number;
    treasury_pct: number;
    substantial_pct: number;
    management_pct: number;
    max_holder_pct: number;
    free_float_est: number;
  };
  composition: Composition;
  history: MonthlyPoint[];
  ct_composition?: Composition | null;
  ct_history?: MonthlyPoint[] | null;
  holders: Holder[];
  ct_holders?: CtHolder[] | null;
  ct_sid_history?: SidPoint[] | null;
  transactions?: T5Transaction[] | null;
  t5_summary?: T5Summary | null;
  data_quality: {
    monthly_composition: boolean;
    periodized_holdings: boolean;
    t5_transactions: boolean;
    sid_history?: boolean;
    ct_baseline?: boolean;
    market_cap: boolean;
    notes: string[];
  };
  as_of: {
    price: string | null;
    monthly: string | null;
    shareholders: string;
    ct_baseline?: string | null;
  };
}

const fetcher = async (url: string) => {
  const response = await fetch(url);
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = await response.json();
      detail = body?.detail ?? detail;
    } catch {
      // keep the HTTP status
    }
    throw new Error(detail);
  }
  return response.json();
};

const QUICK_TICKERS = ["BBCA", "BBRI", "BMRI", "GOTO", "ASII", "BRPT"];

export default function StockOwnershipTab() {
  const searchParams = useSearchParams();
  const tickerParam = searchParams.get("ticker")?.trim().toUpperCase() ?? "";
  const [ticker, setTicker] = useState(tickerParam || "BBCA");
  const [query, setQuery] = useState("");
  const deferredQuery = useDeferredValue(query.trim());

  const { data: searchResults } = useSWR<SearchResult[]>(
    deferredQuery.length > 0
      ? `/api/v1/stock/search?q=${encodeURIComponent(deferredQuery)}&limit=6`
      : null,
    fetcher
  );

  const { data, error, isLoading } = useSWR<StockOwnership>(
    `/api/v1/ownership/stock/${encodeURIComponent(ticker)}`,
    fetcher
  );

  const displayComposition = data?.ct_composition ?? data?.composition ?? null;
  const sortedComposition = useMemo(() => {
    if (!displayComposition) return [];
    return [...displayComposition.items].sort((a, b) => b.pct - a.pct);
  }, [displayComposition]);

  const largest = sortedComposition[0];
  const history = data?.ct_history?.length ? data.ct_history : data?.history ?? [];
  const displayHolders = data?.ct_holders?.length ? data.ct_holders : null;
  const transactions = data?.transactions ?? [];
  const freeFloat = data?.profile.ct_free_float_pct ?? data?.profile.free_float_pct;
  const isCtBaseline = Boolean(data?.data_quality.ct_baseline);

  const selectTicker = (value: string) => {
    setTicker(value.toUpperCase());
    setQuery("");
  };

  const handleSearchKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter" && searchResults && searchResults.length > 0) {
      event.preventDefault();
      selectTicker(searchResults[0].ticker);
    }
  };

  return (
    <div className="space-y-4">
      <Card className="p-4 sm:p-5">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <Badge tone="primary">{ticker}</Badge>
              <Badge tone={isCtBaseline ? "primary" : data?.data_quality.monthly_composition ? "up" : "warning"}>
                {isCtBaseline
                  ? "Baseline CT (statis)"
                  : data?.data_quality.monthly_composition
                    ? "KSEI bulanan"
                    : "Snapshot pemegang saham"}
              </Badge>
              <span className="text-[10px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                {isCtBaseline
                  ? `CT ${data?.as_of.ct_baseline ?? "baseline"} · bukan data live`
                  : data?.as_of.monthly
                    ? `KSEI ${fmtDate(data.as_of.monthly)}`
                    : "Snapshot saat ini"}
              </span>
            </div>
            <h2 className="text-lg sm:text-2xl font-extrabold tracking-tight mt-2 truncate">
              {data?.name ?? "Memuat emiten..."}
            </h2>
            <p className="text-[11px] text-[var(--md-sys-color-on-surface-variant)] mt-0.5">
              {data?.sector ?? "—"} ·{" "}
              {displayHolders
                ? `${displayHolders.length} baris pemegang >1% (CT)`
                : `${data?.summary.holder_count ?? 0} baris pemegang saham tercatat`}
              {data?.profile.conglomerate ? ` · ${data.profile.conglomerate}` : ""}
              {data?.profile.badge ? ` · ${data.profile.badge}` : ""}
            </p>
          </div>

          <div className="w-full lg:w-[360px] space-y-2">
            <div className="relative">
              <Icon
                icon="ph:magnifying-glass-duotone"
                width="16"
                className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--md-sys-color-on-surface-variant)]"
              />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                onKeyDown={handleSearchKeyDown}
                placeholder="Cari kode atau nama emiten..."
                aria-label="Cari emiten"
                className="w-full rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] pl-9 pr-3 py-2.5 text-xs font-mono uppercase text-[var(--md-sys-color-on-surface)] placeholder:normal-case placeholder:font-sans placeholder:text-[var(--md-sys-color-on-surface-variant)] focus:outline-none focus:border-[var(--md-sys-color-primary)]"
              />
              {query && searchResults ? (
                <div className="absolute z-30 mt-1.5 w-full overflow-hidden rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container)] shadow-lg">
                  {searchResults.length === 0 ? (
                    <div className="px-3 py-3 text-[11px] text-[var(--md-sys-color-on-surface-variant)]">
                      Kode “{query}” tidak ditemukan.
                    </div>
                  ) : (
                    searchResults.map((item) => (
                      <button
                        key={item.ticker}
                        type="button"
                        onClick={() => selectTicker(item.ticker)}
                        className="flex w-full items-center justify-between gap-3 px-3 py-2.5 text-left hover:bg-[var(--md-sys-color-surface-container-high)] transition-colors"
                      >
                        <span className="min-w-0">
                          <span className="block text-xs font-mono font-bold text-[var(--md-sys-color-primary)]">
                            {item.ticker}
                          </span>
                          <span className="block text-[10px] text-[var(--md-sys-color-on-surface-variant)] truncate">
                            {item.name}
                          </span>
                        </span>
                        <span className="text-[9px] font-mono text-[var(--md-sys-color-on-surface-variant)] shrink-0">
                          {item.sector}
                        </span>
                      </button>
                    ))
                  )}
                </div>
              ) : null}
            </div>

            <div className="flex items-center gap-1.5 overflow-x-auto scrollbar-none">
              {QUICK_TICKERS.map((item) => (
                <button
                  key={item}
                  type="button"
                  onClick={() => selectTicker(item)}
                  className={`rounded-md border px-2 py-1 text-[9px] font-mono font-bold transition-colors ${
                    ticker === item
                      ? "border-[var(--md-sys-color-primary)] bg-[var(--md-sys-color-primary-container)] text-[var(--md-sys-color-on-primary-container)]"
                      : "border-[var(--md-sys-color-outline-variant)] text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)]"
                  }`}
                >
                  {item}
                </button>
              ))}
            </div>
          </div>
        </div>
      </Card>

      {isLoading ? <LoadingBlock label="Memuat profil kepemilikan..." /> : null}
      {error ? <ErrorBlock message={`Gagal memuat ${ticker}: ${error.message}`} /> : null}

      {data ? (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5">
            <StatCard
              label="Harga terakhir"
              value={fmtRupiah(data.price?.close)}
              sub={data.price?.date ? `Per ${fmtDate(data.price.date)}` : "Harga belum tersedia"}
              icon="ph:currency-circle-dollar-duotone"
            />
            <StatCard
              label="Perubahan 1D"
              value={fmtSignedPct(data.price?.change_1d_pct)}
              sub="Dibanding penutupan sebelumnya"
              icon="ph:trend-up-duotone"
              tone={toneFor(data.price?.change_1d_pct)}
            />
            <StatCard
              label="Total SID"
              value={data.profile.total_sid !== null ? fmtNumber(data.profile.total_sid) : "—"}
              sub={
                isCtBaseline
                  ? `Baseline CT (statis) · ${data.as_of.ct_baseline ?? "Sep 2026"}`
                  : data.data_quality.monthly_composition
                    ? "Snapshot KSEI bulanan"
                    : "Belum tersedia untuk emiten ini"
              }
              icon="ph:users-three-duotone"
            />
            <StatCard
              label="Free float est."
              value={fmtPct(freeFloat)}
              sub={
                data.profile.ct_free_float_pct != null
                  ? `CT ${fmtPct(data.profile.ct_free_float_pct)} · estimasi pemegang saham`
                  : "Estimasi dari pemegang saham pengendali & treasury"
              }
              icon="ph:arrows-out-line-horizontal-duotone"
              tone="primary"
            />
          </div>

          <div className="grid grid-cols-1 xl:grid-cols-[1.05fr_0.95fr] gap-4">
            <Card className="p-4 sm:p-5">
              <SectionTitle
                icon="ph:chart-donut-duotone"
                title="Komposisi kepemilikan"
                subtitle={displayComposition?.period_label ?? "Belum tersedia"}
                action={
                  <Badge
                    tone={
                      displayComposition?.basis === "ct_baseline_pct_history"
                        ? "primary"
                        : displayComposition?.basis === "monthly_ownership_metrics"
                          ? "primary"
                          : "warning"
                    }
                  >
                    {displayComposition?.basis === "ct_baseline_pct_history"
                      ? "Baseline CT (statis)"
                      : displayComposition?.basis === "monthly_ownership_metrics"
                        ? "KSEI"
                        : "Snapshot"}
                  </Badge>
                }
              />
              <div className="mt-4">
                {sortedComposition.length > 0 ? (
                  <Donut
                    items={sortedComposition}
                    centerLabel={largest?.label ?? "Total"}
                    centerValue={`${(largest?.pct ?? 0).toFixed(1)}%`}
                  />
                ) : (
                  <EmptyState
                    icon="ph:chart-donut-duotone"
                    title="Komposisi belum tersedia"
                    description="Tidak ada baris pemegang saham yang dapat diklasifikasikan."
                  />
                )}
              </div>
              <p className="mt-3 text-[10px] leading-relaxed text-[var(--md-sys-color-on-surface-variant)]">
                {displayComposition?.note ?? "Komposisi kepemilikan belum tersedia."}
              </p>
            </Card>

            <Card className="p-4 sm:p-5">
              <SectionTitle
                icon="ph:chart-line-duotone"
                title="Tren kepemilikan bulanan"
                subtitle={
                  history.length > 0
                    ? `${history.length} snapshot ${data.ct_history?.length ? "baseline CT" : "KSEI"} tersedia`
                    : "Snapshot bulanan belum tersedia"
                }
              />
              {history.length > 0 ? (
                <div className="mt-4 grid grid-cols-2 gap-2.5">
                  <TrendMini
                    label="Foreign Named"
                    value={history[history.length - 1].foreign_named_pct}
                    points={history.map((item) => item.foreign_named_pct)}
                    color="#3A7BD5"
                  />
                  <TrendMini
                    label="Foreign Hidden"
                    value={history[history.length - 1].foreign_hidden_pct}
                    points={history.map((item) => item.foreign_hidden_pct)}
                    color="#2A5BA0"
                  />
                  <TrendMini
                    label="Retail"
                    value={history[history.length - 1].retail_pct}
                    points={history.map((item) => item.retail_pct)}
                    color="#1DB87A"
                  />
                  <TrendMini
                    label="Lokal Non-Ritel"
                    value={history[history.length - 1].local_non_retail_pct}
                    points={history.map((item) => item.local_non_retail_pct)}
                    color="#8C6A00"
                  />
                  {history.some((item) => item.total_sid != null) ? (
                    <TrendMini
                      label="SID"
                      value={history[history.length - 1].total_sid ?? 0}
                      points={history
                        .map((item) => item.total_sid)
                        .filter((value): value is number => value != null)}
                      color="#8C5000"
                      format={(value) => fmtNumber(value)}
                    />
                  ) : null}
                </div>
              ) : (
                <div className="mt-4">
                  <EmptyState
                    icon="ph:chart-line-duotone"
                    title="Tren bulanan belum tersedia"
                    description="Emiten ini belum memiliki snapshot KSEI bulanan di database. Komposisi di samping memakai snapshot pemegang saham saat ini."
                  />
                </div>
              )}
            </Card>
          </div>

          <Card className="overflow-hidden">
            <div className="p-4 sm:p-5 border-b border-[var(--md-sys-color-outline-variant)]/60">
              <SectionTitle
                icon="ph:list-numbers-duotone"
                title={displayHolders ? "Pemegang saham >1% (Baseline CT, statis)" : "Pemegang saham tercatat"}
                subtitle={
                  displayHolders
                    ? "Perbandingan posisi Mei vs Jun · status perubahan kepemilikan"
                    : "Snapshot saat ini · delta kepemilikan per investor belum tersedia"
                }
                action={<Badge>{displayHolders?.length ?? data.holders.length} baris</Badge>}
              />
            </div>
            <div className="overflow-x-auto">
              {displayHolders ? (
                <table className="w-full min-w-[820px] text-left text-[11px]">
                  <thead className="bg-[var(--md-sys-color-surface-container-high)]/70 text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                    <tr>
                      <th className="px-4 py-2.5 font-bold">#</th>
                      <th className="px-4 py-2.5 font-bold">Nama</th>
                      <th className="px-4 py-2.5 font-bold">Tipe</th>
                      <th className="px-4 py-2.5 font-bold text-right">Mei (lot)</th>
                      <th className="px-4 py-2.5 font-bold text-right">Mei %</th>
                      <th className="px-4 py-2.5 font-bold text-right">Jun (lot)</th>
                      <th className="px-4 py-2.5 font-bold text-right">Jun %</th>
                      <th className="px-4 py-2.5 font-bold">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                    {displayHolders.map((holder, index) => (
                      <tr
                        key={`${holder.name}-${index}`}
                        className="hover:bg-[var(--md-sys-color-surface-container-high)]/40"
                      >
                        <td className="px-4 py-2.5 font-mono text-[var(--md-sys-color-on-surface-variant)]">
                          {index + 1}
                        </td>
                        <td className="px-4 py-2.5 font-medium text-[var(--md-sys-color-on-surface)] max-w-[320px]">
                          <span className="line-clamp-2">{holder.name}</span>
                        </td>
                        <td className="px-4 py-2.5">
                          <Badge tone="neutral">{holder.lf ?? "—"}</Badge>
                        </td>
                        <td className="px-4 py-2.5 text-right font-mono whitespace-nowrap">
                          {fmtLot(holder.sl_mei)}
                        </td>
                        <td className="px-4 py-2.5 text-right font-mono font-bold whitespace-nowrap">
                          {fmtPct(holder.pct_mei)}
                        </td>
                        <td className="px-4 py-2.5 text-right font-mono whitespace-nowrap">
                          {fmtLot(holder.sl_jun)}
                        </td>
                        <td className="px-4 py-2.5 text-right font-mono font-bold whitespace-nowrap">
                          {fmtPct(holder.pct_jun)}
                        </td>
                        <td className="px-4 py-2.5">
                          <HolderStatus status={holder.status} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <table className="w-full text-left text-[11px]">
                  <thead className="bg-[var(--md-sys-color-surface-container-high)]/70 text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                    <tr>
                      <th className="px-4 py-2.5 font-bold">#</th>
                      <th className="px-4 py-2.5 font-bold">Nama</th>
                      <th className="px-4 py-2.5 font-bold">Kategori</th>
                      <th className="px-4 py-2.5 font-bold text-right">Porsi</th>
                      <th className="px-4 py-2.5 font-bold">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                    {data.holders.map((holder, index) => (
                      <tr key={`${holder.name}-${index}`} className="hover:bg-[var(--md-sys-color-surface-container-high)]/40">
                        <td className="px-4 py-2.5 font-mono text-[var(--md-sys-color-on-surface-variant)]">
                          {index + 1}
                        </td>
                        <td className="px-4 py-2.5 font-medium text-[var(--md-sys-color-on-surface)] max-w-[360px]">
                          <span className="line-clamp-2">{holder.name}</span>
                        </td>
                        <td className="px-4 py-2.5">
                          <Badge tone={holder.category === "controlling" ? "warning" : "neutral"}>
                            {categoryLabel(holder.category)}
                          </Badge>
                        </td>
                        <td className="px-4 py-2.5 text-right font-mono font-bold text-[var(--md-sys-color-on-surface)]">
                          {fmtPct(holder.pct, 3)}
                        </td>
                        <td className="px-4 py-2.5">
                          {holder.is_controlling ? (
                            <Badge tone="primary">Pengendali</Badge>
                          ) : (
                            <span className="text-[10px] text-[var(--md-sys-color-on-surface-variant)]">—</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </Card>

          <div className="space-y-4">
            <Card className="p-4 sm:p-5">
              <SectionTitle
                icon="ph:arrows-left-right-duotone"
                title="Transaksi T5"
                subtitle={
                  data.t5_summary
                    ? `${data.t5_summary.count} transaksi · ${data.t5_summary.buy_count} beli / ${data.t5_summary.sell_count} jual`
                    : "Transaksi besar per emiten"
                }
                action={
                  data.t5_summary && data.t5_summary.count > 0 ? (
                    <Badge tone={data.t5_summary.net_value_m >= 0 ? "up" : "down"}>
                      Net {data.t5_summary.net_value_m >= 0 ? "+" : ""}
                      {fmtNumber(data.t5_summary.net_value_m, 2)} M
                    </Badge>
                  ) : null
                }
              />
              {transactions.length > 0 ? (
                <div className="mt-4 max-h-[460px] overflow-auto rounded-xl border border-[var(--md-sys-color-outline-variant)]/50">
                  <table className="w-full min-w-[900px] text-left text-[11px]">
                    <thead className="sticky top-0 z-10 bg-[var(--md-sys-color-surface-container-high)] text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                      <tr>
                        <th className="px-3 py-2.5 font-bold">Tanggal</th>
                        <th className="px-3 py-2.5 font-bold">Pemegang Saham</th>
                        <th className="px-3 py-2.5 font-bold">Broker</th>
                        <th className="px-3 py-2.5 font-bold">Aksi</th>
                        <th className="px-3 py-2.5 font-bold text-right">Lot</th>
                        <th className="px-3 py-2.5 font-bold text-right">Value (M)</th>
                        <th className="px-3 py-2.5 font-bold text-right">Lot Setelah</th>
                        <th className="px-3 py-2.5 font-bold text-right">% Kepemilikan</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                      {transactions.map((tx, index) => {
                        const action = (tx.action ?? "").toUpperCase();
                        const lot = tx.change_lot ?? 0;
                        return (
                          <tr
                            key={`${tx.date}-${tx.broker}-${tx.name}-${index}`}
                            className="hover:bg-[var(--md-sys-color-surface-container-high)]/40"
                          >
                            <td className="px-3 py-2.5 font-mono whitespace-nowrap">{tx.date ?? "—"}</td>
                            <td className="px-3 py-2.5 max-w-[260px]">
                              <span className="line-clamp-2">{tx.name ?? "—"}</span>
                            </td>
                            <td className="px-3 py-2.5 font-mono">{tx.broker ?? "—"}</td>
                            <td className="px-3 py-2.5">
                              <Badge tone={action === "BUY" ? "up" : action === "SELL" ? "down" : "neutral"}>
                                {action || "—"}
                              </Badge>
                            </td>
                            <td
                              className={`px-3 py-2.5 text-right font-mono font-bold whitespace-nowrap ${
                                lot > 0 ? "text-emerald-500" : lot < 0 ? "text-rose-500" : ""
                              }`}
                            >
                              {lot > 0 ? "+" : lot < 0 ? "-" : ""}
                              {fmtLot(Math.abs(lot))}
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono whitespace-nowrap">
                              {tx.value_m != null ? `${fmtNumber(tx.value_m, 2)} M` : "—"}
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono whitespace-nowrap">
                              {fmtLot(tx.lot_after)}
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono whitespace-nowrap">
                              {fmtPct(tx.pct_juli)}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="mt-4">
                  <EmptyState
                    icon="ph:receipt-duotone"
                    title="Belum ada transaksi T5 untuk emiten ini"
                    description="Baseline CT tidak memuat transaksi T5 untuk emiten ini. Tidak ada data sintetis yang ditampilkan."
                  />
                </div>
              )}
            </Card>

            <Card className="p-4 sm:p-5">
              <SectionTitle
                icon="ph:database-duotone"
                title="Kualitas & cakupan data"
                subtitle="Yang tersedia dan yang belum tersedia"
              />
              <div className="mt-4 space-y-2.5">
                <DataNote tone={isCtBaseline ? "info" : data.data_quality.monthly_composition ? "info" : "warning"}>
                  <ul className="list-disc pl-4 space-y-1">
                    {data.data_quality.notes.map((note) => (
                      <li key={note}>{note}</li>
                    ))}
                  </ul>
                </DataNote>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 text-[10px] font-mono">
                  <QualityRow label="Snapshot pemegang saham" ok={(displayHolders?.length ?? data.holders.length) > 0} />
                  <QualityRow label="Komposisi bulanan" ok={data.data_quality.monthly_composition || Boolean(data.ct_composition)} />
                  <QualityRow label="Periodized holdings" ok={data.data_quality.periodized_holdings} />
                  <QualityRow label="Transaksi T5" ok={data.data_quality.t5_transactions} />
                  <QualityRow label="Riwayat SID" ok={Boolean(data.data_quality.sid_history)} />
                  <QualityRow label="Baseline CT (statis)" ok={isCtBaseline} />
                  <QualityRow label="Market cap" ok={data.data_quality.market_cap} />
                  <QualityRow label="G/L portofolio" ok={false} />
                </div>
              </div>
            </Card>
          </div>
        </>
      ) : null}
    </div>
  );
}

function TrendMini({
  label,
  value,
  points,
  color,
  format,
}: {
  label: string;
  value: number;
  points: number[];
  color: string;
  format?: (value: number) => string;
}) {
  return (
    <div className="rounded-xl border border-[var(--md-sys-color-outline-variant)]/50 bg-[var(--md-sys-color-surface-container-high)]/45 p-3">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[9px] font-mono font-bold uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
          {label}
        </span>
        <span className="text-[11px] font-mono font-bold" style={{ color }}>
          {(format ?? fmtPct)(value)}
        </span>
      </div>
      <div className="mt-2">
        <MiniLine points={points} color={color} width={130} height={36} />
      </div>
    </div>
  );
}

function fmtLot(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  const abs = Math.abs(value);
  const sign = value < 0 ? "-" : "";
  if (abs >= 1_000_000) return `${sign}${(abs / 1_000_000).toFixed(1)} jt`;
  if (abs >= 1_000) return `${sign}${(abs / 1_000).toFixed(0)}k`;
  return `${sign}${fmtNumber(abs)}`;
}

function HolderStatus({ status }: { status: string | null }) {
  const normalized = (status ?? "").toLowerCase();
  if (normalized === "new") return <Badge tone="up">Baru</Badge>;
  if (normalized === "out") return <Badge tone="down">Keluar</Badge>;
  if (normalized === "both") return <Badge tone="neutral">Tetap</Badge>;
  return <span className="text-[10px] text-[var(--md-sys-color-on-surface-variant)]">—</span>;
}

function QualityRow({ label, ok }: { label: string; ok: boolean }) {
  return (
    <div className="flex items-center gap-1.5 rounded-md border border-[var(--md-sys-color-outline-variant)]/50 px-2 py-1.5">
      <Icon
        icon={ok ? "ph:check-circle-duotone" : "ph:minus-circle-duotone"}
        width="13"
        className={ok ? "text-emerald-500" : "text-[var(--md-sys-color-on-surface-variant)]"}
      />
      <span className="text-[var(--md-sys-color-on-surface-variant)]">{label}</span>
    </div>
  );
}

"use client";

import React, { useDeferredValue, useMemo, useState } from "react";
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
  basis: "monthly_ownership_metrics" | "company_shareholders_snapshot";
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

interface MonthlyPoint {
  period_label: string;
  period_date: string;
  total_sid: number;
  sid_change_mom: number;
  sid_change_pct: number;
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
    shares_outstanding: number | null;
    free_float_pct: number | null;
    total_sid: number | null;
    avg_retail_shares: number | null;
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
  holders: Holder[];
  data_quality: {
    monthly_composition: boolean;
    periodized_holdings: boolean;
    t5_transactions: boolean;
    market_cap: boolean;
    notes: string[];
  };
  as_of: {
    price: string | null;
    monthly: string | null;
    shareholders: string;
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
  const [ticker, setTicker] = useState("BBCA");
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

  const sortedComposition = useMemo(() => {
    if (!data) return [];
    return [...data.composition.items].sort((a, b) => b.pct - a.pct);
  }, [data]);

  const largest = sortedComposition[0];
  const history = data?.history ?? [];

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
              <Badge tone={data?.data_quality.monthly_composition ? "up" : "warning"}>
                {data?.data_quality.monthly_composition ? "KSEI bulanan" : "Snapshot pemegang saham"}
              </Badge>
              <span className="text-[10px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                {data?.as_of.monthly
                  ? `KSEI ${fmtDate(data.as_of.monthly)}`
                  : "Snapshot saat ini"}
              </span>
            </div>
            <h2 className="text-lg sm:text-2xl font-extrabold tracking-tight mt-2 truncate">
              {data?.name ?? "Memuat emiten..."}
            </h2>
            <p className="text-[11px] text-[var(--md-sys-color-on-surface-variant)] mt-0.5">
              {data?.sector ?? "—"} · {data?.summary.holder_count ?? 0} baris pemegang saham tercatat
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
                data.data_quality.monthly_composition
                  ? "Snapshot KSEI bulanan"
                  : "Belum tersedia untuk emiten ini"
              }
              icon="ph:users-three-duotone"
            />
            <StatCard
              label="Free float est."
              value={fmtPct(data.profile.free_float_pct)}
              sub="Estimasi dari pemegang saham pengendali & treasury"
              icon="ph:arrows-out-line-horizontal-duotone"
              tone="primary"
            />
          </div>

          <div className="grid grid-cols-1 xl:grid-cols-[1.05fr_0.95fr] gap-4">
            <Card className="p-4 sm:p-5">
              <SectionTitle
                icon="ph:chart-donut-duotone"
                title="Komposisi kepemilikan"
                subtitle={data.composition.period_label}
                action={
                  <Badge tone={data.composition.basis === "monthly_ownership_metrics" ? "primary" : "warning"}>
                    {data.composition.basis === "monthly_ownership_metrics" ? "KSEI" : "Snapshot"}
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
                {data.composition.note}
              </p>
            </Card>

            <Card className="p-4 sm:p-5">
              <SectionTitle
                icon="ph:chart-line-duotone"
                title="Tren kepemilikan bulanan"
                subtitle={
                  history.length > 0
                    ? `${history.length} snapshot tersedia`
                    : "Snapshot KSEI bulanan belum tersedia"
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
                title="Pemegang saham tercatat"
                subtitle="Snapshot saat ini · delta kepemilikan per investor belum tersedia"
                action={<Badge>{data.holders.length} baris</Badge>}
              />
            </div>
            <div className="overflow-x-auto">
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
            </div>
          </Card>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Card className="p-4 sm:p-5">
              <SectionTitle
                icon="ph:arrows-left-right-duotone"
                title="Transaksi T5"
                subtitle="Transaksi besar per emiten"
              />
              <div className="mt-4">
                <EmptyState
                  icon="ph:receipt-duotone"
                  title="Transaksi T5 belum tersedia"
                  description="Read layer InvestOwl belum memiliki tabel transaksi T5. Halaman ini tidak menampilkan data sintetis atau data pihak ketiga."
                />
              </div>
            </Card>

            <Card className="p-4 sm:p-5">
              <SectionTitle
                icon="ph:database-duotone"
                title="Kualitas & cakupan data"
                subtitle="Yang tersedia dan yang belum tersedia"
              />
              <div className="mt-4 space-y-2.5">
                <DataNote tone={data.data_quality.monthly_composition ? "info" : "warning"}>
                  <ul className="list-disc pl-4 space-y-1">
                    {data.data_quality.notes.map((note) => (
                      <li key={note}>{note}</li>
                    ))}
                  </ul>
                </DataNote>
                <div className="grid grid-cols-2 gap-2 text-[10px] font-mono">
                  <QualityRow label="Snapshot pemegang saham" ok={data.holders.length > 0} />
                  <QualityRow label="Komposisi KSEI" ok={data.data_quality.monthly_composition} />
                  <QualityRow label="Periodized holdings" ok={data.data_quality.periodized_holdings} />
                  <QualityRow label="Transaksi T5" ok={data.data_quality.t5_transactions} />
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
}: {
  label: string;
  value: number;
  points: number[];
  color: string;
}) {
  return (
    <div className="rounded-xl border border-[var(--md-sys-color-outline-variant)]/50 bg-[var(--md-sys-color-surface-container-high)]/45 p-3">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[9px] font-mono font-bold uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
          {label}
        </span>
        <span className="text-[11px] font-mono font-bold" style={{ color }}>
          {fmtPct(value)}
        </span>
      </div>
      <div className="mt-2">
        <MiniLine points={points} color={color} width={130} height={36} />
      </div>
    </div>
  );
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

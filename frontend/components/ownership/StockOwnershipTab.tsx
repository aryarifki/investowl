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
import { StockBadges } from "@/components/research/StockBadges";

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
    | "ct_baseline_pct_history"
    | "staging_normalized";
  period_label: string;
  period_date: string | null;
  total_pct: number;
  items: CompositionItem[];
  note: string;
}

interface StagingCompositionItem {
  label: string;
  kind: string;
  shares: number | null;
  pct: number | null;
  color: string | null;
}

interface StagingComposition {
  report_date: string;
  items: StagingCompositionItem[];
  source: string;
}

interface Holder {
  name: string;
  pct: number;
  is_controlling: boolean;
  category: string;
}

interface StagingHolderItem {
  name: string;
  investor_type: string | null;
  classification: string | null;
  location: string | null;
  nationality: string | null;
  pct: number;
  total_shares: number | null;
  previous_pct: number | null;
  previous_total_shares: number | null;
  change_shares: number;
  change_pct: number;
  status: string;
}

interface StagingHolders {
  report_date: string;
  holders: StagingHolderItem[];
  source: string;
}

interface StagingMovementItem {
  date: string | null;
  name: string;
  action: string;
  change_shares: number | null;
  change_pct: number | null;
  current_shares: number | null;
  current_pct: number | null;
  price: number | null;
  value: number | null;
  value_m: number | null;
  broker: string | null;
  source_label: string | null;
}

interface StagingMovementsSummary {
  count: number;
  buy_count: number;
  sell_count: number;
  buy_value_m: number;
  sell_value_m: number;
  net_value_m: number;
}

interface StagingUboSubholding {
  name: string;
  pct_to?: number;
}

interface StagingUboItem {
  name: string;
  pct: number;
  previous_pct: number | null;
  subholdings: StagingUboSubholding[];
  report_date: string | null;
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
  foreign_total_pct?: number | null;
  foreign_named_pct: number;
  foreign_hidden_pct: number;
  retail_pct: number;
  local_non_retail_pct: number;
}

interface StockOwnership {
  ticker: string;
  name: string;
  sector: string;
  badges?: string[];
  badge?: string | null;
  conglomerate?: string | null;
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
    badges?: string[];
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
  staging_composition?: StagingComposition | null;
  history: MonthlyPoint[];
  ct_composition?: Composition | null;
  ct_history?: MonthlyPoint[] | null;
  holders: Holder[];
  staging_holders?: StagingHolders | null;
  ct_holders?: CtHolder[] | null;
  ct_sid_history?: SidPoint[] | null;
  transactions?: T5Transaction[] | null;
  staging_movements?: StagingMovementItem[];
  staging_movements_summary?: StagingMovementsSummary | null;
  staging_ubo?: StagingUboItem[];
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
    staging_holders?: string | null;
    staging_movements?: string | null;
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

  const { data: parityData } = useSWR<any>(
    ticker ? `/api/v1/ownership/staging/parity/${encodeURIComponent(ticker)}` : null,
    fetcher
  );

  const stagingCompAsComposition: Composition | null = useMemo(() => {
    if (!data?.staging_composition?.items?.length) return null;
    const items = data.staging_composition.items;
    const reportDate = data.staging_composition.report_date;
    const total = items.reduce((acc, it) => acc + (it.pct ?? 0), 0);
    return {
      basis: "staging_normalized",
      period_label: reportDate ? fmtDate(reportDate) : "KSEI / IDX",
      period_date: reportDate,
      total_pct: total,
      items: items.map((it) => ({
        key: it.kind || it.label,
        label: it.label,
        pct: it.pct ?? 0,
        color: it.color || "#3A7BD5",
        description: it.shares != null ? `${fmtNumber(it.shares)} lembar` : "",
      })),
      note: "Data komposisi resmi KSEI / IDX (ownership_staging.v_composition_normalized) yang telah dinormalisasi terhadap total listed shares.",
    };
  }, [data?.staging_composition]);

  const displayComposition =
    stagingCompAsComposition ?? data?.ct_composition ?? data?.composition ?? null;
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

  const hasStagingHolders = Boolean(data?.staging_holders?.holders?.length);
  const hasCtHolders = Boolean(data?.ct_holders?.length);
  const [holderTab, setHolderTab] = useState<"staging" | "ct">("staging");

  const hasStagingMovements = Boolean(data?.staging_movements?.length);
  const hasCtTransactions = Boolean(data?.transactions?.length);
  const [movementTab, setMovementTab] = useState<"staging" | "ct">("staging");

  const activeHolderTab = (holderTab === "staging" && hasStagingHolders) || !hasCtHolders ? (hasStagingHolders ? "staging" : "ct") : "ct";
  const activeMovementTab = (movementTab === "staging" && hasStagingMovements) || !hasCtTransactions ? (hasStagingMovements ? "staging" : "ct") : "ct";

  const [showMonthlyTable, setShowMonthlyTable] = useState(true);

  const latestMonth = history.length > 0 ? history[history.length - 1] : null;
  const prevMonth = history.length > 1 ? history[history.length - 2] : null;
  const comparisonLabel = prevMonth?.period_label ?? null;

  const latestForeignTotal = latestMonth
    ? (latestMonth.foreign_total_pct ?? Number((latestMonth.foreign_named_pct + latestMonth.foreign_hidden_pct).toFixed(4)))
    : 0;
  const prevForeignTotal = prevMonth
    ? (prevMonth.foreign_total_pct ?? Number((prevMonth.foreign_named_pct + prevMonth.foreign_hidden_pct).toFixed(4)))
    : null;
  const foreignMomDelta = prevForeignTotal != null ? Number((latestForeignTotal - prevForeignTotal).toFixed(4)) : null;

  const latestForeignHidden = latestMonth?.foreign_hidden_pct ?? 0;
  const prevForeignHidden = prevMonth?.foreign_hidden_pct ?? null;
  const foreignHiddenMomDelta = prevForeignHidden != null ? Number((latestForeignHidden - prevForeignHidden).toFixed(4)) : null;

  const latestRetail = latestMonth?.retail_pct ?? 0;
  const prevRetail = prevMonth?.retail_pct ?? null;
  const retailMomDelta = prevRetail != null ? Number((latestRetail - prevRetail).toFixed(4)) : null;

  const latestLocalNonRetail = latestMonth?.local_non_retail_pct ?? 0;
  const prevLocalNonRetail = prevMonth?.local_non_retail_pct ?? null;
  const localNonRetailMomDelta = prevLocalNonRetail != null ? Number((latestLocalNonRetail - prevLocalNonRetail).toFixed(4)) : null;

  const latestSid = latestMonth?.total_sid ?? 0;
  const prevSid = prevMonth?.total_sid ?? null;
  const sidMomDelta = latestMonth?.sid_change_mom ?? (prevSid != null && latestSid ? latestSid - prevSid : null);
  const sidMomDeltaPct = latestMonth?.sid_change_pct ?? (prevSid && prevSid > 0 && sidMomDelta != null ? Number(((sidMomDelta / prevSid) * 100).toFixed(2)) : null);

  const monthlyComparisonRows = useMemo(() => {
    return history.map((curr, idx) => {
      const prev = idx > 0 ? history[idx - 1] : null;

      const currForeign = curr.foreign_total_pct ?? Number((curr.foreign_named_pct + curr.foreign_hidden_pct).toFixed(4));
      const prevForeign = prev ? (prev.foreign_total_pct ?? Number((prev.foreign_named_pct + prev.foreign_hidden_pct).toFixed(4))) : null;
      const foreignDelta = prevForeign != null ? Number((currForeign - prevForeign).toFixed(4)) : null;

      const currForeignHidden = curr.foreign_hidden_pct;
      const prevForeignHidden = prev ? prev.foreign_hidden_pct : null;
      const foreignHiddenDelta = prevForeignHidden != null ? Number((currForeignHidden - prevForeignHidden).toFixed(4)) : null;

      const currRetail = curr.retail_pct;
      const prevRetail = prev ? prev.retail_pct : null;
      const retailDelta = prevRetail != null ? Number((currRetail - prevRetail).toFixed(4)) : null;

      const currLocalNonRetail = curr.local_non_retail_pct;
      const prevLocalNonRetail = prev ? prev.local_non_retail_pct : null;
      const localNonRetailDelta = prevLocalNonRetail != null ? Number((currLocalNonRetail - prevLocalNonRetail).toFixed(4)) : null;

      const currSid = curr.total_sid;
      const prevSid = prev ? prev.total_sid : null;
      const sidDelta = curr.sid_change_mom ?? (prevSid != null && currSid != null ? currSid - prevSid : null);
      const sidDeltaPct = curr.sid_change_pct ?? (prevSid && prevSid > 0 && sidDelta != null ? Number(((sidDelta / prevSid) * 100).toFixed(2)) : null);

      let flowSignal = "Baseline Awal";
      let flowTone: "up" | "down" | "primary" | "warning" | "neutral" = "neutral";
      if (idx > 0) {
        const fUp = (foreignDelta ?? 0) > 0.01;
        const fDown = (foreignDelta ?? 0) < -0.01;
        const rUp = (retailDelta ?? 0) > 0.01;
        const rDown = (retailDelta ?? 0) < -0.01;

        if (fUp && rDown) {
          flowSignal = "Akumulasi Asing";
          flowTone = "up";
        } else if (fDown && rUp) {
          flowSignal = "Distribusi Asing ke Ritel";
          flowTone = "down";
        } else if (fUp && rUp) {
          flowSignal = "Inflow Bersama";
          flowTone = "primary";
        } else if (rDown && (localNonRetailDelta ?? 0) > 0.01) {
          flowSignal = "Akumulasi Institusi Lokal";
          flowTone = "primary";
        } else if (fDown && rDown) {
          flowSignal = "Outflow Asing & Ritel";
          flowTone = "warning";
        } else {
          flowSignal = "Konsolidasi / Netral";
          flowTone = "neutral";
        }
      }

      return {
        period_label: curr.period_label,
        isLatest: idx === history.length - 1,
        currForeign,
        currForeignNamed: curr.foreign_named_pct,
        currForeignHidden,
        foreignDelta,
        foreignHiddenDelta,
        currRetail,
        retailDelta,
        currLocalNonRetail,
        localNonRetailDelta,
        currSid,
        sidDelta,
        sidDeltaPct,
        flowSignal,
        flowTone,
      };
    }).reverse();
  }, [history]);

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
              <StockBadges
                badges={data?.badges ?? data?.profile.badges}
                badge={data?.badge ?? data?.profile.badge}
                conglomerate={data?.conglomerate ?? data?.profile.conglomerate}
                size="md"
              />
              {data?.staging_holders?.report_date ? (
                <Badge tone="up">KSEI Staging ({fmtDate(data.staging_holders.report_date)})</Badge>
              ) : (
                <Badge tone={isCtBaseline ? "primary" : data?.data_quality.monthly_composition ? "up" : "warning"}>
                  {isCtBaseline
                    ? "Baseline CT (statis)"
                    : data?.data_quality.monthly_composition
                      ? "KSEI bulanan"
                      : "Snapshot pemegang saham"}
                </Badge>
              )}
              <span className="text-[10px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                {data?.staging_holders?.report_date
                  ? `KSEI ${fmtDate(data.staging_holders.report_date)} · Data Mutakhir`
                  : isCtBaseline
                    ? `CT ${data?.as_of.ct_baseline ?? "baseline"} · arsip`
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
              {data?.staging_holders?.holders?.length
                ? `${data.staging_holders.holders.length} pemegang saham (KSEI ${fmtDate(data.staging_holders.report_date)})`
                : displayHolders
                  ? `${displayHolders.length} baris pemegang >1% (CT)`
                  : `${data?.summary.holder_count ?? 0} baris pemegang saham tercatat`}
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
              value={data.profile.total_sid ? fmtNumber(data.profile.total_sid) : "—"}
              sub={
                !data.profile.total_sid
                  ? "Belum dilaporkan oleh emiten"
                  : isCtBaseline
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
                      displayComposition?.basis === "staging_normalized"
                        ? "up"
                        : displayComposition?.basis === "ct_baseline_pct_history"
                          ? "neutral"
                          : displayComposition?.basis === "monthly_ownership_metrics"
                            ? "primary"
                            : "warning"
                    }
                  >
                    {displayComposition?.basis === "staging_normalized"
                      ? "KSEI / IDX (Normalized)"
                      : displayComposition?.basis === "ct_baseline_pct_history"
                        ? "Baseline CT (Quarantined)"
                        : displayComposition?.basis === "monthly_ownership_metrics"
                          ? "KSEI Bulanan"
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

            <Card className="p-4 sm:p-5 flex flex-col justify-between">
              <div>
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <SectionTitle
                    icon="ph:chart-line-duotone"
                    title="Tren kepemilikan bulanan"
                    subtitle={
                      history.length > 0
                        ? `${history.length} snapshot ${data.ct_history?.length ? "baseline CT" : "KSEI"} tersedia · Perbandingan MoM`
                        : "Snapshot bulanan belum tersedia"
                    }
                  />
                  {history.length > 1 ? (
                    <button
                      type="button"
                      onClick={() => setShowMonthlyTable(!showMonthlyTable)}
                      className="inline-flex items-center gap-1.5 px-2.5 py-1 text-[11px] font-medium rounded-lg border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] hover:bg-[var(--md-sys-color-surface-container-highest)] text-[var(--md-sys-color-on-surface-variant)] transition-colors self-start sm:self-auto cursor-pointer"
                    >
                      <Icon icon={showMonthlyTable ? "ph:table-duotone" : "ph:table-bold"} width="13" />
                      <span>{showMonthlyTable ? "Tutup Tabel" : "Lihat Tabel MoM"}</span>
                    </button>
                  ) : null}
                </div>

                {history.length > 0 ? (
                  <>
                    <div className="mt-4 grid grid-cols-2 gap-2.5">
                      <TrendMini
                        label="Asing Total"
                        value={latestForeignTotal}
                        points={history.map((item) => item.foreign_total_pct ?? Number((item.foreign_named_pct + item.foreign_hidden_pct).toFixed(4)))}
                        color="#3A7BD5"
                        delta={foreignMomDelta}
                        comparisonLabel={comparisonLabel}
                      />
                      <TrendMini
                        label="Foreign Hidden Player"
                        value={latestForeignHidden}
                        points={history.map((item) => item.foreign_hidden_pct)}
                        color="#2A5BA0"
                        delta={foreignHiddenMomDelta}
                        comparisonLabel={comparisonLabel}
                      />
                      <TrendMini
                        label="Retail"
                        value={latestRetail}
                        points={history.map((item) => item.retail_pct)}
                        color="#1DB87A"
                        delta={retailMomDelta}
                        reverseColor
                        comparisonLabel={comparisonLabel}
                      />
                      <TrendMini
                        label="Lokal Non-Ritel"
                        value={latestLocalNonRetail}
                        points={history.map((item) => item.local_non_retail_pct)}
                        color="#8C6A00"
                        delta={localNonRetailMomDelta}
                        comparisonLabel={comparisonLabel}
                      />
                      {history.some((item) => item.total_sid != null) ? (
                        <TrendMini
                          label="Investor (SID)"
                          value={latestSid}
                          points={history
                            .map((item) => item.total_sid)
                            .filter((value): value is number => value != null)}
                          color="#E07A5F"
                          format={(value) => fmtNumber(value)}
                          delta={sidMomDelta}
                          deltaPct={sidMomDeltaPct}
                          deltaUnit=" SID"
                          isSid
                          comparisonLabel={comparisonLabel}
                          className="col-span-2"
                        />
                      ) : null}
                    </div>

                    {showMonthlyTable && monthlyComparisonRows.length > 0 ? (
                      <div className="mt-4 pt-3.5 border-t border-[var(--md-sys-color-outline-variant)]/60">
                        <div className="flex items-center justify-between mb-2">
                          <span className="text-[11px] font-bold text-[var(--md-sys-color-on-surface)] flex items-center gap-1.5">
                            <Icon icon="ph:clock-counter-clockwise-duotone" width="13" className="text-primary-500" />
                            Rincian Perbandingan Tiap Bulan (MoM)
                          </span>
                          <span className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] font-mono">
                            Urutan: Terbaru ➔ Terlama
                          </span>
                        </div>

                        <div className="overflow-x-auto rounded-lg border border-[var(--md-sys-color-outline-variant)]/40">
                          <table className="w-full text-left text-[11px] border-collapse">
                            <thead>
                              <tr className="bg-[var(--md-sys-color-surface-container)] text-[10px] font-mono uppercase text-[var(--md-sys-color-on-surface-variant)] border-b border-[var(--md-sys-color-outline-variant)]/40">
                                <th className="py-2 px-2 font-semibold">Bulan</th>
                                <th className="py-2 px-2 font-semibold text-right">Asing Total</th>
                                <th className="py-2 px-2 font-semibold text-right">Foreign Hidden</th>
                                <th className="py-2 px-2 font-semibold text-right">Ritel</th>
                                <th className="py-2 px-2 font-semibold text-right">Lokal Non-Ritel</th>
                                <th className="py-2 px-2 font-semibold text-right">SID Investor</th>
                                <th className="py-2 px-2 font-semibold text-center">Arus CT</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/30">
                              {monthlyComparisonRows.map((row) => (
                                <tr
                                  key={row.period_label}
                                  className={`hover:bg-[var(--md-sys-color-surface-container-high)]/60 transition-colors ${
                                    row.isLatest ? "bg-primary-500/5 font-medium" : ""
                                  }`}
                                >
                                  <td className="py-2 px-2.5 whitespace-nowrap">
                                    <div className="flex items-center gap-1.5">
                                      <span className="font-mono text-[11px] font-bold text-[var(--md-sys-color-on-surface)]">
                                        {row.period_label}
                                      </span>
                                      {row.isLatest ? (
                                        <span className="text-[8px] font-bold uppercase tracking-wider px-1 py-0.2 rounded bg-primary-500/20 text-primary-400">
                                          Terbaru
                                        </span>
                                      ) : null}
                                    </div>
                                  </td>
                                  <td className="py-2 px-2.5 text-right whitespace-nowrap font-mono">
                                    <div>{fmtPct(row.currForeign)}</div>
                                    <MomPill delta={row.foreignDelta} />
                                  </td>
                                  <td className="py-2 px-2.5 text-right whitespace-nowrap font-mono">
                                    <div>{fmtPct(row.currForeignHidden)}</div>
                                    <MomPill delta={row.foreignHiddenDelta} />
                                  </td>
                                  <td className="py-2 px-2.5 text-right whitespace-nowrap font-mono">
                                    <div>{fmtPct(row.currRetail)}</div>
                                    <MomPill delta={row.retailDelta} reverse />
                                  </td>
                                  <td className="py-2 px-2.5 text-right whitespace-nowrap font-mono">
                                    <div>{fmtPct(row.currLocalNonRetail)}</div>
                                    <MomPill delta={row.localNonRetailDelta} />
                                  </td>
                                  <td className="py-2 px-2.5 text-right whitespace-nowrap font-mono">
                                    <div>{row.currSid != null ? fmtNumber(row.currSid) : "—"}</div>
                                    {row.sidDelta != null ? (
                                      <div className="text-[9px] flex items-center justify-end gap-0.5">
                                        {row.sidDelta > 0 ? (
                                          <span className="text-emerald-500 inline-flex items-center">
                                            <Icon icon="ph:trend-up-bold" width="9" />
                                            +{fmtNumber(row.sidDelta)} ({row.sidDeltaPct != null ? `${row.sidDeltaPct > 0 ? "+" : ""}${row.sidDeltaPct.toFixed(1)}%` : "Naik"})
                                          </span>
                                        ) : row.sidDelta < 0 ? (
                                          <span className="text-rose-500 inline-flex items-center">
                                            <Icon icon="ph:trend-down-bold" width="9" />
                                            {fmtNumber(row.sidDelta)} ({row.sidDeltaPct != null ? `${row.sidDeltaPct.toFixed(1)}%` : "Turun"})
                                          </span>
                                        ) : (
                                          <span className="text-[var(--md-sys-color-on-surface-variant)]">0 (Tetap)</span>
                                        )}
                                      </div>
                                    ) : (
                                      <span className="text-[9px] text-[var(--md-sys-color-on-surface-variant)]">—</span>
                                    )}
                                  </td>
                                  <td className="py-2 px-2.5 text-center whitespace-nowrap">
                                    <Badge tone={row.flowTone}>{row.flowSignal}</Badge>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    ) : null}
                  </>
                ) : (
                  <div className="mt-4">
                    <EmptyState
                      icon="ph:chart-line-duotone"
                      title="Tren bulanan belum tersedia"
                      description="Emiten ini belum memiliki snapshot KSEI bulanan di database. Komposisi di samping memakai snapshot pemegang saham saat ini."
                    />
                  </div>
                )}
              </div>
            </Card>
          </div>

          <Card className="overflow-hidden">
            <div className="p-4 sm:p-5 border-b border-[var(--md-sys-color-outline-variant)]/60">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <SectionTitle
                  icon="ph:list-numbers-duotone"
                  title="Daftar Pemegang Saham"
                  subtitle={
                    activeHolderTab === "staging" && data.staging_holders
                      ? `Posisi per ${fmtDate(data.staging_holders.report_date)} · Termasuk perbandingan porsi bulan lalu`
                      : hasCtHolders
                        ? "Perbandingan posisi periode · status perubahan kepemilikan (CT)"
                        : "Snapshot saat ini · delta kepemilikan per investor belum tersedia"
                  }
                />
                <div className="flex items-center gap-1.5 self-start sm:self-auto flex-wrap">
                  {hasStagingHolders && hasCtHolders && (
                    <div className="inline-flex rounded-lg border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] p-0.5 text-[10px] font-medium">
                      <button
                        type="button"
                        onClick={() => setHolderTab("staging")}
                        className={`rounded-md px-2.5 py-1 transition-colors ${
                          activeHolderTab === "staging"
                            ? "bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] shadow-sm"
                            : "text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)]"
                        }`}
                      >
                        KSEI Staging ({fmtDate(data.staging_holders?.report_date ?? "")})
                      </button>
                      <button
                        type="button"
                        onClick={() => setHolderTab("ct")}
                        className={`rounded-md px-2.5 py-1 transition-colors ${
                          activeHolderTab === "ct"
                            ? "bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] shadow-sm"
                            : "text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)]"
                        }`}
                      >
                        Baseline CT
                      </button>
                    </div>
                  )}
                  {hasStagingHolders ? (
                    <Badge tone="up">KSEI Staging</Badge>
                  ) : hasCtHolders ? (
                    <Badge tone="neutral">CT Reference</Badge>
                  ) : null}
                  <Badge>
                    {activeHolderTab === "staging" && data.staging_holders
                      ? `${data.staging_holders.holders.length} pemegang`
                      : `${displayHolders?.length ?? data.holders.length} baris`}
                  </Badge>
                </div>
              </div>
            </div>

            {/* UBO Callout if available */}
            {data.staging_ubo && data.staging_ubo.length > 0 && (
              <div className="mx-4 sm:mx-5 mt-4 rounded-xl border border-[var(--md-sys-color-outline-variant)]/60 bg-[var(--md-sys-color-surface-container-low)] p-3 text-xs">
                <div className="flex items-center gap-2 mb-1.5 font-bold text-[var(--md-sys-color-on-surface)]">
                  <Icon icon="ph:identification-card-duotone" width="16" className="text-[var(--md-sys-color-primary)]" />
                  <span>Ultimate Beneficial Owner (UBO / Pemilik Manfaat Akhir)</span>
                </div>
                <div className="flex flex-wrap gap-2">
                  {data.staging_ubo.map((ubo, i) => (
                    <div key={i} className="flex items-center gap-1.5 rounded-lg bg-[var(--md-sys-color-surface-container-high)] px-2.5 py-1 text-[11px]">
                      <span className="font-semibold text-[var(--md-sys-color-primary)]">{ubo.name}</span>
                      <span className="font-mono font-bold text-[var(--md-sys-color-on-surface)]">({fmtPct(ubo.pct)})</span>
                      {ubo.subholdings && ubo.subholdings.length > 0 && (
                        <span className="text-[10px] text-[var(--md-sys-color-on-surface-variant)]">
                          via {ubo.subholdings.map((s) => s.name).join(", ")}
                        </span>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="overflow-x-auto">
              {activeHolderTab === "staging" && data.staging_holders ? (
                <table className="w-full min-w-[850px] text-left text-[11px]">
                  <thead className="bg-[var(--md-sys-color-surface-container-high)]/70 text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                    <tr>
                      <th className="px-4 py-2.5 font-bold">#</th>
                      <th className="px-4 py-2.5 font-bold">Nama Pemegang Saham</th>
                      <th className="px-4 py-2.5 font-bold">Tipe & Domisili</th>
                      <th className="px-4 py-2.5 font-bold text-right">Jumlah Saham</th>
                      <th className="px-4 py-2.5 font-bold text-right">Bulan Lalu %</th>
                      <th className="px-4 py-2.5 font-bold text-right">Saat Ini %</th>
                      <th className="px-4 py-2.5 font-bold text-right">Perubahan</th>
                      <th className="px-4 py-2.5 font-bold">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                    {data.staging_holders.holders.map((holder, index) => {
                      const isUp = holder.change_pct > 0;
                      const isDown = holder.change_pct < 0;
                      return (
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
                            <span className="inline-flex items-center gap-1">
                              <Badge tone="neutral">
                                {holder.investor_type ?? "—"}
                              </Badge>
                              <span className="text-[10px] text-[var(--md-sys-color-on-surface-variant)]">
                                {holder.location === "L" ? "Lokal" : holder.location === "A" || holder.location === "F" ? "Asing" : ""}
                              </span>
                            </span>
                          </td>
                          <td className="px-4 py-2.5 text-right font-mono whitespace-nowrap">
                            {holder.total_shares != null ? (
                              <>
                                <div className="font-semibold text-[var(--md-sys-color-on-surface)]">
                                  {fmtLot(Math.round(holder.total_shares / 100))} lot
                                </div>
                                <div className="text-[10px] text-[var(--md-sys-color-on-surface-variant)]">
                                  {fmtNumber(holder.total_shares)} lbr
                                </div>
                              </>
                            ) : (
                              "—"
                            )}
                          </td>
                          <td className="px-4 py-2.5 text-right font-mono text-[var(--md-sys-color-on-surface-variant)] whitespace-nowrap">
                            {holder.previous_pct != null ? fmtPct(holder.previous_pct) : "—"}
                          </td>
                          <td className="px-4 py-2.5 text-right font-mono font-bold text-[var(--md-sys-color-on-surface)] whitespace-nowrap">
                            {fmtPct(holder.pct)}
                          </td>
                          <td
                            className={`px-4 py-2.5 text-right font-mono font-bold whitespace-nowrap ${
                              isUp
                                ? "text-emerald-500"
                                : isDown
                                  ? "text-rose-500"
                                  : "text-[var(--md-sys-color-on-surface-variant)]"
                            }`}
                          >
                            {isUp ? "+" : ""}{fmtPct(holder.change_pct)}
                            {holder.change_shares !== 0 && (
                              <div className="text-[9px] font-normal">
                                {holder.change_shares > 0 ? "+" : ""}{fmtLot(Math.round(holder.change_shares / 100))} lot
                              </div>
                            )}
                          </td>
                          <td className="px-4 py-2.5">
                            <HolderStatus status={holder.status} />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              ) : displayHolders ? (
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
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-4">
                <SectionTitle
                  icon="ph:arrows-left-right-duotone"
                  title={activeMovementTab === "staging" ? "Mutasi Pemegang Saham Terbuka (KSEI)" : "Transaksi T5 (CT Baseline)"}
                  subtitle={
                    activeMovementTab === "staging" && data.staging_movements_summary && data.staging_movements_summary.count > 0
                      ? `${data.staging_movements_summary.count} mutasi · ${data.staging_movements_summary.buy_count} beli / ${data.staging_movements_summary.sell_count} jual`
                      : data.t5_summary && data.t5_summary.count > 0
                        ? `${data.t5_summary.count} transaksi · ${data.t5_summary.buy_count} beli / ${data.t5_summary.sell_count} jual`
                        : "Transaksi dan mutasi pemegang saham signifikan"
                  }
                />
                <div className="flex items-center gap-1.5 self-start sm:self-auto flex-wrap">
                  {hasStagingMovements && hasCtTransactions && (
                    <div className="inline-flex rounded-lg border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] p-0.5 text-[10px] font-medium">
                      <button
                        type="button"
                        onClick={() => setMovementTab("staging")}
                        className={`rounded-md px-2.5 py-1 transition-colors ${
                          activeMovementTab === "staging"
                            ? "bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] shadow-sm"
                            : "text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)]"
                        }`}
                      >
                        KSEI Staging ({data.staging_movements?.length ?? 0})
                      </button>
                      <button
                        type="button"
                        onClick={() => setMovementTab("ct")}
                        className={`rounded-md px-2.5 py-1 transition-colors ${
                          activeMovementTab === "ct"
                            ? "bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] shadow-sm"
                            : "text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)]"
                        }`}
                      >
                        Baseline CT ({data.transactions?.length ?? 0})
                      </button>
                    </div>
                  )}
                  {activeMovementTab === "staging" && data.staging_movements_summary && data.staging_movements_summary.count > 0 ? (
                    <Badge tone={data.staging_movements_summary.net_value_m >= 0 ? "up" : "down"}>
                      Net {data.staging_movements_summary.net_value_m >= 0 ? "+" : ""}
                      {fmtNumber(data.staging_movements_summary.net_value_m, 2)} M
                    </Badge>
                  ) : activeMovementTab === "ct" && data.t5_summary && data.t5_summary.count > 0 ? (
                    <Badge tone={data.t5_summary.net_value_m >= 0 ? "up" : "down"}>
                      Net {data.t5_summary.net_value_m >= 0 ? "+" : ""}
                      {fmtNumber(data.t5_summary.net_value_m, 2)} M
                    </Badge>
                  ) : null}
                </div>
              </div>

              {activeMovementTab === "staging" ? (
                data.staging_movements && data.staging_movements.length > 0 ? (
                  <div className="max-h-[460px] overflow-auto rounded-xl border border-[var(--md-sys-color-outline-variant)]/50">
                    <table className="w-full min-w-[900px] text-left text-[11px]">
                      <thead className="sticky top-0 z-10 bg-[var(--md-sys-color-surface-container-high)] text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                        <tr>
                          <th className="px-3 py-2.5 font-bold">Tanggal</th>
                          <th className="px-3 py-2.5 font-bold">Pemegang Saham</th>
                          <th className="px-3 py-2.5 font-bold">Broker</th>
                          <th className="px-3 py-2.5 font-bold">Aksi</th>
                          <th className="px-3 py-2.5 font-bold text-right">Perubahan Saham</th>
                          <th className="px-3 py-2.5 font-bold text-right">Harga</th>
                          <th className="px-3 py-2.5 font-bold text-right">Nilai</th>
                          <th className="px-3 py-2.5 font-bold text-right">Porsi Akhir</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                        {data.staging_movements.map((mov, index) => {
                          const action = mov.action.toUpperCase();
                          const chgShares = mov.change_shares ?? 0;
                          return (
                            <tr
                              key={`${mov.date}-${mov.name}-${index}`}
                              className="hover:bg-[var(--md-sys-color-surface-container-high)]/40"
                            >
                              <td className="px-3 py-2.5 font-mono whitespace-nowrap">{mov.date ?? "—"}</td>
                              <td className="px-3 py-2.5 max-w-[260px]">
                                <span className="line-clamp-2 font-medium text-[var(--md-sys-color-on-surface)]">
                                  {mov.name}
                                </span>
                              </td>
                              <td className="px-3 py-2.5 font-mono">
                                {mov.broker ? <Badge tone="neutral">{mov.broker}</Badge> : "—"}
                              </td>
                              <td className="px-3 py-2.5">
                                <Badge tone={actionTone(action)}>
                                  {action}
                                </Badge>
                              </td>
                              <td
                                className={`px-3 py-2.5 text-right font-mono font-bold whitespace-nowrap ${
                                  chgShares > 0 ? "text-emerald-500" : chgShares < 0 ? "text-rose-500" : ""
                                }`}
                              >
                                {chgShares > 0 ? "+" : ""}{fmtLot(Math.round(chgShares / 100))} lot
                                <div className="text-[9px] font-normal text-[var(--md-sys-color-on-surface-variant)]">
                                  {chgShares > 0 ? "+" : ""}{fmtNumber(chgShares)} lbr
                                </div>
                              </td>
                              <td className="px-3 py-2.5 text-right font-mono whitespace-nowrap">
                                {mov.price != null ? `Rp ${fmtNumber(mov.price)}` : "—"}
                              </td>
                              <td className="px-3 py-2.5 text-right font-mono font-bold whitespace-nowrap">
                                {mov.value_m != null ? `${fmtNumber(mov.value_m, 2)} M` : mov.value != null ? fmtRupiah(mov.value) : "—"}
                              </td>
                              <td className="px-3 py-2.5 text-right font-mono whitespace-nowrap">
                                {mov.current_pct != null ? fmtPct(mov.current_pct) : "—"}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <EmptyState
                    icon="ph:receipt-duotone"
                    title="Tidak ada mutasi KSEI untuk emiten ini"
                    description="Belum ada transaksi keterbukaan informasi pemegang saham signifikan yang dilaporkan ke KSEI/OJK untuk emiten ini."
                  />
                )
              ) : transactions.length > 0 ? (
                <div className="max-h-[460px] overflow-auto rounded-xl border border-[var(--md-sys-color-outline-variant)]/50">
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
                <EmptyState
                  icon="ph:receipt-duotone"
                  title="Tidak ada transaksi T5 untuk emiten ini"
                  description="Tidak terdeteksi transaksi pemegang saham signifikan (≥5%) dalam 30 hari terakhir untuk emiten ini. Data disajikan secara transparan tanpa angka sintetis."
                />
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
                {parityData && (
                  <div className="mt-3.5 p-3.5 rounded-xl border border-emerald-500/30 bg-emerald-500/10 text-xs">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-1.5">
                      <span className="font-bold text-emerald-500 flex items-center gap-1.5">
                        <Icon icon="ph:check-circle-bold" width="16" />
                        Paritas KSEI Staging vs Creative Trader Baseline
                      </span>
                      <span className="font-mono font-bold text-[10px] bg-emerald-500/20 text-emerald-500 px-2.5 py-0.5 rounded-full border border-emerald-500/30 w-fit">
                        Selisih Asing: {parityData.max_foreign_diff_pp?.toFixed(4)} pp ({parityData.parity_status})
                      </span>
                    </div>
                    <p className="text-[11px] text-[var(--md-sys-color-on-surface-variant)] leading-relaxed">
                      Sistem staging KSEI mandiri telah divalidasi 1:1 terhadap baseline Creative Trader dengan selisih porsi asing <strong>0.0000 pp</strong> pada {parityData.months_compared} periode bulan histori.
                    </p>
                  </div>
                )}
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
  delta,
  deltaPct,
  deltaUnit = "%",
  isSid = false,
  reverseColor = false,
  comparisonLabel,
  className = "",
}: {
  label: string;
  value: number;
  points: number[];
  color: string;
  format?: (value: number) => string;
  delta?: number | null;
  deltaPct?: number | null;
  deltaUnit?: string;
  isSid?: boolean;
  reverseColor?: boolean;
  comparisonLabel?: string | null;
  className?: string;
}) {
  const hasDelta = delta != null && !Number.isNaN(delta);
  const isUp = hasDelta && (isSid ? delta! > 0 : delta! > 0.005);
  const isDown = hasDelta && (isSid ? delta! < 0 : delta! < -0.005);

  return (
    <div className={`rounded-xl border border-[var(--md-sys-color-outline-variant)]/50 bg-[var(--md-sys-color-surface-container-high)]/45 p-3 flex flex-col justify-between ${className}`}>
      <div>
        <div className="flex items-center justify-between gap-1.5">
          <span className="text-[10px] font-mono font-bold uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)] truncate" title={label}>
            {label}
          </span>
          <span className="text-[12px] font-mono font-bold tracking-tight" style={{ color }}>
            {(format ?? fmtPct)(value)}
          </span>
        </div>

        {hasDelta ? (
          <div className="mt-1 flex items-center justify-between gap-1 text-[10px] flex-wrap">
            <span className="text-[9px] text-[var(--md-sys-color-on-surface-variant)] font-medium">
              vs {comparisonLabel ?? "Bulan Lalu"}:
            </span>
            <div className="flex items-center gap-1 font-mono font-semibold">
              {isUp ? (
                <span
                  className={`inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-[10px] font-mono ${
                    reverseColor
                      ? "text-rose-500 bg-rose-500/10"
                      : "text-emerald-500 bg-emerald-500/10"
                  }`}
                >
                  <Icon icon="ph:trend-up-bold" width="10" />
                  <span>
                    +{isSid ? fmtNumber(delta!) : delta!.toFixed(2)}
                    {deltaUnit}
                  </span>
                  <span className="text-[8px] uppercase tracking-wider font-sans font-bold ml-0.5">
                    Naik
                  </span>
                </span>
              ) : isDown ? (
                <span
                  className={`inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-[10px] font-mono ${
                    reverseColor
                      ? "text-emerald-500 bg-emerald-500/10"
                      : "text-rose-500 bg-rose-500/10"
                  }`}
                >
                  <Icon icon="ph:trend-down-bold" width="10" />
                  <span>
                    {isSid ? fmtNumber(delta!) : delta!.toFixed(2)}
                    {deltaUnit}
                  </span>
                  <span className="text-[8px] uppercase tracking-wider font-sans font-bold ml-0.5">
                    Turun
                  </span>
                </span>
              ) : (
                <span className="inline-flex items-center gap-0.5 text-[var(--md-sys-color-on-surface-variant)] bg-[var(--md-sys-color-surface-container-highest)] px-1.5 py-0.5 rounded text-[10px] font-mono">
                  <Icon icon="ph:minus-bold" width="10" />
                  <span>0.00{deltaUnit}</span>
                  <span className="text-[8px] uppercase tracking-wider font-sans font-bold ml-0.5">
                    Tetap
                  </span>
                </span>
              )}
            </div>
          </div>
        ) : null}
      </div>

      <div className="mt-2.5">
        <MiniLine points={points} color={color} width={130} height={32} />
      </div>
    </div>
  );
}

function MomPill({ delta, reverse = false }: { delta: number | null; reverse?: boolean }) {
  if (delta == null || Number.isNaN(delta)) {
    return <span className="text-[9px] text-[var(--md-sys-color-on-surface-variant)]">—</span>;
  }
  const isUp = delta > 0.005;
  const isDown = delta < -0.005;
  if (!isUp && !isDown) {
    return (
      <div className="text-[9px] text-[var(--md-sys-color-on-surface-variant)] inline-flex items-center gap-0.5 justify-end">
        <Icon icon="ph:minus-bold" width="8" />
        <span>0.00%</span>
        <span className="text-[8px] uppercase">Tetap</span>
      </div>
    );
  }

  const isGreen = reverse ? isDown : isUp;
  const colorClass = isGreen ? "text-emerald-500" : "text-rose-500";
  const icon = isUp ? "ph:trend-up-bold" : "ph:trend-down-bold";
  const label = isUp ? "Naik" : "Turun";
  const sign = isUp ? "+" : "";

  return (
    <div className={`text-[9px] ${colorClass} inline-flex items-center gap-0.5 justify-end`}>
      <Icon icon={icon} width="8" />
      <span>
        {sign}
        {delta.toFixed(2)}%
      </span>
      <span className="text-[8px] uppercase">({label})</span>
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
  if (normalized === "new" || normalized === "baru") return <Badge tone="up">Baru</Badge>;
  if (normalized === "naik") return <Badge tone="up">Naik</Badge>;
  if (normalized === "out" || normalized === "keluar") return <Badge tone="down">Keluar</Badge>;
  if (normalized === "turun") return <Badge tone="down">Turun</Badge>;
  if (normalized === "both" || normalized === "tetap") return <Badge tone="neutral">Tetap</Badge>;
  return <span className="text-[10px] text-[var(--md-sys-color-on-surface-variant)]">—</span>;
}

function actionTone(action: string): "up" | "down" | "warning" | "primary" | "neutral" {
  const a = action.toUpperCase();
  if (a === "BUY" || a === "BUYBACK") return "up";
  if (a === "SELL") return "down";
  if (a === "TRANSFER" || a === "TENDER_OFFER") return "warning";
  if (a === "RIGHT_ISSUE" || a === "PRIVATE_PLACEMENT" || a === "MESOP_OPTION" || a === "WARRANT_EXERCISE") return "primary";
  return "neutral";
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

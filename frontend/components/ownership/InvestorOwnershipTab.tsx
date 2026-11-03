"use client";

import React, { useDeferredValue, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import useSWR from "swr";
import { Icon } from "@iconify/react";

import {
  Badge,
  Card,
  DataNote,
  EmptyState,
  ErrorBlock,
  LoadingBlock,
  SectionTitle,
  StatCard,
} from "@/components/research/ui";
import { fmtDate, fmtPct, fmtSignedPct, toneFor } from "@/components/research/format";
import { StockBadges } from "@/components/research/StockBadges";

interface InvestorSearchItem {
  name: string;
  lf: string;
  lf_label: string;
  ticker_count: number;
  total_pct: number;
  total: number | null;
  in_index: boolean;
}

interface InvestorSearchResponse {
  query: string;
  count: number;
  total_matches: number;
  results: InvestorSearchItem[];
  source: string;
  data_quality: {
    ct_baseline: boolean;
    includes_names_missing_from_index: boolean;
    notes: string[];
  };
}

interface InvestorHolding {
  ticker: string;
  issuer: string;
  badges?: string[];
  badge?: string | null;
  conglomerate?: string | null;
  konglo?: string | null;
  lf: string;
  sl_mei: number | null;
  pct_mei: number | null;
  sl_jun: number | null;
  pct_jun: number | null;
  status: "new" | "out" | "both";
  price: number | null;
  market_cap_b: number | null;
  value_m: number | null;
  delta_lot: number | null;
  delta_pct: number | null;
  is_treasury: boolean;
}

interface InvestorTransaction {
  ticker: string;
  date: string;
  broker: string;
  name: string;
  action: string;
  change_lot: number | null;
  value_m: number | null;
  lot_after: number | null;
  pct_juli: number | null;
}

interface InvestorDetail {
  name: string;
  lf: string;
  lf_label: string;
  summary: {
    ticker_count: number;
    total_value_m: number | null;
    gl_rp_m: number | null;
    gl_pct: number | null;
    buy_value_m: number;
    buy_count: number;
    sell_value_m: number;
    sell_count: number;
    net_value_m: number;
    peak_basis_m: number | null;
  };
  period: {
    last_update_date: string | null;
    month_prev: string;
    month_curr: string;
    gl_month: string;
  };
  holdings: InvestorHolding[];
  transactions: InvestorTransaction[];
  t5_summary: {
    count: number;
    buy_count?: number;
    sell_count?: number;
    buy_value_m?: number;
    sell_value_m?: number;
    net_value_m?: number;
  };
  data_quality: {
    periodized_holdings: boolean;
    t5_transactions: boolean;
    gl: boolean;
    market_cap: boolean;
    ct_baseline: boolean;
    notes: string[];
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
      // keep status
    }
    throw new Error(detail);
  }
  return response.json();
};

function fmtLot(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const v = Math.round(value / 100 / 1000);
  return `${v.toLocaleString("id-ID")}k`;
}

function fmtLotT5(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${Math.round(value / 1000).toLocaleString("id-ID")}k`;
}

function fmtRpM(valueM: number | null | undefined, withSign = false): string {
  if (valueM === null || valueM === undefined || Number.isNaN(valueM)) return "—";
  const sign = valueM < 0 ? "-" : withSign ? "+" : "";
  const abs = Math.abs(valueM);
  let value = abs;
  let unit = "M";
  if (abs >= 1000) {
    value = abs / 1000;
    unit = "T";
  }
  const decimals = value >= 100 ? 0 : value >= 10 ? 1 : 2;
  return `${sign}Rp ${value.toFixed(decimals)} ${unit}`;
}

function fmtValueM(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return value.toLocaleString("id-ID", { maximumFractionDigits: 2 });
}

function fmtDelta(row: InvestorHolding): React.ReactNode {
  if (row.status === "new") return <Badge tone="up">NEW</Badge>;
  if (row.status === "out") return <Badge tone="down">OUT</Badge>;
  if (row.sl_mei === null || row.sl_jun === null) return "—";
  const diff = row.sl_jun - row.sl_mei;
  if (diff === 0) return <span className="text-[var(--md-sys-color-on-surface-variant)]">—</span>;
  const value = Math.round(diff / 100 / 1000);
  return (
    <span
      className={
        diff > 0
          ? "text-emerald-600 dark:text-emerald-400"
          : "text-rose-600 dark:text-rose-400"
      }
    >
      {diff > 0 ? "+" : ""}
      {value.toLocaleString("id-ID")}k
    </span>
  );
}

export default function InvestorOwnershipTab() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const nameParam = searchParams.get("name")?.trim() ?? "";
  const [query, setQuery] = useState("");
  const deferredQuery = useDeferredValue(query.trim());

  const { data: search, isLoading: searchLoading } = useSWR<InvestorSearchResponse>(
    `/api/v1/ownership/investors/ct?q=${encodeURIComponent(deferredQuery)}&limit=15`,
    fetcher
  );

  const effectiveName = nameParam;
  const { data: detail, error, isLoading } = useSWR<InvestorDetail>(
    effectiveName
      ? `/api/v1/ownership/investors/ct/detail?name=${encodeURIComponent(effectiveName)}`
      : null,
    fetcher
  );

  const tone = toneFor(detail?.summary.gl_rp_m);
  const suggestions = useMemo(() => search?.results ?? [], [search]);

  return (
    <div className="grid grid-cols-1 lg:grid-cols-[320px_minmax(0,1fr)] gap-4">
      <Card className="p-4 h-fit lg:sticky lg:top-20">
        <SectionTitle
          icon="ph:users-three-duotone"
          title="By Investor"
          subtitle="Snapshot CT · 5.262 investor"
        />
        <div className="relative mt-3">
          <Icon
            icon="ph:magnifying-glass-duotone"
            width="15"
            className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--md-sys-color-on-surface-variant)]"
          />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Ketik minimal 2 huruf..."
            aria-label="Cari investor"
            className="w-full rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] pl-9 pr-3 py-2.5 text-xs text-[var(--md-sys-color-on-surface)] placeholder:text-[var(--md-sys-color-on-surface-variant)] focus:outline-none focus:border-[var(--md-sys-color-primary)]"
          />
        </div>

        <div className="mt-2 flex items-center justify-between text-[9px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
          <span>{deferredQuery ? "Hasil pencarian" : "Investor teratas"}</span>
          {search ? <span>{search.total_matches} nama</span> : null}
        </div>

        <div className="mt-2 space-y-1.5 max-h-[520px] overflow-y-auto pr-1">
          {searchLoading ? (
            <div className="py-6 text-center text-[10px] font-mono text-[var(--md-sys-color-on-surface-variant)] animate-pulse">
              Mencari investor...
            </div>
          ) : suggestions.length > 0 ? (
            suggestions.map((item) => {
              const active = item.name === effectiveName;
              return (
                <button
                  key={item.name}
                  type="button"
                  onClick={() =>
                    router.replace(
                      `/ownership?tab=investor&name=${encodeURIComponent(item.name)}`,
                      { scroll: false }
                    )
                  }
                  className={`w-full rounded-xl border px-3 py-2.5 text-left transition-all ${
                    active
                      ? "border-[var(--md-sys-color-primary)]/40 bg-[var(--md-sys-color-primary-container)]/60"
                      : "border-transparent hover:border-[var(--md-sys-color-outline-variant)] hover:bg-[var(--md-sys-color-surface-container-high)]/60"
                  }`}
                >
                  <span className="block text-[11px] font-semibold text-[var(--md-sys-color-on-surface)] line-clamp-2">
                    {item.name}
                  </span>
                  <span className="mt-1 flex items-center gap-2 text-[9px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                    <span>{item.ticker_count} emiten</span>
                    <span className="opacity-40">•</span>
                    <span>{item.lf_label || item.lf || "tipe tidak tersedia"}</span>
                  </span>
                </button>
              );
            })
          ) : (
            <div className="py-6 text-center text-[10px] text-[var(--md-sys-color-on-surface-variant)]">
              Investor tidak ditemukan.
            </div>
          )}
        </div>

        <div className="mt-3">
          <DataNote>
            Autocomplete menggabungkan indeks CT dan seluruh baris portofolio, sehingga nama
            yang tidak masuk indeks tetap bisa ditemukan.
          </DataNote>
        </div>
      </Card>

      <div className="space-y-4 min-w-0">
        {isLoading ? <LoadingBlock label="Memuat portofolio investor..." /> : null}
        {error ? <ErrorBlock message={`Gagal memuat investor: ${error.message}`} /> : null}

        {detail ? (
          <>
            <Card className="p-4 sm:p-5">
              <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <Badge tone="primary">CT</Badge>
                    <Badge>{detail.lf_label || detail.lf || "Tipe investor —"}</Badge>
                    <Badge tone="neutral">{detail.holdings.length} saham</Badge>
                  </div>
                  <h2 className="mt-2 text-lg sm:text-2xl font-extrabold tracking-tight">
                    {detail.name}
                  </h2>
                  <p className="mt-0.5 text-[11px] text-[var(--md-sys-color-on-surface-variant)]">
                    Portofolio per {detail.period.month_curr} · harga {detail.period.last_update_date ?? "—"}
                  </p>
                </div>
                <div className="text-right shrink-0">
                  <div className="text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                    Total Nilai Portofolio
                  </div>
                  <div className="text-xl font-extrabold text-[var(--md-sys-color-primary)]">
                    {fmtRpM(detail.summary.total_value_m)}
                  </div>
                </div>
              </div>
            </Card>

            <div className="grid grid-cols-2 lg:grid-cols-5 gap-2.5">
              <StatCard
                label={`G/L ${detail.period.gl_month}`}
                value={fmtRpM(detail.summary.gl_rp_m, true)}
                sub={
                  detail.summary.gl_pct !== null
                    ? `${fmtSignedPct(detail.summary.gl_pct)} · basis peak-capital`
                    : "Tidak tersedia"
                }
                icon="ph:chart-line-up-duotone"
                tone={tone}
              />
              <StatCard
                label={`Buy ${detail.period.month_curr}`}
                value={fmtRpM(detail.summary.buy_value_m)}
                sub={`${detail.summary.buy_count} saham`}
                icon="ph:trend-up-duotone"
                tone="up"
              />
              <StatCard
                label={`Sell ${detail.period.month_curr}`}
                value={fmtRpM(detail.summary.sell_value_m)}
                sub={`${detail.summary.sell_count} saham`}
                icon="ph:trend-down-duotone"
                tone="down"
              />
              <StatCard
                label={`Net ${detail.period.month_curr}`}
                value={fmtRpM(detail.summary.net_value_m, true)}
                sub="Buy - Sell"
                icon="ph:arrows-left-right-duotone"
                tone={toneFor(detail.summary.net_value_m)}
              />
              <StatCard
                label="Jumlah saham"
                value={detail.summary.ticker_count}
                sub="Emiten tercatat >1%"
                icon="ph:buildings-duotone"
              />
            </div>

            <Card className="overflow-hidden">
              <div className="p-4 sm:p-5 border-b border-[var(--md-sys-color-outline-variant)]/60">
                <SectionTitle
                  icon="ph:briefcase-duotone"
                  title="Portofolio Saham"
                  subtitle={`${detail.period.month_prev} → ${detail.period.month_curr} · nilai memakai harga ${detail.period.last_update_date ?? "terakhir"}`}
                  action={
                    <div className="flex items-center gap-1.5">
                      <Badge tone="neutral">CT Aliased Baseline</Badge>
                      <Badge>{detail.holdings.length} baris</Badge>
                    </div>
                  }
                />
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[11px]">
                  <thead className="bg-[var(--md-sys-color-surface-container-high)]/70 text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                    <tr>
                      <th className="px-3 py-2.5 font-bold">#</th>
                      <th className="px-3 py-2.5 font-bold">Kode / Emiten</th>
                      <th className="px-3 py-2.5 font-bold text-right">(Lot) {detail.period.month_prev}</th>
                      <th className="px-3 py-2.5 font-bold text-right">% {detail.period.month_prev}</th>
                      <th className="px-3 py-2.5 font-bold text-right">(Lot) {detail.period.month_curr}</th>
                      <th className="px-3 py-2.5 font-bold text-right">% {detail.period.month_curr}</th>
                      <th className="px-3 py-2.5 font-bold text-right">Val (M)</th>
                      <th className="px-3 py-2.5 font-bold text-right">Change</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                    {detail.holdings.map((row, index) => (
                      <tr
                        key={row.ticker}
                        className={`hover:bg-[var(--md-sys-color-surface-container-high)]/40 ${
                          row.status === "out" ? "opacity-55" : ""
                        }`}
                      >
                        <td className="px-3 py-2.5 font-mono text-[10px] text-[var(--md-sys-color-on-surface-variant)]">
                          {index + 1}
                        </td>
                        <td className="px-3 py-2.5">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <Link
                              href={`/ownership?tab=saham&ticker=${encodeURIComponent(row.ticker)}`}
                              className="font-mono font-bold text-[var(--md-sys-color-primary)] hover:underline"
                            >
                              {row.ticker}
                            </Link>
                            <StockBadges
                              badges={row.badges}
                              badge={row.badge}
                              conglomerate={row.conglomerate || row.konglo}
                              size="sm"
                            />
                          </div>
                          <div className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] max-w-[260px] line-clamp-1">
                            {row.issuer}
                          </div>
                          {row.is_treasury ? (
                            <div className="mt-1">
                              <Badge tone="warning">Treasury Stock</Badge>
                            </div>
                          ) : null}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono">
                          {row.status === "new" ? "—" : fmtLot(row.sl_mei)}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono">
                          {row.status === "new" ? "—" : fmtPct(row.pct_mei)}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono">
                          {row.status === "out" ? (
                            <Badge tone="down">OUT</Badge>
                          ) : (
                            fmtLot(row.sl_jun)
                          )}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono font-bold">
                          {row.status === "out" ? "—" : fmtPct(row.pct_jun)}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono">
                          {row.status === "out" ? "—" : fmtValueM(row.value_m)}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono font-bold">
                          {fmtDelta(row)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="p-4 border-t border-[var(--md-sys-color-outline-variant)]/60">
                <div className="flex flex-wrap items-center gap-2 text-[9px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                  <span>Tanggal Last Update: {detail.period.last_update_date ?? "—"}</span>
                  <span className="opacity-40">•</span>
                  <span>Saham Scrip tidak ditampilkan</span>
                </div>
              </div>
            </Card>

            {detail.transactions.length > 0 ? (
              <Card className="overflow-hidden">
                <div className="p-4 sm:p-5 border-b border-[var(--md-sys-color-outline-variant)]/60">
                  <SectionTitle
                    icon="ph:swap-duotone"
                    title="Transaksi T5"
                    subtitle={`Semua saham · ${detail.transactions.length} transaksi`}
                    action={<Badge tone="primary">T5</Badge>}
                  />
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-[11px]">
                    <thead className="bg-[var(--md-sys-color-surface-container-high)]/70 text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                      <tr>
                        <th className="px-3 py-2.5 font-bold">Tanggal</th>
                        <th className="px-3 py-2.5 font-bold">Emiten</th>
                        <th className="px-3 py-2.5 font-bold">Broker</th>
                        <th className="px-3 py-2.5 font-bold">Action</th>
                        <th className="px-3 py-2.5 font-bold text-right">Lot</th>
                        <th className="px-3 py-2.5 font-bold text-right">Value (M)</th>
                        <th className="px-3 py-2.5 font-bold text-right">(Lot) Setelah</th>
                        <th className="px-3 py-2.5 font-bold text-right">%</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                      {detail.transactions.map((tx, index) => {
                        const action = tx.action?.toUpperCase();
                        const actionTone =
                          action === "BUY"
                            ? "text-emerald-600 dark:text-emerald-400"
                            : action === "SELL"
                              ? "text-rose-600 dark:text-rose-400"
                              : "text-[var(--md-sys-color-on-surface-variant)]";
                        return (
                          <tr
                            key={`${tx.ticker}-${tx.date}-${tx.broker}-${index}`}
                            className="hover:bg-[var(--md-sys-color-surface-container-high)]/40"
                          >
                            <td className="px-3 py-2.5 font-mono text-[10px]">{tx.date}</td>
                            <td className="px-3 py-2.5">
                              <Link
                                href={`/ownership?tab=saham&ticker=${encodeURIComponent(tx.ticker)}`}
                                className="font-mono font-bold text-[var(--md-sys-color-primary)] hover:underline"
                              >
                                {tx.ticker}
                              </Link>
                            </td>
                            <td className="px-3 py-2.5 font-mono text-[10px]">{tx.broker}</td>
                            <td className={`px-3 py-2.5 font-mono font-bold ${actionTone}`}>
                              {action || "—"}
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono">
                              {fmtLotT5(Math.abs(tx.change_lot ?? 0))}
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono">
                              {fmtValueM(tx.value_m)}
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono">
                              {fmtLotT5(tx.lot_after)}
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono">
                              {fmtPct(tx.pct_juli)}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </Card>
            ) : null}

            <Card className="p-4 sm:p-5">
              <SectionTitle
                icon="ph:database-duotone"
                title="Kualitas data"
                subtitle="Batas interpretasi baseline CT"
              />
              <div className="mt-3 space-y-2.5">
                <DataNote>
                  <ul className="list-disc pl-4 space-y-1">
                    {detail.data_quality.notes.map((note) => (
                      <li key={note}>{note}</li>
                    ))}
                  </ul>
                </DataNote>
                <div className="grid grid-cols-2 lg:grid-cols-4 gap-2 text-[10px] font-mono">
                  <QualityRow label="Periodized holdings" ok={detail.data_quality.periodized_holdings} />
                  <QualityRow label="Transaksi T5" ok={detail.data_quality.t5_transactions} />
                  <QualityRow label="G/L peak-capital" ok={detail.data_quality.gl} />
                  <QualityRow label="Market cap" ok={detail.data_quality.market_cap} />
                </div>
                <div className="text-[10px] text-[var(--md-sys-color-on-surface-variant)]">
                  Tanggal harga: {detail.period.last_update_date ? fmtDate(detail.period.last_update_date) : "—"}
                </div>
              </div>
            </Card>
          </>
        ) : !isLoading && !error ? (
          <EmptyState
            icon="ph:user-circle-duotone"
            title="Pilih investor"
            description="Cari nama investor di panel kiri. Data portofolio, T5 lintas saham, dan G/L peak-capital dihitung dari baseline CT."
          />
        ) : null}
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

"use client";

import React, { useDeferredValue, useMemo, useState } from "react";
import useSWR from "swr";
import { Icon } from "@iconify/react";

import ResearchTabs from "@/components/research/ResearchTabs";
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
import {
  fmtDate,
  fmtNumber,
  fmtPct,
  fmtSignedPct,
  toneFor,
} from "@/components/research/format";

interface Condition {
  id: string;
  label: string;
  available: boolean;
}

interface UnsupportedCondition {
  id: string;
  label: string;
  reason: string;
}

interface StockRow {
  ticker: string;
  name: string;
  sector: string;
  holder_count: number;
  total_pct: number;
  controlling_pct: number;
  public_pct: number;
  treasury_pct: number;
  substantial_pct: number;
  max_holder_pct: number;
  controlling_count: number;
  public_count: number;
  price: number | null;
  price_date: string | null;
  mtd_pct: number | null;
  foreign_5d: number | null;
}

interface InvestorRow {
  name: string;
  ticker_count: number;
  total_pct: number;
  max_pct: number;
  controlling_count: number;
  substantial_count: number;
  sector_count: number;
  sample_tickers: string[];
}

interface ExplorerResponse {
  mode: "stocks" | "investors";
  condition: string;
  condition_label: string;
  count: number;
  results: StockRow[] | InvestorRow[];
  conditions: Condition[];
  unsupported_conditions: UnsupportedCondition[];
  data_quality: {
    source: string;
    periodized_holdings: boolean;
    t5_transactions: boolean;
    market_cap?: boolean;
    notes: string[];
  };
}

type Mode = "stocks" | "investors";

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

export default function ExplorerDashboard() {
  const [mode, setMode] = useState<Mode>("stocks");
  const [condition, setCondition] = useState("all");
  const [query, setQuery] = useState("");
  const deferredQuery = useDeferredValue(query.trim());

  const { data, error, isLoading } = useSWR<ExplorerResponse>(
    `/api/v1/ownership/explorer?mode=${mode}&condition=${encodeURIComponent(condition)}&q=${encodeURIComponent(deferredQuery)}&limit=100`,
    fetcher
  );

  const stockRows = useMemo(
    () => (data?.mode === "stocks" ? (data.results as StockRow[]) : []),
    [data]
  );
  const investorRows = useMemo(
    () => (data?.mode === "investors" ? (data.results as InvestorRow[]) : []),
    [data]
  );

  const changeMode = (nextMode: Mode) => {
    setMode(nextMode);
    setCondition("all");
  };

  return (
    <div className="max-w-7xl mx-auto space-y-4">
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div className="flex items-center gap-3.5">
          <div className="w-11 h-11 sm:w-12 sm:h-12 rounded-2xl bg-[var(--md-sys-color-surface-container)] text-[var(--md-sys-color-primary)] flex items-center justify-center shrink-0 border border-[var(--md-sys-color-outline-variant)] shadow-2xs">
            <Icon icon="ph:funnel-duotone" width="26" />
          </div>
          <div>
            <div className="inline-flex items-center gap-2 text-[9px] font-mono font-bold text-[var(--md-sys-color-primary)] uppercase tracking-wider mb-0.5">
              <span>OWNERSHIP EXPLORER</span>
              <span className="opacity-40">•</span>
              <span>SCREENER</span>
            </div>
            <h1 className="text-xl sm:text-2xl font-extrabold tracking-tight">
              Explorer Kepemilikan
            </h1>
          </div>
        </div>
        <ResearchTabs />
      </div>

      <Card className="p-4 sm:p-5">
        <div className="flex flex-col xl:flex-row xl:items-end justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <Badge tone="primary">Snapshot</Badge>
              <Badge>{mode === "stocks" ? "By Saham" : "By Investor"}</Badge>
              <span className="text-[10px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                {data?.condition_label ?? "Memuat kondisi..."}
              </span>
            </div>
            <h2 className="mt-2 text-lg sm:text-2xl font-extrabold tracking-tight">
              {data ? `${data.count} hasil` : "Menyiapkan screener..."}
            </h2>
            <p className="mt-1 text-[11px] text-[var(--md-sys-color-on-surface-variant)] max-w-2xl leading-relaxed">
              Filter berbasis snapshot pemegang saham, harga, dan foreign flow. Delta
              kepemilikan, T5, SID history, dan G/L belum tersedia.
            </p>
          </div>

          <div className="flex flex-col sm:flex-row gap-2 w-full xl:w-auto">
            <div className="flex rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] p-1">
              <button
                type="button"
                onClick={() => changeMode("stocks")}
                className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[11px] font-bold transition-all ${
                  mode === "stocks"
                    ? "bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)]"
                    : "text-[var(--md-sys-color-on-surface-variant)]"
                }`}
              >
                <Icon icon="ph:buildings-duotone" width="14" />
                Saham
              </button>
              <button
                type="button"
                onClick={() => changeMode("investors")}
                className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[11px] font-bold transition-all ${
                  mode === "investors"
                    ? "bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)]"
                    : "text-[var(--md-sys-color-on-surface-variant)]"
                }`}
              >
                <Icon icon="ph:users-three-duotone" width="14" />
                Investor
              </button>
            </div>

            <select
              value={condition}
              onChange={(event) => setCondition(event.target.value)}
              aria-label="Pilih kondisi"
              className="rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] px-3 py-2.5 text-xs text-[var(--md-sys-color-on-surface)] focus:outline-none focus:border-[var(--md-sys-color-primary)]"
            >
              {(data?.conditions ?? [{ id: "all", label: "Semua", available: true }]).map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>

            <div className="relative">
              <Icon
                icon="ph:magnifying-glass-duotone"
                width="15"
                className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--md-sys-color-on-surface-variant)]"
              />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={mode === "stocks" ? "Cari ticker/nama..." : "Cari investor..."}
                aria-label="Cari hasil"
                className="w-full sm:w-[230px] rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] pl-9 pr-3 py-2.5 text-xs text-[var(--md-sys-color-on-surface)] placeholder:text-[var(--md-sys-color-on-surface-variant)] focus:outline-none focus:border-[var(--md-sys-color-primary)]"
              />
            </div>
          </div>
        </div>
      </Card>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5">
        <StatCard
          label="Hasil"
          value={data?.count ?? 0}
          sub={data?.condition_label}
          icon="ph:list-magnifying-glass-duotone"
          tone="primary"
        />
        <StatCard
          label="Mode"
          value={mode === "stocks" ? "Saham" : "Investor"}
          sub="Snapshot kepemilikan"
          icon="ph:swap-duotone"
        />
        <StatCard
          label="Sumber"
          value={data?.data_quality.source?.split("+")[0]?.trim() ?? "—"}
          sub="Tabel read-only"
          icon="ph:database-duotone"
        />
        <StatCard
          label="Delta / T5"
          value="Belum tersedia"
          sub="Butuh periodized holdings"
          icon="ph:warning-duotone"
          tone="down"
        />
      </div>

      {isLoading ? <LoadingBlock label="Menjalankan screener..." /> : null}
      {error ? <ErrorBlock message={`Gagal menjalankan explorer: ${error.message}`} /> : null}

      {data && data.count === 0 && !isLoading ? (
        <EmptyState
          icon="ph:funnel-duotone"
          title="Tidak ada hasil"
          description="Coba ubah kondisi, turunkan ambang, atau kosongkan kata kunci."
        />
      ) : null}

      {data && data.count > 0 ? (
        <Card className="overflow-hidden">
          <div className="p-4 sm:p-5 border-b border-[var(--md-sys-color-outline-variant)]/60">
            <SectionTitle
              icon="ph:list-magnifying-glass-duotone"
              title={mode === "stocks" ? "Hasil screener saham" : "Hasil screener investor"}
              subtitle={data.condition_label}
              action={<Badge tone="primary">{data.count} baris</Badge>}
            />
          </div>

          {mode === "stocks" ? (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[11px]">
                <thead className="bg-[var(--md-sys-color-surface-container-high)]/70 text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                  <tr>
                    <th className="px-4 py-2.5 font-bold">Emiten</th>
                    <th className="px-4 py-2.5 font-bold">Sektor</th>
                    <th className="px-4 py-2.5 font-bold text-right">Harga</th>
                    <th className="px-4 py-2.5 font-bold text-right">MTD</th>
                    <th className="px-4 py-2.5 font-bold text-right">Holders</th>
                    <th className="px-4 py-2.5 font-bold text-right">Pengendali</th>
                    <th className="px-4 py-2.5 font-bold text-right">Publik</th>
                    <th className="px-4 py-2.5 font-bold text-right">Top holder</th>
                    <th className="px-4 py-2.5 font-bold text-right">Foreign 5D</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                  {stockRows.map((row) => (
                    <tr key={row.ticker} className="hover:bg-[var(--md-sys-color-surface-container-high)]/40">
                      <td className="px-4 py-2.5">
                        <div className="font-mono font-bold text-[var(--md-sys-color-primary)]">
                          {row.ticker}
                        </div>
                        <div className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] max-w-[230px] line-clamp-1">
                          {row.name}
                        </div>
                      </td>
                      <td className="px-4 py-2.5 text-[10px] text-[var(--md-sys-color-on-surface-variant)]">
                        {row.sector}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono">
                        {row.price === null ? "—" : row.price.toLocaleString("id-ID")}
                      </td>
                      <td className={`px-4 py-2.5 text-right font-mono font-bold ${pctClass(row.mtd_pct)}`}>
                        {fmtSignedPct(row.mtd_pct)}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono">{fmtNumber(row.holder_count)}</td>
                      <td className="px-4 py-2.5 text-right font-mono">{fmtPct(row.controlling_pct)}</td>
                      <td className="px-4 py-2.5 text-right font-mono">{fmtPct(row.public_pct)}</td>
                      <td className="px-4 py-2.5 text-right font-mono font-bold">{fmtPct(row.max_holder_pct)}</td>
                      <td className={`px-4 py-2.5 text-right font-mono ${pctClass(row.foreign_5d)}`}>
                        {row.foreign_5d === null ? "—" : row.foreign_5d.toLocaleString("id-ID", { maximumFractionDigits: 0 })}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[11px]">
                <thead className="bg-[var(--md-sys-color-surface-container-high)]/70 text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                  <tr>
                    <th className="px-4 py-2.5 font-bold">Investor</th>
                    <th className="px-4 py-2.5 font-bold text-right">Emiten</th>
                    <th className="px-4 py-2.5 font-bold text-right">Total porsi</th>
                    <th className="px-4 py-2.5 font-bold text-right">Porsi max</th>
                    <th className="px-4 py-2.5 font-bold text-right">Pengendali</th>
                    <th className="px-4 py-2.5 font-bold text-right">Substantial</th>
                    <th className="px-4 py-2.5 font-bold text-right">Sektor</th>
                    <th className="px-4 py-2.5 font-bold">Contoh emiten</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                  {investorRows.map((row) => (
                    <tr key={row.name} className="hover:bg-[var(--md-sys-color-surface-container-high)]/40">
                      <td className="px-4 py-2.5 font-medium max-w-[360px]">
                        <span className="line-clamp-2">{row.name}</span>
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono font-bold">{fmtNumber(row.ticker_count)}</td>
                      <td className="px-4 py-2.5 text-right font-mono">{fmtPct(row.total_pct)}</td>
                      <td className="px-4 py-2.5 text-right font-mono font-bold">{fmtPct(row.max_pct)}</td>
                      <td className="px-4 py-2.5 text-right font-mono">{fmtNumber(row.controlling_count)}</td>
                      <td className="px-4 py-2.5 text-right font-mono">{fmtNumber(row.substantial_count)}</td>
                      <td className="px-4 py-2.5 text-right font-mono">{fmtNumber(row.sector_count)}</td>
                      <td className="px-4 py-2.5">
                        <div className="flex flex-wrap gap-1">
                          {row.sample_tickers.map((ticker) => (
                            <span
                              key={ticker}
                              className="rounded border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] px-1.5 py-0.5 font-mono text-[9px] text-[var(--md-sys-color-primary)]"
                            >
                              {ticker}
                            </span>
                          ))}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="p-4 border-t border-[var(--md-sys-color-outline-variant)]/60">
            <div className="flex flex-wrap items-center gap-2 text-[9px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
              <span>Harga per {fmtDate(stockRows[0]?.price_date)}</span>
              <span className="opacity-40">•</span>
              <span>{data.data_quality.source}</span>
              <span className="opacity-40">•</span>
              <span>Snapshot, bukan delta bulanan</span>
            </div>
          </div>
        </Card>
      ) : null}

      {data ? (
        <Card className="p-4 sm:p-5">
          <SectionTitle
            icon="ph:info-duotone"
            title="Kondisi yang belum tersedia"
            subtitle="Transparansi cakupan data"
          />
          <div className="mt-3 grid grid-cols-1 md:grid-cols-2 gap-2.5">
            {data.unsupported_conditions.map((item) => (
              <div
                key={item.id}
                className="rounded-xl border border-[var(--md-sys-color-outline-variant)]/60 bg-[var(--md-sys-color-surface-container-high)]/40 p-3"
              >
                <div className="flex items-center gap-1.5 text-[11px] font-bold">
                  <Icon icon="ph:minus-circle-duotone" width="14" className="text-[var(--md-sys-color-on-surface-variant)]" />
                  {item.label}
                </div>
                <p className="mt-1 text-[10px] text-[var(--md-sys-color-on-surface-variant)] leading-relaxed">
                  {item.reason}
                </p>
              </div>
            ))}
          </div>
          <div className="mt-3">
            <DataNote tone="warning">
              <ul className="list-disc pl-4 space-y-1">
                {data.data_quality.notes.map((note) => (
                  <li key={note}>{note}</li>
                ))}
              </ul>
            </DataNote>
          </div>
        </Card>
      ) : null}
    </div>
  );
}

function pctClass(value: number | null | undefined): string {
  const tone = toneFor(value);
  if (tone === "up") return "text-emerald-600 dark:text-emerald-400";
  if (tone === "down") return "text-rose-600 dark:text-rose-400";
  return "text-[var(--md-sys-color-on-surface-variant)]";
}

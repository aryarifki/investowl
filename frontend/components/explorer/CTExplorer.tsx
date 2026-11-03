"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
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
} from "@/components/research/ui";
import { fmtNumber, toneFor } from "@/components/research/format";
import { StockBadges } from "@/components/research/StockBadges";

type Mode = "stocks" | "investors";
type Category = "kepemilikan" | "transaksi" | "advanced";
type SortOrder = "asc" | "desc";

interface ConditionOption {
  id: string;
  label: string;
}

interface ExplorerFilters {
  ownership_ranges: string[];
  sid_ranges: string[];
  value_ranges: string[];
  mktcap_tiers: Array<{ id: string; label: string }>;
  retail_ranges: string[];
  portfolio_ranges: string[];
  investor_origins: string[];
  investor_types: Record<string, string[]>;
}

interface ExplorerPeriod {
  last_update_date: string | null;
  month_prev: string;
  month_curr: string;
  gl_month: string;
  month_labels: Record<string, string>;
  month_keys: string[];
}

interface ExplorerMatch {
  ticker: string;
  issuer?: string;
  delta: number;
}

interface ExplorerTickerValue {
  ticker: string;
  net_value_m: number;
}

interface ExplorerRow {
  ticker?: string;
  issuer?: string;
  name?: string;
  badges?: string[];
  badge?: string | null;
  conglomerate?: string | null;
  konglo?: string | null;
  lf?: string;
  lf_label?: string;
  market_cap_b?: number | null;
  price?: number | null;
  close?: number | null;
  mtd_pct?: number | null;
  net_pct?: number | null;
  holder_count?: number | null;
  sid_change?: number | null;
  sid?: number | null;
  sid_prev?: number | null;
  period_prev?: string;
  period_last?: string;
  net_value_m?: number | null;
  count?: number | null;
  pct_change?: number | null;
  latest?: number | null;
  holder_name?: string;
  best?: number | null;
  match_count?: number | null;
  matches?: ExplorerMatch[];
  ticker_count?: number | null;
  tickers?: string[] | ExplorerTickerValue[];
  abs_value_m?: number | null;
  gl_rp_m?: number | null;
  pct?: number | null;
}

interface ExplorerResponse {
  mode: Mode;
  category: Category;
  condition: string;
  condition_label: string;
  count: number;
  total: number;
  limit: number;
  offset: number;
  results: ExplorerRow[];
  conditions: ConditionOption[];
  sorts: Array<{ id: string; label: string }>;
  filters: ExplorerFilters;
  period: ExplorerPeriod;
  source: string;
  data_quality: {
    ct_baseline: boolean;
    periodized_holdings: boolean;
    t5_transactions: boolean;
    gl: boolean;
    market_cap: boolean;
    notes: string[];
  };
}

interface Column {
  key: string;
  label: string;
  align?: "right";
  sort?: string;
  render: (row: ExplorerRow, index: number) => React.ReactNode;
}

const CONSTANT_CONDITION_LABELS: Record<string, string> = {
  bertambah: "Net Buy / Bertambah",
  berkurang: "Net Sell / Berkurang",
  sidNaik: "SID Bertambah",
  sidTurun: "SID Berkurang",
  naikPorsi: "Big Player Menambah Porsi Bulan Ini",
  aktifBeli: "Pembelian Aktif oleh Big Player",
  buyback: "Emiten Buyback Bulan Ini",
  mayoritas: "Pemegang Saham Mayoritas Menambah Porsi",
  baru: "Masuknya Big Player Baru Bulan Ini",
  retailTurun: "Kepemilikan Retail Menurun",
  hiddenNaik: "Hidden Big Player Meningkat",
  foreignNaik: "Kepemilikan Foreign Meningkat",
  masukFlat: "Big Player Masuk (Harga Belum Naik Signifikan)",
  foreign3Bulan: "Foreign Naik 3 Bulan Beruntun",
  retail3Bulan: "Retail Keluar 3 Bulan Beruntun",
  sid3Turun: "SID Turun 3 Bulan Beruntun",
  sid3Naik: "SID Naik 3 Bulan Beruntun",
  retailRendah: "Kepemilikan Retail Rendah",
  portofolioNaik: "Portofolio Investor Naik Bulan Ini",
  portofolioTurun: "Portofolio Investor Turun Bulan Ini",
  investorAktif: "Investor Aktif Bertransaksi Sebulan Terakhir",
  investorNambah: "Investor Menambah Porsi Sebulan Terakhir",
};

const STOCK_ADVANCED_IDS = [
  "naikPorsi",
  "aktifBeli",
  "buyback",
  "mayoritas",
  "baru",
  "retailTurun",
  "hiddenNaik",
  "foreignNaik",
  "masukFlat",
  "foreign3Bulan",
  "retail3Bulan",
  "sid3Turun",
  "sid3Naik",
  "retailRendah",
];

const INVESTOR_ADVANCED_IDS = [
  "portofolioNaik",
  "portofolioTurun",
  "investorAktif",
  "investorNambah",
];

const RETAIL_RANGES = ["<1", "1-3", "3-5"];
const PORTFOLIO_RANGES = ["<3", "3-10", ">10"];
const OWNERSHIP_RANGE_OPTIONS = [
  { id: ">10", label: ">10%" },
  { id: "5-10", label: "5% - 10%" },
  { id: "1-5", label: "1% - 5%" },
  { id: "<1", label: "<1%" },
];
const SID_RANGE_OPTIONS = [
  { id: "<1", label: "<1%" },
  { id: "1-3", label: "1% - 3%" },
  { id: "3-10", label: "3% - 10%" },
  { id: ">10", label: ">10%" },
];
const VALUE_RANGE_OPTIONS = [
  { id: "<5M", label: "< 5M" },
  { id: "5-100M", label: "5M - 100M" },
  { id: ">100M", label: "> 100M" },
];
const RETAIL_RANGE_OPTIONS = [
  { id: "<1", label: "<1%" },
  { id: "1-3", label: "1% - 3%" },
  { id: "3-5", label: "3% - 5%" },
];
const PORTFOLIO_RANGE_OPTIONS = [
  { id: "<3", label: "<3%" },
  { id: "3-10", label: "3% - 10%" },
  { id: ">10", label: ">10%" },
];
const MKTCAP_TIERS = [
  { id: "big", label: "Big Cap", title: ">50T" },
  { id: "mid", label: "Mid Cap", title: "5T-50T" },
  { id: "midsmall", label: "Mid-Small Cap", title: "1T-5T" },
  { id: "small", label: "Small Cap", title: "300M-1T" },
  { id: "micro", label: "Micro Cap", title: "<300M" },
];
const LOCAL_TYPES = [
  { id: "ID", label: "Individual" },
  { id: "CP", label: "Corporate" },
  { id: "IB", label: "Financial Institution" },
  { id: "OTHER", label: "Others" },
];
const FOREIGN_TYPES = [
  { id: "CP", label: "Corporate" },
  { id: "IB", label: "Financial Institution" },
  { id: "ID", label: "Individual" },
  { id: "MF", label: "Mutual Fund" },
  { id: "OTHER", label: "Others" },
];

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

function defaultCondition(mode: Mode, category: Category): string {
  if (category === "advanced") {
    return mode === "stocks" ? "naikPorsi" : "portofolioNaik";
  }
  return "bertambah";
}

function conditionsFor(mode: Mode, category: Category): ConditionOption[] {
  if (category === "kepemilikan") {
    const ids = mode === "stocks"
      ? ["bertambah", "berkurang", "sidNaik", "sidTurun"]
      : ["bertambah", "berkurang"];
    const short: Record<string, string> = {
      bertambah: "Net Buy",
      berkurang: "Net Sell",
      sidNaik: "SID Bertambah",
      sidTurun: "SID Berkurang",
    };
    return ids.map((id) => ({ id, label: short[id] ?? id }));
  }
  if (category === "transaksi") {
    return ["bertambah", "berkurang"].map((id) => ({
      id,
      label: id === "bertambah" ? "Net Buy" : "Net Sell",
    }));
  }
  const ids = mode === "stocks" ? STOCK_ADVANCED_IDS : INVESTOR_ADVANCED_IDS;
  return ids.map((id) => ({ id, label: CONSTANT_CONDITION_LABELS[id] ?? id }));
}

function fmtExplorerPct(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const abs = Math.abs(value);
  let text: string;
  if (abs >= 9.95) text = String(Math.round(abs));
  else if (abs >= 0.995) text = abs.toFixed(1);
  else text = abs.toFixed(2);
  return `${value >= 0 ? "+" : "-"}${text}%`;
}

function fmtExplorerValM(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const sign = value < 0 ? "-" : "+";
  const abs = Math.abs(value);
  let display = abs;
  let unit = "M";
  if (abs >= 1000) {
    display = abs / 1000;
    unit = "T";
  }
  const digits = display >= 100 ? 0 : display >= 10 ? 1 : 2;
  return `${sign}${display.toFixed(digits)} ${unit}`;
}

function fmtMtd(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}%`;
}

function fmtPlainPct(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value.toFixed(2)}%`;
}

function fmtPortfolioPct(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}%`;
}

function fmtSidDelta(diff: number | null | undefined, pct: number | null | undefined): string {
  if (diff === null || diff === undefined) return "—";
  const diffText = `${diff >= 0 ? "+" : "-"}${Math.abs(diff).toLocaleString("id-ID")} SID`;
  return `${diffText} | ${fmtExplorerPct(pct)}`;
}

function csvCell(value: unknown): string {
  const text = value === null || value === undefined ? "" : String(value);
  if (/[",\r\n]/.test(text)) return `"${text.replace(/"/g, '""')}"`;
  return text;
}

function toggleValue(values: string[], value: string): string[] {
  if (!values.includes(value)) return [...values, value];
  if (values.length === 1) return values;
  return values.filter((item) => item !== value);
}

export default function CTExplorer({ embedded = false }: { embedded?: boolean } = {}) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const modeParam = searchParams.get("mode");
  const initialMode: Mode = modeParam === "investors" ? "investors" : "stocks";
  const [mode, setMode] = useState<Mode>(initialMode);
  const [category, setCategory] = useState<Category>("kepemilikan");
  const [condition, setCondition] = useState("bertambah");
  const [ownershipRanges, setOwnershipRanges] = useState<string[]>([">10"]);
  const [sidRanges, setSidRanges] = useState<string[]>([">10"]);
  const [mktcapTier, setMktcapTier] = useState("big");
  const [transaksiRange, setTransaksiRange] = useState("<5M");
  const [origin, setOrigin] = useState("Local");
  const [localTypes, setLocalTypes] = useState<string[]>(LOCAL_TYPES.map((item) => item.id));
  const [foreignTypes, setForeignTypes] = useState<string[]>(FOREIGN_TYPES.map((item) => item.id));
  const [retailRanges, setRetailRanges] = useState<string[]>(RETAIL_RANGES);
  const [portfolioRanges, setPortfolioRanges] = useState<string[]>(PORTFOLIO_RANGES);
  const [sort, setSort] = useState("default");
  const [order, setOrder] = useState<SortOrder>("desc");
  const [limit, setLimit] = useState(50);
  const [offset, setOffset] = useState(0);

  useEffect(() => {
    if (modeParam === "investors" && mode !== "investors") {
      setMode("investors");
    } else if (modeParam === "stocks" && mode !== "stocks") {
      setMode("stocks");
    }
  }, [modeParam]);

  const isSidCondition = condition === "sidNaik" || condition === "sidTurun";
  const isPortfolioCondition =
    condition === "portofolioNaik" || condition === "portofolioTurun";

  const queryString = useMemo(() => {
    const params = new URLSearchParams();
    params.set("mode", mode);
    params.set("category", category);
    params.set("condition", condition);
    params.set("mktcap_tier", mktcapTier);
    params.set("transaksi_range", transaksiRange);
    params.set("sort", sort);
    params.set("order", order);
    params.set("limit", String(limit));
    params.set("offset", String(offset));

    if (category === "kepemilikan") {
      params.set("ranges", (isSidCondition ? sidRanges : ownershipRanges).join(","));
    }
    if (category === "advanced" && condition === "retailRendah") {
      params.set("retail_ranges", retailRanges.join(","));
    }
    if (category === "advanced" && isPortfolioCondition) {
      params.set("portfolio_ranges", portfolioRanges.join(","));
    }
    if (mode === "investors") {
      params.set("investor_origin", origin);
      params.set(
        "investor_types",
        (origin === "Local" ? localTypes : foreignTypes).join(",")
      );
    }
    return params.toString();
  }, [
    mode,
    category,
    condition,
    mktcapTier,
    transaksiRange,
    sort,
    order,
    limit,
    offset,
    isSidCondition,
    isPortfolioCondition,
    sidRanges,
    ownershipRanges,
    retailRanges,
    portfolioRanges,
    origin,
    localTypes,
    foreignTypes,
  ]);

  const { data, error, isLoading, isValidating } = useSWR<ExplorerResponse>(
    `/api/v1/ownership/explorer/ct?${queryString}`,
    fetcher
  );

  const conditions = useMemo(() => {
    const fallback = conditionsFor(mode, category);
    if (category !== "advanced") return fallback;
    const apiConditions = data?.conditions ?? [];
    return fallback.map((item) => {
      const fromApi = apiConditions.find((candidate) => candidate.id === item.id);
      return fromApi ?? item;
    });
  }, [mode, category, data?.conditions]);

  const rows = data?.results ?? [];
  const total = data?.total ?? 0;
  const shown = data?.count ?? rows.length;

  const changeMode = (nextMode: Mode) => {
    setMode(nextMode);
    setCondition(defaultCondition(nextMode, category));
    setSort("default");
    setOffset(0);
    const params = new URLSearchParams(window.location.search);
    params.set("mode", nextMode);
    router.replace(`/explorer?${params.toString()}`, { scroll: false });
  };

  const changeCategory = (nextCategory: Category) => {
    setCategory(nextCategory);
    setCondition(defaultCondition(mode, nextCategory));
    setSort("default");
    setOffset(0);
  };

  const changeCondition = (nextCondition: string) => {
    setCondition(nextCondition);
    setSort("default");
    setOffset(0);
  };

  const resetAll = () => {
    if (category !== "advanced") setCondition("bertambah");
    setOwnershipRanges([">10"]);
    setSidRanges([">10"]);
    setMktcapTier("big");
    setTransaksiRange("<5M");
    setOrigin("Local");
    setLocalTypes(LOCAL_TYPES.map((item) => item.id));
    setForeignTypes(FOREIGN_TYPES.map((item) => item.id));
    setRetailRanges(RETAIL_RANGES);
    setPortfolioRanges(PORTFOLIO_RANGES);
    setSort("default");
    setOrder("desc");
    setOffset(0);
  };

  const toggleSort = (column: Column) => {
    if (!column.sort) return;
    setOffset(0);
    if (sort === column.sort) {
      setOrder((previous) => (previous === "asc" ? "desc" : "asc"));
      return;
    }
    setSort(column.sort);
    setOrder(column.sort === "ticker" || column.sort === "name" ? "asc" : "desc");
  };

  const columns = useMemo(
    () => buildColumns(mode, category, condition, data?.period),
    [mode, category, condition, data?.period]
  );

  const exportCsv = () => {
    const header =
      mode === "stocks"
        ? [
            "Saham",
            "Perubahan (%)",
            "Delta SID",
            "SID",
            "Net Value Transaksi (M)",
            "Frekuensi Transaksi",
            "Perubahan (%)",
            "Terkini (%)",
            "Harga MTD (%)",
            "Market Cap (M)",
          ]
        : [
            "Investor",
            "Saham yang Cocok",
            "Net Value Transaksi (M)",
            "Frekuensi Transaksi",
            "Jumlah Saham",
            "Nilai Transaksi (M)",
            "G/L (Rp M)",
            "G/L (%)",
            "Tipe",
          ];
    const body = rows.map((row) =>
      mode === "stocks"
        ? [
            row.ticker,
            row.net_pct,
            row.sid_change,
            row.sid,
            row.net_value_m,
            row.count,
            row.pct_change,
            row.latest,
            row.mtd_pct,
            row.market_cap_b,
          ]
        : [
            row.name,
            (row.matches ?? [])
              .map((match) => `${match.ticker} ${fmtExplorerPct(match.delta)}`)
              .join("; "),
            row.net_value_m,
            row.count,
            row.ticker_count,
            row.abs_value_m,
            row.gl_rp_m,
            row.pct,
            row.lf_label ?? row.lf,
          ]
    );
    const csv = [header, ...body]
      .map((line) => line.map(csvCell).join(","))
      .join("\r\n");
    const blob = new Blob([`\uFEFF${csv}`], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `investowl-ct-explorer-${mode}-${category}-${new Date()
      .toISOString()
      .slice(0, 10)}.csv`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  };

  const originTypeOptions = origin === "Local" ? LOCAL_TYPES : FOREIGN_TYPES;
  const originTypes = origin === "Local" ? localTypes : foreignTypes;

  return (
    <div className={embedded ? "space-y-4" : "max-w-7xl mx-auto space-y-4"}>
      {!embedded && (
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
          <div className="flex items-center gap-3.5">
            <div className="w-11 h-11 sm:w-12 sm:h-12 rounded-2xl bg-[var(--md-sys-color-surface-container)] text-[var(--md-sys-color-primary)] flex items-center justify-center shrink-0 border border-[var(--md-sys-color-outline-variant)] shadow-2xs">
              <Icon icon="ph:funnel-duotone" width="26" />
            </div>
            <div>
              <div className="inline-flex items-center gap-2 text-[9px] font-mono font-bold text-[var(--md-sys-color-primary)] uppercase tracking-wider mb-0.5">
                <span>OWNERSHIP EXPLORER</span>
                <span className="opacity-40">•</span>
                <span>CT PARITY</span>
              </div>
              <h1 className="text-xl sm:text-2xl font-extrabold tracking-tight">
                Explorer Kepemilikan
              </h1>
            </div>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <ResearchTabs />
            <Link
              href="/explorer?source=snapshot"
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container)] px-2.5 py-1.5 text-[10px] sm:text-[11px] font-bold text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)]"
            >
              <Icon icon="ph:database-duotone" width="14" />
              Snapshot
            </Link>
          </div>
        </div>
      )}

      <Card className="p-4 sm:p-5 space-y-4">
        <div className="flex flex-col xl:flex-row xl:items-end justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <Badge tone="primary">CT</Badge>
              <Badge>{mode === "stocks" ? "By Stocks" : "By Investors"}</Badge>
              <span className="text-[10px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                {data?.condition_label ?? CONSTANT_CONDITION_LABELS[condition] ?? condition}
              </span>
              {isValidating && !isLoading ? (
                <span className="animate-pulse text-[9px] font-mono text-[var(--md-sys-color-primary)]">
                  memperbarui…
                </span>
              ) : null}
            </div>
            <h2 className="mt-2 text-lg sm:text-2xl font-extrabold tracking-tight">
              {data ? `${fmtNumber(total)} hasil` : "Menyiapkan explorer..."}
            </h2>
            <p className="mt-1 text-[11px] text-[var(--md-sys-color-on-surface-variant)] max-w-2xl leading-relaxed">
              Screener server-side dari baseline CT: kepemilikan, transaksi T5,
              SID, market cap, dan G/L peak-capital.
              {data?.period?.last_update_date
                ? ` Tanggal update ${data.period.last_update_date}.`
                : ""}
            </p>
          </div>

          <div className="flex flex-col sm:flex-row gap-2 w-full xl:w-auto">
            <div className="flex rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] p-1">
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
                By Investors
              </button>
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
                By Stocks
              </button>
            </div>

            {category === "advanced" ? (
              <select
                value={condition}
                onChange={(event) => changeCondition(event.target.value)}
                aria-label="Kondisi explorer"
                className="rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] px-3 py-2 text-[11px] font-semibold text-[var(--md-sys-color-on-surface)] focus:outline-none focus:border-[var(--md-sys-color-primary)]"
              >
                {conditions.map((option) => (
                  <option key={option.id} value={option.id}>
                    {option.label}
                  </option>
                ))}
              </select>
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {conditions.map((option) => {
                  const active = condition === option.id;
                  const positive = option.id === "bertambah" || option.id === "sidNaik";
                  return (
                    <button
                      key={option.id}
                      type="button"
                      onClick={() => changeCondition(option.id)}
                      className={`rounded-lg border px-3 py-1.5 text-[11px] font-bold transition-all ${
                        active
                          ? positive
                            ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-700 dark:text-emerald-400"
                            : "border-rose-500/40 bg-rose-500/15 text-rose-700 dark:text-rose-400"
                          : "border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)]"
                      }`}
                    >
                      {option.label}
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        <div className="flex flex-wrap gap-1.5">
          {(
            [
              { id: "kepemilikan", label: "Kepemilikan", icon: "ph:chart-pie-slice-duotone" },
              { id: "transaksi", label: "Transaksi", icon: "ph:swap-duotone" },
              { id: "advanced", label: "Advanced", icon: "ph:sparkle-duotone" },
            ] as Array<{ id: Category; label: string; icon: string }>
          ).map((item) => {
            const active = category === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => changeCategory(item.id)}
                className={`flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-[11px] font-bold transition-all ${
                  active
                    ? "border-[var(--md-sys-color-primary)] bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)]"
                    : "border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)]"
                }`}
              >
                <Icon icon={item.icon} width="14" />
                {item.label}
              </button>
            );
          })}
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 border-t border-[var(--md-sys-color-outline-variant)]/60 pt-4">
          <div className="space-y-3">
            {category === "kepemilikan" ? (
              <PillGroup
                label={isSidCondition ? "Perubahan SID" : "Perubahan Kepemilikan"}
                options={isSidCondition ? SID_RANGE_OPTIONS : OWNERSHIP_RANGE_OPTIONS}
                selected={isSidCondition ? sidRanges : ownershipRanges}
                onToggle={(value) => {
                  setOffset(0);
                  if (isSidCondition) {
                    setSidRanges((previous) => toggleValue(previous, value));
                  } else {
                    setOwnershipRanges((previous) => toggleValue(previous, value));
                  }
                }}
              />
            ) : null}

            {category === "transaksi" ? (
              <PillGroup
                label="Nilai Transaksi (M = Miliar Rupiah)"
                options={VALUE_RANGE_OPTIONS}
                selected={[transaksiRange]}
                onToggle={(value) => {
                  setOffset(0);
                  setTransaksiRange(value);
                }}
              />
            ) : null}

            {category === "advanced" && condition === "retailRendah" ? (
              <PillGroup
                label="Rentang % Retail"
                options={RETAIL_RANGE_OPTIONS}
                selected={retailRanges}
                onToggle={(value) => {
                  setOffset(0);
                  setRetailRanges((previous) => toggleValue(previous, value));
                }}
              />
            ) : null}

            {category === "advanced" && isPortfolioCondition ? (
              <PillGroup
                label="Rentang G/L Portofolio"
                options={PORTFOLIO_RANGE_OPTIONS}
                selected={portfolioRanges}
                onToggle={(value) => {
                  setOffset(0);
                  setPortfolioRanges((previous) => toggleValue(previous, value));
                }}
              />
            ) : null}

            {mode === "stocks" && condition !== "retailRendah" ? (
              <PillGroup
                label="Market Cap"
                options={MKTCAP_TIERS}
                selected={[mktcapTier]}
                onToggle={(value) => {
                  setOffset(0);
                  setMktcapTier(value);
                }}
              />
            ) : null}
          </div>

          <div className="space-y-3">
            {mode === "investors" ? (
              <>
                <PillGroup
                  label="Asal Investor"
                  options={[
                    { id: "Local", label: "Local" },
                    { id: "Foreign", label: "Foreign" },
                  ]}
                  selected={[origin]}
                  onToggle={(value) => {
                    setOffset(0);
                    setOrigin(value);
                  }}
                />
                <PillGroup
                  label={`Tipe Investor (${origin})`}
                  options={originTypeOptions}
                  selected={originTypes}
                  onToggle={(value) => {
                    setOffset(0);
                    if (origin === "Local") {
                      setLocalTypes((previous) => toggleValue(previous, value));
                    } else {
                      setForeignTypes((previous) => toggleValue(previous, value));
                    }
                  }}
                />
              </>
            ) : null}

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={resetAll}
                className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--md-sys-color-outline-variant)] px-3 py-1.5 text-[10px] font-bold text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)]"
              >
                <Icon icon="ph:arrow-counter-clockwise-duotone" width="13" />
                Reset filter
              </button>
              <button
                type="button"
                onClick={exportCsv}
                disabled={!rows.length}
                className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--md-sys-color-outline-variant)] px-3 py-1.5 text-[10px] font-bold text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)] disabled:opacity-40"
              >
                <Icon icon="ph:download-simple-duotone" width="13" />
                CSV
              </button>
              <label className="inline-flex items-center gap-1.5 text-[10px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                Baris
                <select
                  value={limit}
                  onChange={(event) => {
                    setOffset(0);
                    setLimit(Number(event.target.value));
                  }}
                  className="rounded-md border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] px-1.5 py-1 text-[10px]"
                >
                  {[25, 50, 100, 200].map((value) => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          </div>
        </div>
      </Card>

      <Card className="overflow-hidden">
        <div className="p-4 sm:p-5 border-b border-[var(--md-sys-color-outline-variant)]/60">
          <SectionTitle
            icon="ph:table-duotone"
            title={data?.condition_label ?? "Hasil explorer"}
            subtitle={`${fmtNumber(shown)} dari ${fmtNumber(total)} baris · ${mode === "stocks" ? "By Stocks" : "By Investors"}`}
            action={
              <div className="flex items-center gap-2">
                <Badge tone="primary">{category}</Badge>
                <Badge>{mode}</Badge>
              </div>
            }
          />
        </div>

        {isLoading ? <div className="p-4"><LoadingBlock label="Menghitung explorer..." /></div> : null}
        {error ? (
          <div className="p-4">
            <ErrorBlock message={`Gagal memuat explorer: ${error.message}`} />
          </div>
        ) : null}

        {!isLoading && !error && rows.length === 0 ? (
          <div className="p-4">
            <EmptyState
              icon="ph:funnel-duotone"
              title="Tidak ada hasil"
              description="Kombinasi default CT memang bisa menghasilkan 0 baris. Longgarkan rentang kepemilikan, ganti market cap, atau tambah tipe investor."
            />
          </div>
        ) : null}

        {!isLoading && !error && rows.length > 0 ? (
          <>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[11px]">
                <thead className="bg-[var(--md-sys-color-surface-container-high)]/70 text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                  <tr>
                    {columns.map((column) => {
                      const active = column.sort && sort === column.sort;
                      return (
                        <th
                          key={column.key}
                          className={`px-3 py-2.5 font-bold ${column.align === "right" ? "text-right" : ""}`}
                        >
                          {column.sort ? (
                            <button
                              type="button"
                              onClick={() => toggleSort(column)}
                              className={`inline-flex items-center gap-1 ${
                                active ? "text-[var(--md-sys-color-primary)]" : ""
                              }`}
                            >
                              {column.label}
                              <Icon
                                icon={
                                  active
                                    ? order === "desc"
                                      ? "ph:sort-descending-duotone"
                                      : "ph:sort-ascending-duotone"
                                    : "ph:arrows-down-up-duotone"
                                }
                                width="12"
                                className={active ? "opacity-100" : "opacity-40"}
                              />
                            </button>
                          ) : (
                            column.label
                          )}
                        </th>
                      );
                    })}
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                  {rows.map((row, index) => (
                    <tr
                      key={`${row.ticker ?? row.name ?? "row"}-${index}`}
                      className="hover:bg-[var(--md-sys-color-surface-container-high)]/40"
                    >
                      {columns.map((column) => (
                        <td
                          key={column.key}
                          className={`px-3 py-2.5 ${column.align === "right" ? "text-right font-mono" : ""}`}
                        >
                          {column.render(row, index)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="p-4 border-t border-[var(--md-sys-color-outline-variant)]/60 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <span className="text-[9px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                Offset {offset} · {shown} baris · total {total}
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setOffset((previous) => Math.max(0, previous - limit))}
                  disabled={offset <= 0}
                  className="rounded-lg border border-[var(--md-sys-color-outline-variant)] px-3 py-1.5 text-[10px] font-bold disabled:opacity-40"
                >
                  Sebelumnya
                </button>
                <button
                  type="button"
                  onClick={() => setOffset((previous) => previous + limit)}
                  disabled={offset + shown >= total}
                  className="rounded-lg border border-[var(--md-sys-color-outline-variant)] px-3 py-1.5 text-[10px] font-bold disabled:opacity-40"
                >
                  Berikutnya
                </button>
              </div>
            </div>
          </>
        ) : null}
      </Card>

      <Card className="p-4 sm:p-5">
        <SectionTitle
          icon="ph:database-duotone"
          title="Kualitas data"
          subtitle="Sumber dan batas interpretasi"
        />
        <div className="mt-3 grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_280px] gap-3">
          <DataNote>
            <ul className="list-disc pl-4 space-y-1">
              {(data?.data_quality?.notes ?? [
                "Explorer dihitung server-side dari baseline CT.",
                "G/L memakai peak-capital dan tidak masuk jalur sinyal.",
              ]).map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          </DataNote>
          <div className="grid grid-cols-2 gap-2 text-[10px] font-mono content-start">
            <QualityRow label="CT baseline" ok={Boolean(data?.data_quality?.ct_baseline)} />
            <QualityRow label="Periodized" ok={Boolean(data?.data_quality?.periodized_holdings)} />
            <QualityRow label="T5" ok={Boolean(data?.data_quality?.t5_transactions)} />
            <QualityRow label="G/L" ok={Boolean(data?.data_quality?.gl)} />
            <QualityRow label="Market cap" ok={Boolean(data?.data_quality?.market_cap)} />
            <QualityRow label="Bukan sinyal" ok />
          </div>
        </div>
      </Card>
    </div>
  );
}

function PillGroup({
  label,
  options,
  selected,
  onToggle,
}: {
  label: string;
  options: Array<{ id: string; label: string; title?: string }>;
  selected: string[];
  onToggle: (value: string) => void;
}) {
  return (
    <div>
      <div className="text-[9px] font-mono font-bold uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)] mb-1.5">
        {label}
      </div>
      <div className="flex flex-wrap gap-1.5">
        {options.map((option) => {
          const active = selected.includes(option.id);
          return (
            <button
              key={option.id}
              type="button"
              title={option.title}
              onClick={() => onToggle(option.id)}
              className={`rounded-lg border px-2.5 py-1.5 text-[10px] font-bold transition-all ${
                active
                  ? "border-[var(--md-sys-color-primary)] bg-[var(--md-sys-color-primary-container)] text-[var(--md-sys-color-on-primary-container)]"
                  : "border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-on-surface-variant)]"
              }`}
            >
              {option.label}
            </button>
          );
        })}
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

function tickerValueItems(tickers: ExplorerRow["tickers"]): ExplorerTickerValue[] {
  if (!Array.isArray(tickers) || tickers.length === 0) return [];
  if (typeof tickers[0] === "string") return [];
  return tickers as ExplorerTickerValue[];
}

function mtdMonthLabel(period: ExplorerPeriod | undefined): string {
  const month = (period?.last_update_date ?? "").split(" ")[1];
  return month ? month.slice(0, 3) : "Okt";
}

function sidMonthLabel(period: ExplorerPeriod | undefined): string {
  return (period?.month_curr ?? "September").slice(0, 3);
}

function buildColumns(
  mode: Mode,
  category: Category,
  condition: string,
  period: ExplorerPeriod | undefined
): Column[] {
  const numberColumn: Column = {
    key: "no",
    label: "#",
    align: "right",
    render: (_row, index) => (
      <span className="text-[10px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
        {index + 1}
      </span>
    ),
  };

  if (mode === "stocks") {
    const tickerColumn: Column = {
      key: "ticker",
      label: "Saham",
      sort: "ticker",
      render: (row) =>
        row.ticker ? (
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
        ) : (
          "—"
        ),
    };
    const mtdColumn: Column = {
      key: "mtd",
      label: `Δ Harga (${mtdMonthLabel(period)})`,
      align: "right",
      sort: "mtd",
      render: (row) => (
        <span className={toneTextClass(toneFor(row.mtd_pct))}>
          {fmtMtd(row.mtd_pct)}
        </span>
      ),
    };

    if (category === "kepemilikan") {
      if (condition === "sidNaik" || condition === "sidTurun") {
        const month = sidMonthLabel(period);
        return [
          numberColumn,
          tickerColumn,
          {
            key: "sid_delta",
            label: `Δ SID (${month})`,
            align: "right",
            sort: "sid_amount",
            render: (row) => (
              <span className={toneTextClass(toneFor(row.net_pct))}>
                {fmtSidDelta(row.sid_change, row.net_pct)}
              </span>
            ),
          },
          {
            key: "sid",
            label: `SID (${month})`,
            align: "right",
            sort: "sid_value",
            render: (row) => fmtNumber(row.sid, 0),
          },
          mtdColumn,
        ];
      }
      return [
        numberColumn,
        tickerColumn,
        {
          key: "net",
          label: "Δ Kepemilikan >1%",
          align: "right",
          sort: "net",
          render: (row) => (
            <span className={toneTextClass(toneFor(row.net_pct))}>
              {fmtExplorerPct(row.net_pct)}
            </span>
          ),
        },
        mtdColumn,
      ];
    }

    if (category === "transaksi") {
      return [
        numberColumn,
        tickerColumn,
        {
          key: "net",
          label: "Net Value Transaksi",
          align: "right",
          sort: "net",
          render: (row) => (
            <span className={toneTextClass(toneFor(row.net_value_m))}>
              {fmtExplorerValM(row.net_value_m)}
            </span>
          ),
        },
        {
          key: "count",
          label: "Frekuensi Transaksi",
          align: "right",
          sort: "count",
          render: (row) => fmtNumber(row.count, 0),
        },
        mtdColumn,
      ];
    }

    const advancedColumns: Column[] = [numberColumn, tickerColumn];
    if (condition === "aktifBeli") {
      advancedColumns.push(
        {
          key: "count",
          label: "Frekuensi Transaksi",
          align: "right",
          sort: "count",
          render: (row) => fmtNumber(row.count, 0),
        },
        {
          key: "net",
          label: "Total Perubahan (Rp)",
          align: "right",
          sort: "net",
          render: (row) => (
            <span className={toneTextClass(toneFor(row.net_value_m))}>
              {fmtExplorerValM(row.net_value_m)}
            </span>
          ),
        }
      );
    } else if (condition === "buyback" || condition === "mayoritas") {
      advancedColumns.push(
        {
          key: "pct",
          label: "Perubahan Kepemilikan",
          align: "right",
          sort: "pct",
          render: (row) => (
            <span className={toneTextClass(toneFor(row.pct_change))}>
              {fmtExplorerPct(row.pct_change)}
            </span>
          ),
        },
        {
          key: "net",
          label: "Perubahan (Rp)",
          align: "right",
          sort: "net",
          render: (row) => (
            <span className={toneTextClass(toneFor(row.net_value_m))}>
              {fmtExplorerValM(row.net_value_m)}
            </span>
          ),
        }
      );
    } else if (condition === "baru") {
      advancedColumns.push({
        key: "pct",
        label: "Perubahan Kepemilikan",
        align: "right",
        sort: "pct",
        render: (row) => (
          <span className={toneTextClass(toneFor(row.pct_change))}>
            {fmtExplorerPct(row.pct_change)}
          </span>
        ),
      });
    } else if (condition === "masukFlat") {
      advancedColumns.push(
        {
          key: "pct",
          label: "Perubahan Kepemilikan",
          align: "right",
          sort: "pct",
          render: (row) => (
            <span className={toneTextClass(toneFor(row.pct_change))}>
              {fmtExplorerPct(row.pct_change)}
            </span>
          ),
        },
        {
          key: "net",
          label: "Transaksi Bulan Ini",
          align: "right",
          sort: "net",
          render: (row) => (
            <span className={toneTextClass(toneFor(row.net_value_m))}>
              {fmtExplorerValM(row.net_value_m)}
            </span>
          ),
        }
      );
    } else if (condition === "sid3Turun" || condition === "sid3Naik") {
      advancedColumns.push(
        {
          key: "sid_diff",
          label: "Perubahan SID (3 Bulan)",
          align: "right",
          sort: "sid_change",
          render: (row) => (
            <span className={toneTextClass(toneFor(row.pct_change))}>
              {fmtSidDelta(row.sid_change, row.pct_change)}
            </span>
          ),
        },
        {
          key: "latest",
          label: "SID Terkini",
          align: "right",
          sort: "latest",
          render: (row) => fmtNumber(row.latest, 0),
        }
      );
    } else if (condition === "retailRendah") {
      advancedColumns.push({
        key: "latest",
        label: "% Retail",
        align: "right",
        sort: "latest",
        render: (row) => fmtPlainPct(row.latest),
      });
    } else if (
      condition === "retailTurun" ||
      condition === "hiddenNaik" ||
      condition === "foreignNaik"
    ) {
      advancedColumns.push(
        {
          key: "pct",
          label: "Perubahan",
          align: "right",
          sort: "pct",
          render: (row) => (
            <span className={toneTextClass(toneFor(row.pct_change))}>
              {fmtExplorerPct(row.pct_change)}
            </span>
          ),
        },
        {
          key: "latest",
          label: "% Terkini",
          align: "right",
          sort: "latest",
          render: (row) => fmtPlainPct(row.latest),
        }
      );
    } else if (condition === "foreign3Bulan" || condition === "retail3Bulan") {
      advancedColumns.push(
        {
          key: "pct",
          label: "Perubahan (3 Bulan)",
          align: "right",
          sort: "pct",
          render: (row) => (
            <span className={toneTextClass(toneFor(row.pct_change))}>
              {fmtExplorerPct(row.pct_change)}
            </span>
          ),
        },
        {
          key: "latest",
          label: "% Terkini",
          align: "right",
          sort: "latest",
          render: (row) => fmtPlainPct(row.latest),
        }
      );
    } else {
      advancedColumns.push({
        key: "pct",
        label: "Perubahan Kepemilikan",
        align: "right",
        sort: "pct",
        render: (row) => (
          <span className={toneTextClass(toneFor(row.pct_change))}>
            {fmtExplorerPct(row.pct_change)}
          </span>
        ),
      });
    }
    advancedColumns.push(mtdColumn);
    return advancedColumns;
  }

  const nameColumn: Column = {
    key: "name",
    label: "Investor",
    sort: "name",
    render: (row) =>
      row.name ? (
        <Link
          href={`/ownership?tab=investor&name=${encodeURIComponent(row.name)}`}
          className="font-semibold text-[var(--md-sys-color-primary)] hover:underline"
        >
          {row.name}
        </Link>
      ) : (
        "—"
      ),
  };

  if (category === "kepemilikan") {
    return [
      numberColumn,
      nameColumn,
      {
        key: "matches",
        label: "Saham yang Cocok",
        sort: "matches",
        render: (row) => {
          const matches = row.matches ?? [];
          if (!matches.length) return "—";
          return (
            <div className="flex flex-wrap items-center gap-1">
              {matches.slice(0, 2).map((match) => (
                <span
                  key={match.ticker}
                  className={`inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 font-mono text-[9px] ${
                    match.delta >= 0
                      ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400"
                      : "border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-400"
                  }`}
                >
                  <Link
                    href={`/ownership?tab=saham&ticker=${encodeURIComponent(match.ticker)}`}
                    className="hover:underline"
                  >
                    {match.ticker}
                  </Link>
                  <span>{fmtExplorerPct(match.delta)}</span>
                </span>
              ))}
              {matches.length > 2 ? (
                <span className="rounded-md border border-[var(--md-sys-color-outline-variant)] px-1.5 py-0.5 text-[9px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                  +{matches.length - 2} lagi
                </span>
              ) : null}
            </div>
          );
        },
      },
    ];
  }

  if (category === "transaksi") {
    return [
      numberColumn,
      nameColumn,
      {
        key: "net",
        label: "Net Value Transaksi",
        align: "right",
        sort: "net",
        render: (row) => (
          <span className={toneTextClass(toneFor(row.net_value_m))}>
            {fmtExplorerValM(row.net_value_m)}
          </span>
        ),
      },
      {
        key: "count",
        label: "Frekuensi Transaksi",
        align: "right",
        sort: "count",
        render: (row) => fmtNumber(row.count, 0),
      },
      {
        key: "ticker_count",
        label: "Jumlah Saham",
        align: "right",
        sort: "ticker_count",
        render: (row) => fmtNumber(row.ticker_count, 0),
      },
    ];
  }

  if (condition === "investorAktif") {
    return [
      numberColumn,
      nameColumn,
      {
        key: "count",
        label: "Frekuensi Transaksi",
        align: "right",
        sort: "count",
        render: (row) => fmtNumber(row.count, 0),
      },
      {
        key: "net",
        label: "Net Transaksi",
        align: "right",
        sort: "net",
        render: (row) => (
          <span className={toneTextClass(toneFor(row.net_value_m))}>
            {fmtExplorerValM(row.net_value_m)}
          </span>
        ),
      },
      {
        key: "abs_value",
        label: "Nilai Transaksi",
        align: "right",
        sort: "abs_value",
        render: (row) => fmtExplorerValM(row.abs_value_m),
      },
    ];
  }

  if (condition === "investorNambah") {
    return [
      numberColumn,
      nameColumn,
      {
        key: "net",
        label: "Net Transaksi",
        align: "right",
        sort: "net",
        render: (row) => (
          <span className={toneTextClass(toneFor(row.net_value_m))}>
            {fmtExplorerValM(row.net_value_m)}
          </span>
        ),
      },
      {
        key: "tickers",
        label: "Saham",
        render: (row) => {
          const tickers = tickerValueItems(row.tickers);
          if (!tickers.length) return "—";
          return (
            <div className="flex flex-wrap items-center gap-1">
              {tickers.slice(0, 2).map((item) => (
                <span
                  key={item.ticker}
                  className={`inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 font-mono text-[9px] ${
                    item.net_value_m >= 0
                      ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400"
                      : "border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-400"
                  }`}
                >
                  <Link
                    href={`/ownership?tab=saham&ticker=${encodeURIComponent(item.ticker)}`}
                    className="hover:underline"
                  >
                    {item.ticker}
                  </Link>
                  <span>{fmtExplorerValM(item.net_value_m)}</span>
                </span>
              ))}
              {tickers.length > 2 ? (
                <span className="rounded-md border border-[var(--md-sys-color-outline-variant)] px-1.5 py-0.5 text-[9px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                  +{tickers.length - 2} lagi
                </span>
              ) : null}
            </div>
          );
        },
      },
    ];
  }

  return [
    numberColumn,
    nameColumn,
    {
      key: "gl",
      label: "G/L (Rp)",
      align: "right",
      sort: "gl",
      render: (row) => (
        <span className={toneTextClass(toneFor(row.gl_rp_m))}>
          {fmtExplorerValM(row.gl_rp_m)}
        </span>
      ),
    },
    {
      key: "pct",
      label: "G/L (%)",
      align: "right",
      sort: "pct",
      render: (row) => (
        <span className={toneTextClass(toneFor(row.pct))}>
          {fmtPortfolioPct(row.pct)}
        </span>
      ),
    },
  ];
}

function toneTextClass(tone: "up" | "down" | "neutral"): string {
  if (tone === "up") return "text-emerald-600 dark:text-emerald-400";
  if (tone === "down") return "text-rose-600 dark:text-rose-400";
  return "";
}

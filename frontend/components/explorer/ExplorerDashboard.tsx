"use client";

import React, { useDeferredValue, useEffect, useMemo, useState } from "react";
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
  StatCard,
} from "@/components/research/ui";
import {
  fmtDate,
  fmtNumber,
  fmtPct,
  fmtSignedPct,
  toneFor,
} from "@/components/research/format";
import { StockBadges } from "@/components/research/StockBadges";

interface Condition {
  id: string;
  label: string;
  available: boolean;
  category?: string;
}

interface ConditionGroup {
  id: string;
  label: string;
}

interface SortOption {
  id: string;
  label: string;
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
  badges?: string[];
  badge?: string | null;
  conglomerate?: string | null;
  konglo?: string | null;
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
  market_cap_b: number | null;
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
  total: number;
  limit: number;
  offset: number;
  results: StockRow[] | InvestorRow[];
  conditions: Condition[];
  condition_groups: ConditionGroup[];
  sorts: SortOption[];
  sectors: string[];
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
type SortOrder = "asc" | "desc";
type MtdFilter = "all" | "up" | "down";
type FlowFilter = "all" | "inflow" | "outflow";

interface Filters {
  sector: string;
  minHolders: string;
  maxHolders: string;
  minControlling: string;
  maxControlling: string;
  minPublic: string;
  maxPublic: string;
  minTopHolder: string;
  maxTopHolder: string;
  minMarketCap: string;
  maxMarketCap: string;
  mtd: MtdFilter;
  foreignFlow: FlowFilter;
  hasTreasury: boolean;
  minTickers: string;
  maxTickers: string;
  minMaxPct: string;
  minSectorCount: string;
}

const EMPTY_FILTERS: Filters = {
  sector: "",
  minHolders: "",
  maxHolders: "",
  minControlling: "",
  maxControlling: "",
  minPublic: "",
  maxPublic: "",
  minTopHolder: "",
  maxTopHolder: "",
  minMarketCap: "",
  maxMarketCap: "",
  mtd: "all",
  foreignFlow: "all",
  hasTreasury: false,
  minTickers: "",
  maxTickers: "",
  minMaxPct: "",
  minSectorCount: "",
};

const PAGE_SIZES = [25, 50, 100, 200];

const STOCK_SORT_FALLBACK: SortOption[] = [
  { id: "default", label: "Default (top holder)" },
  { id: "ticker", label: "Ticker" },
  { id: "name", label: "Nama emiten" },
  { id: "holders", label: "Jumlah pemegang" },
  { id: "controlling", label: "Porsi pengendali" },
  { id: "public", label: "Porsi publik" },
  { id: "top_holder", label: "Porsi top holder" },
  { id: "substantial", label: "Porsi substantial" },
  { id: "treasury", label: "Porsi treasury" },
  { id: "market_cap", label: "Market cap" },
  { id: "mtd", label: "Perubahan MTD" },
  { id: "foreign_5d", label: "Foreign flow 5D" },
];

const INVESTOR_SORT_FALLBACK: SortOption[] = [
  { id: "default", label: "Default (jumlah emiten)" },
  { id: "name", label: "Nama investor" },
  { id: "tickers", label: "Jumlah emiten" },
  { id: "total_pct", label: "Total porsi" },
  { id: "max_pct", label: "Porsi maksimum" },
  { id: "controlling", label: "Jumlah pengendali" },
  { id: "substantial", label: "Jumlah substantial" },
  { id: "sectors", label: "Jumlah sektor" },
];

const STOCK_PRESETS = [
  { id: "controlling_high", label: "Pengendali >50%", icon: "ph:crown-duotone" },
  { id: "public_low", label: "Publik <10%", icon: "ph:users-duotone" },
  { id: "many_holders", label: "Pemegang ≥20", icon: "ph:users-three-duotone" },
  { id: "treasury", label: "Treasury", icon: "ph:bank-duotone" },
  { id: "cross_holding", label: "Cross holding", icon: "ph:share-network-duotone" },
  { id: "foreign_inflow_5d", label: "Foreign inflow", icon: "ph:arrows-down-up-duotone" },
  { id: "price_up_mtd", label: "Harga naik MTD", icon: "ph:trend-up-duotone" },
];

const INVESTOR_PRESETS = [
  { id: "multi_holding", label: "≥5 emiten", icon: "ph:buildings-duotone" },
  { id: "controlling", label: "Punya pengendali", icon: "ph:crown-duotone" },
  { id: "substantial", label: "Porsi ≥5%", icon: "ph:chart-pie-slice-duotone" },
  { id: "cross_sector", label: "Lintas sektor", icon: "ph:share-network-duotone" },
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

function intParam(value: string): string | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  if (!Number.isInteger(parsed) || parsed < 0) return null;
  return String(parsed);
}

function pctParam(value: string): string | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed) || parsed < 0 || parsed > 100) return null;
  return String(parsed);
}

function numberParam(value: string): string | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed) || parsed < 0) return null;
  return String(parsed);
}

function csvCell(value: unknown): string {
  return `"${String(value ?? "").replace(/"/g, '""')}"`;
}

function pctClass(value: number | null | undefined): string {
  const tone = toneFor(value);
  if (tone === "up") return "text-emerald-600 dark:text-emerald-400";
  if (tone === "down") return "text-rose-600 dark:text-rose-400";
  return "text-[var(--md-sys-color-on-surface-variant)]";
}

function SortHeader({
  field,
  label,
  align = "left",
  current,
  order,
  onSort,
}: {
  field: string;
  label: string;
  align?: "left" | "right";
  current: string;
  order: SortOrder;
  onSort: (field: string) => void;
}) {
  const active = current === field;
  return (
    <th
      className={`px-4 py-2.5 font-bold ${align === "right" ? "text-right" : ""}`}
      aria-sort={active ? (order === "asc" ? "ascending" : "descending") : "none"}
    >
      <button
        type="button"
        onClick={() => onSort(field)}
        className={`inline-flex items-center gap-1 hover:text-[var(--md-sys-color-primary)] transition-colors ${
          align === "right" ? "justify-end w-full" : ""
        } ${active ? "text-[var(--md-sys-color-primary)]" : ""}`}
      >
        {label}
        <Icon
          icon={
            active
              ? order === "asc"
                ? "ph:sort-ascending-duotone"
                : "ph:sort-descending-duotone"
              : "ph:arrows-down-up-duotone"
          }
          width="12"
          className={active ? "opacity-100" : "opacity-45"}
        />
      </button>
    </th>
  );
}

export default function ExplorerDashboard({ embedded = false }: { embedded?: boolean } = {}) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const modeParam = searchParams.get("mode");
  const initialMode: Mode = modeParam === "investors" ? "investors" : "stocks";
  const [mode, setMode] = useState<Mode>(initialMode);
  const [condition, setCondition] = useState("all");
  const [query, setQuery] = useState("");
  const [filters, setFilters] = useState<Filters>({ ...EMPTY_FILTERS });
  const [sort, setSort] = useState("default");
  const [order, setOrder] = useState<SortOrder>("desc");
  const [limit, setLimit] = useState(50);
  const [offset, setOffset] = useState(0);
  const deferredQuery = useDeferredValue(query.trim());

  useEffect(() => {
    if (modeParam === "investors" && mode !== "investors") {
      setMode("investors");
    } else if (modeParam === "stocks" && mode !== "stocks") {
      setMode("stocks");
    }
  }, [modeParam]);

  useEffect(() => {
    setOffset(0);
  }, [mode, condition, deferredQuery, filters, sort, order, limit]);

  const queryString = useMemo(() => {
    const params = new URLSearchParams();
    params.set("mode", mode);
    params.set("condition", condition);
    params.set("q", deferredQuery);
    params.set("sort", sort);
    params.set("order", order);
    params.set("limit", String(limit));
    params.set("offset", String(offset));

    if (mode === "stocks") {
      if (filters.sector.trim()) params.set("sector", filters.sector.trim());
      const intFields: Array<[string, string]> = [
        ["min_holders", filters.minHolders],
        ["max_holders", filters.maxHolders],
      ];
      for (const [name, value] of intFields) {
        const parsed = intParam(value);
        if (parsed !== null) params.set(name, parsed);
      }
      const pctFields: Array<[string, string]> = [
        ["min_controlling_pct", filters.minControlling],
        ["max_controlling_pct", filters.maxControlling],
        ["min_public_pct", filters.minPublic],
        ["max_public_pct", filters.maxPublic],
        ["min_top_holder_pct", filters.minTopHolder],
        ["max_top_holder_pct", filters.maxTopHolder],
      ];
      for (const [name, value] of pctFields) {
        const parsed = pctParam(value);
        if (parsed !== null) params.set(name, parsed);
      }
      const minCap = numberParam(filters.minMarketCap);
      if (minCap !== null) params.set("min_market_cap_b", minCap);
      const maxCap = numberParam(filters.maxMarketCap);
      if (maxCap !== null) params.set("max_market_cap_b", maxCap);
      if (filters.mtd !== "all") params.set("mtd", filters.mtd);
      if (filters.foreignFlow !== "all") {
        params.set("foreign_flow", filters.foreignFlow);
      }
      if (filters.hasTreasury) params.set("has_treasury", "true");
    } else {
      const intFields: Array<[string, string]> = [
        ["min_tickers", filters.minTickers],
        ["max_tickers", filters.maxTickers],
        ["min_sector_count", filters.minSectorCount],
      ];
      for (const [name, value] of intFields) {
        const parsed = intParam(value);
        if (parsed !== null) params.set(name, parsed);
      }
      const parsedMaxPct = pctParam(filters.minMaxPct);
      if (parsedMaxPct !== null) params.set("min_max_pct", parsedMaxPct);
    }

    return params.toString();
  }, [mode, condition, deferredQuery, filters, sort, order, limit, offset]);

  const { data, error, isLoading, isValidating } = useSWR<ExplorerResponse>(
    `/api/v1/ownership/explorer?${queryString}`,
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

  const sortOptions =
    data?.sorts ?? (mode === "stocks" ? STOCK_SORT_FALLBACK : INVESTOR_SORT_FALLBACK);
  const sectors = data?.sectors ?? [];
  const conditions: Condition[] =
    data?.conditions ?? [{ id: "all", label: "Semua", available: true }];
  const conditionGroups = data?.condition_groups ?? [];
  const presets = mode === "stocks" ? STOCK_PRESETS : INVESTOR_PRESETS;
  const total = data?.total ?? data?.count ?? 0;
  const shown = data?.count ?? 0;

  const activeFilters = useMemo(() => {
    const items: Array<{ key: string; label: string; clear: () => void }> = [];
    if (condition !== "all") {
      items.push({
        key: "condition",
        label: data?.condition_label ?? condition,
        clear: () => setCondition("all"),
      });
    }
    if (deferredQuery) {
      items.push({
        key: "q",
        label: `Cari: ${deferredQuery}`,
        clear: () => setQuery(""),
      });
    }
    if (mode === "stocks") {
      if (filters.sector) {
        items.push({
          key: "sector",
          label: `Sektor: ${filters.sector}`,
          clear: () => setFilters((prev) => ({ ...prev, sector: "" })),
        });
      }
      if (filters.minHolders) {
        items.push({
          key: "minHolders",
          label: `Holders ≥ ${filters.minHolders}`,
          clear: () => setFilters((prev) => ({ ...prev, minHolders: "" })),
        });
      }
      if (filters.maxHolders) {
        items.push({
          key: "maxHolders",
          label: `Holders ≤ ${filters.maxHolders}`,
          clear: () => setFilters((prev) => ({ ...prev, maxHolders: "" })),
        });
      }
      if (filters.minControlling) {
        items.push({
          key: "minControlling",
          label: `Pengendali ≥ ${filters.minControlling}%`,
          clear: () => setFilters((prev) => ({ ...prev, minControlling: "" })),
        });
      }
      if (filters.maxControlling) {
        items.push({
          key: "maxControlling",
          label: `Pengendali ≤ ${filters.maxControlling}%`,
          clear: () => setFilters((prev) => ({ ...prev, maxControlling: "" })),
        });
      }
      if (filters.minPublic) {
        items.push({
          key: "minPublic",
          label: `Publik ≥ ${filters.minPublic}%`,
          clear: () => setFilters((prev) => ({ ...prev, minPublic: "" })),
        });
      }
      if (filters.maxPublic) {
        items.push({
          key: "maxPublic",
          label: `Publik ≤ ${filters.maxPublic}%`,
          clear: () => setFilters((prev) => ({ ...prev, maxPublic: "" })),
        });
      }
      if (filters.minTopHolder) {
        items.push({
          key: "minTopHolder",
          label: `Top holder ≥ ${filters.minTopHolder}%`,
          clear: () => setFilters((prev) => ({ ...prev, minTopHolder: "" })),
        });
      }
      if (filters.maxTopHolder) {
        items.push({
          key: "maxTopHolder",
          label: `Top holder ≤ ${filters.maxTopHolder}%`,
          clear: () => setFilters((prev) => ({ ...prev, maxTopHolder: "" })),
        });
      }
      if (filters.minMarketCap) {
        items.push({
          key: "minMarketCap",
          label: `Mkt cap ≥ ${filters.minMarketCap} M`,
          clear: () => setFilters((prev) => ({ ...prev, minMarketCap: "" })),
        });
      }
      if (filters.maxMarketCap) {
        items.push({
          key: "maxMarketCap",
          label: `Mkt cap ≤ ${filters.maxMarketCap} M`,
          clear: () => setFilters((prev) => ({ ...prev, maxMarketCap: "" })),
        });
      }
      if (filters.mtd !== "all") {
        items.push({
          key: "mtd",
          label: filters.mtd === "up" ? "MTD naik" : "MTD turun",
          clear: () => setFilters((prev) => ({ ...prev, mtd: "all" })),
        });
      }
      if (filters.foreignFlow !== "all") {
        items.push({
          key: "foreignFlow",
          label: filters.foreignFlow === "inflow" ? "Foreign inflow" : "Foreign outflow",
          clear: () => setFilters((prev) => ({ ...prev, foreignFlow: "all" })),
        });
      }
      if (filters.hasTreasury) {
        items.push({
          key: "hasTreasury",
          label: "Ada treasury",
          clear: () => setFilters((prev) => ({ ...prev, hasTreasury: false })),
        });
      }
    } else {
      if (filters.minTickers) {
        items.push({
          key: "minTickers",
          label: `Emiten ≥ ${filters.minTickers}`,
          clear: () => setFilters((prev) => ({ ...prev, minTickers: "" })),
        });
      }
      if (filters.maxTickers) {
        items.push({
          key: "maxTickers",
          label: `Emiten ≤ ${filters.maxTickers}`,
          clear: () => setFilters((prev) => ({ ...prev, maxTickers: "" })),
        });
      }
      if (filters.minMaxPct) {
        items.push({
          key: "minMaxPct",
          label: `Porsi max ≥ ${filters.minMaxPct}%`,
          clear: () => setFilters((prev) => ({ ...prev, minMaxPct: "" })),
        });
      }
      if (filters.minSectorCount) {
        items.push({
          key: "minSectorCount",
          label: `Sektor ≥ ${filters.minSectorCount}`,
          clear: () => setFilters((prev) => ({ ...prev, minSectorCount: "" })),
        });
      }
    }
    return items;
  }, [condition, data?.condition_label, deferredQuery, filters, mode]);

  const changeMode = (nextMode: Mode) => {
    setMode(nextMode);
    setCondition("all");
    setFilters({ ...EMPTY_FILTERS });
    setSort("default");
    setOrder("desc");
    setOffset(0);
    const params = new URLSearchParams(window.location.search);
    params.set("mode", nextMode);
    router.replace(`/explorer?${params.toString()}`, { scroll: false });
  };

  const resetAll = () => {
    setCondition("all");
    setQuery("");
    setFilters({ ...EMPTY_FILTERS });
    setSort("default");
    setOrder("desc");
    setOffset(0);
  };

  const toggleSort = (field: string) => {
    if (sort === field) {
      setOrder((prev) => (prev === "asc" ? "desc" : "asc"));
      return;
    }
    setSort(field);
    setOrder(field === "ticker" || field === "name" ? "asc" : "desc");
  };

  const exportCsv = () => {
    const header =
      mode === "stocks"
        ? [
            "Ticker",
            "Nama",
            "Sektor",
            "Harga",
            "Tanggal harga",
            "MTD %",
            "Holders",
            "Pengendali %",
            "Publik %",
            "Top holder %",
            "Treasury %",
            "Substantial %",
            "Market cap (miliar Rp)",
            "Foreign 5D",
          ]
        : [
            "Investor",
            "Jumlah emiten",
            "Total porsi %",
            "Porsi max %",
            "Pengendali",
            "Substantial",
            "Sektor",
            "Contoh emiten",
          ];
    const body =
      mode === "stocks"
        ? stockRows.map((row) => [
            row.ticker,
            row.name,
            row.sector,
            row.price,
            row.price_date,
            row.mtd_pct,
            row.holder_count,
            row.controlling_pct,
            row.public_pct,
            row.max_holder_pct,
            row.treasury_pct,
            row.substantial_pct,
            row.market_cap_b,
            row.foreign_5d,
          ])
        : investorRows.map((row) => [
            row.name,
            row.ticker_count,
            row.total_pct,
            row.max_pct,
            row.controlling_count,
            row.substantial_count,
            row.sector_count,
            row.sample_tickers.join(" "),
          ]);
    const csv = [header, ...body]
      .map((line) => line.map(csvCell).join(","))
      .join("\r\n");
    const blob = new Blob([`\uFEFF${csv}`], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `investowl-explorer-${mode}-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  };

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
                <span>SCREENER</span>
              </div>
              <h1 className="text-xl sm:text-2xl font-extrabold tracking-tight">
                Explorer Kepemilikan
              </h1>
            </div>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <ResearchTabs />
            <Link
              href="/explorer?source=parity"
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container)] px-2.5 py-1.5 text-[10px] sm:text-[11px] font-bold text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)]"
            >
              <Icon icon="ph:chart-polar-duotone" width="14" />
              Parity Explorer
            </Link>
          </div>
        </div>
      )}

      <Card className="p-4 sm:p-5">
        <div className="flex flex-col xl:flex-row xl:items-end justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <Badge tone="primary">Snapshot</Badge>
              <Badge>{mode === "stocks" ? "By Saham" : "By Investor"}</Badge>
              <span className="text-[10px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                {data?.condition_label ?? "Memuat kondisi..."}
              </span>
              {isValidating && !isLoading ? (
                <span className="animate-pulse text-[9px] font-mono text-[var(--md-sys-color-primary)]">
                  memperbarui…
                </span>
              ) : null}
            </div>
            <h2 className="mt-2 text-lg sm:text-2xl font-extrabold tracking-tight">
              {data
                ? `${fmtNumber(total)} hasil`
                : "Menyiapkan screener..."}
            </h2>
            <p className="mt-1 text-[11px] text-[var(--md-sys-color-on-surface-variant)] max-w-2xl leading-relaxed">
              Filter server-side terhubung ke SQL view terindeks ownership_staging dan company_shareholders.
              Kondisi Big Player, mutasi majorholder, dan akumulasi asing kini tersedia.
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
                className="w-full sm:w-[240px] rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] pl-9 pr-3 py-2.5 text-xs text-[var(--md-sys-color-on-surface)] placeholder:text-[var(--md-sys-color-on-surface-variant)] focus:outline-none focus:border-[var(--md-sys-color-primary)]"
              />
            </div>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-[var(--md-sys-color-outline-variant)]/50 pt-3">
          <span className="text-[9px] font-mono font-bold uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
            Preset
          </span>
          {presets.map((preset) => (
            <button
              key={preset.id}
              type="button"
              onClick={() => setCondition(preset.id)}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[10px] font-bold transition-colors ${
                condition === preset.id
                  ? "border-[var(--md-sys-color-primary)] bg-[var(--md-sys-color-primary-container)] text-[var(--md-sys-color-on-primary-container)]"
                  : "border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-on-surface-variant)] hover:border-[var(--md-sys-color-primary)]/60"
              }`}
            >
              <Icon icon={preset.icon} width="13" />
              {preset.label}
            </button>
          ))}
          <button
            type="button"
            onClick={resetAll}
            className="ml-auto inline-flex items-center gap-1.5 rounded-lg border border-[var(--md-sys-color-outline-variant)] px-2.5 py-1.5 text-[10px] font-bold text-[var(--md-sys-color-on-surface-variant)] hover:border-rose-400/60 hover:text-rose-600 dark:hover:text-rose-400"
          >
            <Icon icon="ph:arrow-counter-clockwise-duotone" width="13" />
            Reset semua
          </button>
        </div>
      </Card>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5">
        <StatCard
          label="Hasil"
          value={fmtNumber(total)}
          sub={`${fmtNumber(shown)} ditampilkan`}
          icon="ph:list-magnifying-glass-duotone"
          tone="primary"
        />
        <StatCard
          label="Filter aktif"
          value={activeFilters.length}
          sub={activeFilters.length ? "Klik chip untuk menghapus" : "Belum ada filter tambahan"}
          icon="ph:funnel-duotone"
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

      <Card className="p-4 sm:p-5">
        <div className="flex items-start justify-between gap-3">
          <SectionTitle
            icon="ph:sliders-horizontal-duotone"
            title="Filter lanjutan"
            subtitle={
              mode === "stocks"
                ? "Sektor, rentang kepemilikan, harga, dan arus asing"
                : "Skala portofolio dan sebaran sektor"
            }
          />
          <Badge tone={activeFilters.length ? "primary" : "neutral"}>
            {activeFilters.length} aktif
          </Badge>
        </div>

        {mode === "stocks" ? (
          <div className="mt-4 grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-3">
            <div className="sm:col-span-2 xl:col-span-3">
              <label className="text-[9px] font-mono font-bold uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                Kondisi
              </label>
              <select
                value={condition}
                onChange={(event) => setCondition(event.target.value)}
                className="mt-1 w-full rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] px-3 py-2.5 text-[11px] text-[var(--md-sys-color-on-surface)] focus:outline-none focus:border-[var(--md-sys-color-primary)]"
              >
                {conditionGroups.length > 0
                  ? conditionGroups.map((group) => {
                      const items = conditions.filter(
                        (item) => item.category === group.id
                      );
                      if (items.length === 0) return null;
                      return (
                        <optgroup key={group.id} label={group.label}>
                          {items.map((item) => (
                            <option key={item.id} value={item.id}>
                              {item.label}
                            </option>
                          ))}
                        </optgroup>
                      );
                    })
                  : conditions.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.label}
                      </option>
                    ))}
              </select>
            </div>
            <FilterSelect
              label="Sektor"
              value={filters.sector}
              onChange={(value) => setFilters((prev) => ({ ...prev, sector: value }))}
              options={[
                { value: "", label: "Semua sektor" },
                ...sectors.map((item) => ({ value: item, label: item })),
              ]}
            />
            <FilterInput
              label="Min holders"
              value={filters.minHolders}
              onChange={(value) => setFilters((prev) => ({ ...prev, minHolders: value }))}
              placeholder="contoh: 5"
            />
            <FilterInput
              label="Max holders"
              value={filters.maxHolders}
              onChange={(value) => setFilters((prev) => ({ ...prev, maxHolders: value }))}
              placeholder="contoh: 50"
            />
            <FilterInput
              label="Min pengendali (%)"
              value={filters.minControlling}
              onChange={(value) => setFilters((prev) => ({ ...prev, minControlling: value }))}
              placeholder="contoh: 50"
              step="any"
            />
            <FilterInput
              label="Max pengendali (%)"
              value={filters.maxControlling}
              onChange={(value) => setFilters((prev) => ({ ...prev, maxControlling: value }))}
              placeholder="contoh: 80"
              step="any"
            />
            <FilterInput
              label="Min publik (%)"
              value={filters.minPublic}
              onChange={(value) => setFilters((prev) => ({ ...prev, minPublic: value }))}
              placeholder="contoh: 10"
              step="any"
            />
            <FilterInput
              label="Max publik (%)"
              value={filters.maxPublic}
              onChange={(value) => setFilters((prev) => ({ ...prev, maxPublic: value }))}
              placeholder="contoh: 30"
              step="any"
            />
            <FilterInput
              label="Min top holder (%)"
              value={filters.minTopHolder}
              onChange={(value) => setFilters((prev) => ({ ...prev, minTopHolder: value }))}
              placeholder="contoh: 25"
              step="any"
            />
            <FilterInput
              label="Max top holder (%)"
              value={filters.maxTopHolder}
              onChange={(value) => setFilters((prev) => ({ ...prev, maxTopHolder: value }))}
              placeholder="contoh: 75"
              step="any"
            />
            <FilterInput
              label="Min market cap (M)"
              value={filters.minMarketCap}
              onChange={(value) => setFilters((prev) => ({ ...prev, minMarketCap: value }))}
              placeholder="contoh: 10000"
              step="any"
            />
            <FilterInput
              label="Max market cap (M)"
              value={filters.maxMarketCap}
              onChange={(value) => setFilters((prev) => ({ ...prev, maxMarketCap: value }))}
              placeholder="contoh: 100000"
              step="any"
            />
            <FilterSelect
              label="Perubahan MTD"
              value={filters.mtd}
              onChange={(value) =>
                setFilters((prev) => ({ ...prev, mtd: value as MtdFilter }))
              }
              options={[
                { value: "all", label: "Semua arah" },
                { value: "up", label: "Naik MTD" },
                { value: "down", label: "Turun MTD" },
              ]}
            />
            <FilterSelect
              label="Foreign flow 5D"
              value={filters.foreignFlow}
              onChange={(value) =>
                setFilters((prev) => ({ ...prev, foreignFlow: value as FlowFilter }))
              }
              options={[
                { value: "all", label: "Semua arus" },
                { value: "inflow", label: "Net buy" },
                { value: "outflow", label: "Net sell" },
              ]}
            />
            <label className="flex items-center gap-2 rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] px-3 py-2.5 text-[11px] font-bold text-[var(--md-sys-color-on-surface)]">
              <input
                type="checkbox"
                checked={filters.hasTreasury}
                onChange={(event) =>
                  setFilters((prev) => ({ ...prev, hasTreasury: event.target.checked }))
                }
                className="h-3.5 w-3.5 accent-[var(--md-sys-color-primary)]"
              />
              Hanya emiten dengan treasury
            </label>
          </div>
        ) : (
          <div className="mt-4 grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
            <div className="sm:col-span-2 xl:col-span-4">
              <FilterSelect
                label="Kondisi"
                value={condition}
                onChange={(value) => setCondition(value)}
                options={conditions.map((item) => ({
                  value: item.id,
                  label: item.label,
                }))}
              />
            </div>
            <FilterInput
              label="Min emiten"
              value={filters.minTickers}
              onChange={(value) => setFilters((prev) => ({ ...prev, minTickers: value }))}
              placeholder="contoh: 5"
            />
            <FilterInput
              label="Max emiten"
              value={filters.maxTickers}
              onChange={(value) => setFilters((prev) => ({ ...prev, maxTickers: value }))}
              placeholder="contoh: 50"
            />
            <FilterInput
              label="Min porsi max (%)"
              value={filters.minMaxPct}
              onChange={(value) => setFilters((prev) => ({ ...prev, minMaxPct: value }))}
              placeholder="contoh: 5"
              step="any"
            />
            <FilterInput
              label="Min sektor"
              value={filters.minSectorCount}
              onChange={(value) => setFilters((prev) => ({ ...prev, minSectorCount: value }))}
              placeholder="contoh: 2"
            />
          </div>
        )}

        <div className="mt-4 flex flex-col lg:flex-row lg:items-end gap-3">
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 flex-1">
            <FilterSelect
              label="Urutkan"
              value={sort}
              onChange={(value) => setSort(value)}
              options={sortOptions.map((item) => ({ value: item.id, label: item.label }))}
            />
            <div>
              <label className="text-[9px] font-mono font-bold uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                Arah
              </label>
              <button
                type="button"
                onClick={() => setOrder((prev) => (prev === "asc" ? "desc" : "asc"))}
                className="mt-1 flex w-full items-center justify-between rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] px-3 py-2.5 text-[11px] font-bold text-[var(--md-sys-color-on-surface)] hover:border-[var(--md-sys-color-primary)]/60"
              >
                {order === "asc" ? "Ascending" : "Descending"}
                <Icon
                  icon={
                    order === "asc"
                      ? "ph:sort-ascending-duotone"
                      : "ph:sort-descending-duotone"
                  }
                  width="15"
                />
              </button>
            </div>
            <FilterSelect
              label="Baris per halaman"
              value={String(limit)}
              onChange={(value) => setLimit(Number(value))}
              options={PAGE_SIZES.map((size) => ({
                value: String(size),
                label: `${size} baris`,
              }))}
            />
          </div>
          <button
            type="button"
            onClick={exportCsv}
            disabled={shown === 0}
            className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] px-3.5 py-2.5 text-[11px] font-bold text-[var(--md-sys-color-on-surface)] hover:border-[var(--md-sys-color-primary)]/60 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <Icon icon="ph:download-simple-duotone" width="15" />
            Export CSV
          </button>
        </div>

        {activeFilters.length > 0 ? (
          <div className="mt-4 flex flex-wrap items-center gap-1.5 border-t border-[var(--md-sys-color-outline-variant)]/50 pt-3">
            {activeFilters.map((item) => (
              <button
                key={item.key}
                type="button"
                onClick={item.clear}
                title="Hapus filter"
                className="inline-flex items-center gap-1 rounded-full border border-[var(--md-sys-color-primary)]/25 bg-[var(--md-sys-color-primary-container)]/60 px-2.5 py-1 text-[9px] font-mono font-bold text-[var(--md-sys-color-on-primary-container)] hover:border-rose-400/60 hover:text-rose-600 dark:hover:text-rose-400"
              >
                {item.label}
                <Icon icon="ph:x-duotone" width="10" />
              </button>
            ))}
          </div>
        ) : null}
      </Card>

      {isLoading ? <LoadingBlock label="Menjalankan screener..." /> : null}
      {error ? <ErrorBlock message={`Gagal menjalankan explorer: ${error.message}`} /> : null}

      {data && total === 0 && !isLoading ? (
        <EmptyState
          icon="ph:funnel-duotone"
          title="Tidak ada hasil"
          description="Coba ubah kondisi, longgarkan rentang, atau hapus beberapa filter."
        />
      ) : null}

      {data && total > 0 ? (
        <Card className="overflow-hidden">
          <div className="p-4 sm:p-5 border-b border-[var(--md-sys-color-outline-variant)]/60">
            <SectionTitle
              icon="ph:list-magnifying-glass-duotone"
              title={mode === "stocks" ? "Hasil screener saham" : "Hasil screener investor"}
              subtitle={data.condition_label}
              action={
                <Badge tone="primary">
                  {fmtNumber(shown)} / {fmtNumber(total)}
                </Badge>
              }
            />
          </div>

          {mode === "stocks" ? (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[11px]">
                <thead className="bg-[var(--md-sys-color-surface-container-high)]/70 text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                  <tr>
                    <SortHeader
                      field="ticker"
                      label="Emiten"
                      current={sort}
                      order={order}
                      onSort={toggleSort}
                    />
                    <th className="px-4 py-2.5 font-bold">Sektor</th>
                    <SortHeader
                      field="mtd"
                      label="Harga / MTD"
                      align="right"
                      current={sort}
                      order={order}
                      onSort={toggleSort}
                    />
                    <SortHeader
                      field="holders"
                      label="Holders"
                      align="right"
                      current={sort}
                      order={order}
                      onSort={toggleSort}
                    />
                    <SortHeader
                      field="controlling"
                      label="Pengendali"
                      align="right"
                      current={sort}
                      order={order}
                      onSort={toggleSort}
                    />
                    <SortHeader
                      field="public"
                      label="Publik"
                      align="right"
                      current={sort}
                      order={order}
                      onSort={toggleSort}
                    />
                    <SortHeader
                      field="top_holder"
                      label="Top holder"
                      align="right"
                      current={sort}
                      order={order}
                      onSort={toggleSort}
                    />
                    <SortHeader
                      field="market_cap"
                      label="Mkt cap (M)"
                      align="right"
                      current={sort}
                      order={order}
                      onSort={toggleSort}
                    />
                    <SortHeader
                      field="foreign_5d"
                      label="Foreign 5D"
                      align="right"
                      current={sort}
                      order={order}
                      onSort={toggleSort}
                    />
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                  {stockRows.map((row) => (
                    <tr
                      key={row.ticker}
                      className="hover:bg-[var(--md-sys-color-surface-container-high)]/40"
                    >
                      <td className="px-4 py-2.5">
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
                        <div className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] max-w-[230px] line-clamp-1">
                          {row.name}
                        </div>
                      </td>
                      <td className="px-4 py-2.5 text-[10px] text-[var(--md-sys-color-on-surface-variant)]">
                        {row.sector}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono">
                        <div>{row.price === null ? "—" : row.price.toLocaleString("id-ID")}</div>
                        <div className={`text-[10px] font-bold ${pctClass(row.mtd_pct)}`}>
                          {fmtSignedPct(row.mtd_pct)}
                        </div>
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono">
                        {fmtNumber(row.holder_count)}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono">
                        {fmtPct(row.controlling_pct)}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono">
                        {fmtPct(row.public_pct)}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono font-bold">
                        {fmtPct(row.max_holder_pct)}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono">
                        {row.market_cap_b === null
                          ? "—"
                          : `${fmtNumber(row.market_cap_b, 0)} M`}
                      </td>
                      <td
                        className={`px-4 py-2.5 text-right font-mono ${pctClass(row.foreign_5d)}`}
                      >
                        {row.foreign_5d === null
                          ? "—"
                          : row.foreign_5d.toLocaleString("id-ID", {
                              maximumFractionDigits: 0,
                            })}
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
                    <SortHeader
                      field="name"
                      label="Investor"
                      current={sort}
                      order={order}
                      onSort={toggleSort}
                    />
                    <SortHeader
                      field="tickers"
                      label="Emiten"
                      align="right"
                      current={sort}
                      order={order}
                      onSort={toggleSort}
                    />
                    <SortHeader
                      field="total_pct"
                      label="Total porsi"
                      align="right"
                      current={sort}
                      order={order}
                      onSort={toggleSort}
                    />
                    <SortHeader
                      field="max_pct"
                      label="Porsi max"
                      align="right"
                      current={sort}
                      order={order}
                      onSort={toggleSort}
                    />
                    <SortHeader
                      field="controlling"
                      label="Pengendali"
                      align="right"
                      current={sort}
                      order={order}
                      onSort={toggleSort}
                    />
                    <SortHeader
                      field="substantial"
                      label="Substantial"
                      align="right"
                      current={sort}
                      order={order}
                      onSort={toggleSort}
                    />
                    <SortHeader
                      field="sectors"
                      label="Sektor"
                      align="right"
                      current={sort}
                      order={order}
                      onSort={toggleSort}
                    />
                    <th className="px-4 py-2.5 font-bold">Contoh emiten</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                  {investorRows.map((row) => (
                    <tr
                      key={row.name}
                      className="hover:bg-[var(--md-sys-color-surface-container-high)]/40"
                    >
                      <td className="px-4 py-2.5 font-medium max-w-[360px]">
                        <Link
                          href={`/ownership?tab=investor&name=${encodeURIComponent(row.name)}`}
                          className="line-clamp-2 hover:text-[var(--md-sys-color-primary)] hover:underline"
                        >
                          {row.name}
                        </Link>
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono font-bold">
                        {fmtNumber(row.ticker_count)}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono">
                        {fmtPct(row.total_pct)}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono font-bold">
                        {fmtPct(row.max_pct)}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono">
                        {fmtNumber(row.controlling_count)}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono">
                        {fmtNumber(row.substantial_count)}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono">
                        {fmtNumber(row.sector_count)}
                      </td>
                      <td className="px-4 py-2.5">
                        <div className="flex flex-wrap gap-1">
                          {row.sample_tickers.map((ticker) => (
                            <Link
                              key={ticker}
                              href={`/ownership?tab=saham&ticker=${encodeURIComponent(ticker)}`}
                              className="rounded border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] px-1.5 py-0.5 font-mono text-[9px] text-[var(--md-sys-color-primary)] hover:border-[var(--md-sys-color-primary)]/60"
                            >
                              {ticker}
                            </Link>
                          ))}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-t border-[var(--md-sys-color-outline-variant)]/60 p-4">
            <div className="text-[9px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
              Menampilkan {fmtNumber(shown)} dari {fmtNumber(total)} baris
              {mode === "stocks" ? ` • Harga per ${fmtDate(stockRows[0]?.price_date)}` : ""}
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setOffset(Math.max(0, offset - limit))}
                disabled={offset === 0}
                className="rounded-lg border border-[var(--md-sys-color-outline-variant)] px-2.5 py-1.5 text-[10px] font-bold text-[var(--md-sys-color-on-surface-variant)] disabled:cursor-not-allowed disabled:opacity-40 hover:border-[var(--md-sys-color-primary)]/60"
              >
                Sebelumnya
              </button>
              <span className="text-[9px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                {total === 0 ? "0" : `${fmtNumber(offset + 1)}–${fmtNumber(offset + shown)}`}
              </span>
              <button
                type="button"
                onClick={() => setOffset(offset + limit)}
                disabled={offset + limit >= total}
                className="rounded-lg border border-[var(--md-sys-color-outline-variant)] px-2.5 py-1.5 text-[10px] font-bold text-[var(--md-sys-color-on-surface-variant)] disabled:cursor-not-allowed disabled:opacity-40 hover:border-[var(--md-sys-color-primary)]/60"
              >
                Berikutnya
              </button>
            </div>
          </div>

          <div className="px-4 pb-4">
            <div className="flex flex-wrap items-center gap-2 text-[9px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
              <span>{data.data_quality.source}</span>
              <span className="opacity-40">•</span>
              <span>Snapshot, bukan delta bulanan</span>
              <span className="opacity-40">•</span>
              <span>Market cap = listed shares IDX</span>
              <span className="opacity-40">•</span>
              <span>Sorting & filter di server</span>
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
                  <Icon
                    icon="ph:minus-circle-duotone"
                    width="14"
                    className="text-[var(--md-sys-color-on-surface-variant)]"
                  />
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

function FilterInput({
  label,
  value,
  onChange,
  placeholder,
  step = "1",
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  step?: string;
}) {
  return (
    <div>
      <label className="text-[9px] font-mono font-bold uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
        {label}
      </label>
      <input
        type="number"
        min="0"
        step={step}
        inputMode={step === "1" ? "numeric" : "decimal"}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder}
        className="mt-1 w-full rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] px-3 py-2.5 text-[11px] font-mono text-[var(--md-sys-color-on-surface)] placeholder:text-[var(--md-sys-color-on-surface-variant)]/60 focus:outline-none focus:border-[var(--md-sys-color-primary)]"
      />
    </div>
  );
}

function FilterSelect({
  label,
  value,
  onChange,
  options,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: Array<{ value: string; label: string }>;
}) {
  return (
    <div>
      <label className="text-[9px] font-mono font-bold uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
        {label}
      </label>
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="mt-1 w-full rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] px-3 py-2.5 text-[11px] text-[var(--md-sys-color-on-surface)] focus:outline-none focus:border-[var(--md-sys-color-primary)]"
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </div>
  );
}

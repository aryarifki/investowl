"use client";

import React, { useState, useMemo, useRef, useEffect } from "react";
import Link from "next/link";
import useSWR from "swr";
import { Icon } from "@iconify/react";
import {
  ResponsiveContainer,
  ComposedChart,
  Line,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  ReferenceLine,
} from "recharts";
import { fmtRp, fmtRadarFlow, signedColor } from "@/lib/format";
import { useAppStore } from "@/store/useAppStore";

const fetcher = (url: string) =>
  fetch(url).then((res) => {
    if (!res.ok) throw new Error("Gagal mengambil data rotasi sektor");
    return res.json();
  });

interface BenchmarkInfo {
  code: string;
  name: string;
  close: number;
  ret_1d: number;
  value: number;
  market_state?: "NORMAL" | "WARNING" | "CRASH" | "BOTTOMING" | "RECOVERY_TESTING" | "CONFIRMED_BOTTOM";
}

interface SectorItem {
  code: string;
  name: string;
  db_sector: string;
  icon: string;
  color: string;
  close: number;
  ret_1d: number;
  ret_5d: number;
  ret_20d: number;
  value: number;
  value_share_pct: number;
  foreign_net_1d: number;
  foreign_net_5d: number;
  foreign_net_20d: number;
  foreign_state: "INFLOW SURGE" | "HIDDEN DISTRIBUTION" | "SECTOR EXODUS" | "BOTTOMING" | "NORMAL";
  foreign_state_label: string;
  rs_ratio: number;
  rs_momentum: number;
  quadrant: "Leading" | "Weakening" | "Lagging" | "Improving";
  top_stocks: string[];
}

interface SectorSummaryResponse {
  date: string;
  benchmark: BenchmarkInfo;
  macro_market_state?: "NORMAL" | "WARNING" | "CRASH" | "BOTTOMING" | "RECOVERY_TESTING" | "CONFIRMED_BOTTOM";
  total_sector_value: number;
  total_foreign_net_1d?: number;
  sectors: SectorItem[];
}

interface SectorHistoryPoint {
  date: string;
  close: number;
  value: number;
  foreign_net: number;
  cumulative_foreign_flow: number;
  rs_ratio: number;
}

interface BrokerMover {
  broker_code: string;
  broker_name: string;
  net_value: number;
}

interface SectorHistoryResponse {
  sector: string;
  name: string;
  count: number;
  data: SectorHistoryPoint[];
  savior_brokers: BrokerMover[];
  culprit_brokers: BrokerMover[];
}

const SECTOR_STORAGE_KEY = "investowl_sector_rotation_selected";
const TIMEFRAME_STORAGE_KEY = "investowl_sector_rotation_timeframe";
const QUADRANT_STORAGE_KEY = "investowl_sector_rotation_quadrant";

export default function SectorRotationDashboard() {
  const [timeframe, setTimeframe] = useState<"1d" | "5d" | "20d">("1d");
  const [selectedQuadrant, setSelectedQuadrant] = useState<string>("all");
  const [selectedSector, setSelectedSector] = useState<string | null>("IDXTECHNO");
  const [isRefreshing, setIsRefreshing] = useState(false);

  const radarDetailRef = useRef<HTMLDivElement>(null);

  // Restore state from URL search params or localStorage on mount
  useEffect(() => {
    try {
      const params = new URLSearchParams(window.location.search);
      const urlSector = params.get("sector");
      const savedSector = localStorage.getItem(SECTOR_STORAGE_KEY);
      if (urlSector) {
        setSelectedSector(urlSector);
      } else if (savedSector !== null && savedSector !== "") {
        setSelectedSector(savedSector);
      }

      const savedTf = localStorage.getItem(TIMEFRAME_STORAGE_KEY);
      if (savedTf === "1d" || savedTf === "5d" || savedTf === "20d") {
        setTimeframe(savedTf);
      }

      const savedQ = localStorage.getItem(QUADRANT_STORAGE_KEY);
      if (savedQ) {
        setSelectedQuadrant(savedQ);
      }
    } catch {}
  }, []);

  const handleSelectSector = (sec: string | null) => {
    setSelectedSector(sec);
    try {
      if (sec) {
        localStorage.setItem(SECTOR_STORAGE_KEY, sec);
        const url = new URL(window.location.href);
        url.searchParams.set("sector", sec);
        window.history.replaceState(null, "", url.toString());
      } else {
        localStorage.removeItem(SECTOR_STORAGE_KEY);
        const url = new URL(window.location.href);
        url.searchParams.delete("sector");
        window.history.replaceState(null, "", url.toString());
      }
    } catch {}
  };

  const handleTimeframeChange = (tf: "1d" | "5d" | "20d") => {
    setTimeframe(tf);
    try {
      localStorage.setItem(TIMEFRAME_STORAGE_KEY, tf);
    } catch {}
  };

  const handleQuadrantChange = (q: string) => {
    setSelectedQuadrant(q);
    try {
      localStorage.setItem(QUADRANT_STORAGE_KEY, q);
    } catch {}
  };

  const { data, isLoading, error, mutate } = useSWR<SectorSummaryResponse>(
    "/api/foreign-flow/sectors/summary",
    fetcher,
    { revalidateOnMount: true, revalidateOnFocus: true, dedupingInterval: 5000 }
  );

  const { data: historyData, isLoading: isHistoryLoading, mutate: mutateHistory } = useSWR<SectorHistoryResponse>(
    selectedSector ? `/api/foreign-flow/sectors/history?sector=${selectedSector}&days=30` : null,
    fetcher,
    { revalidateOnMount: true, revalidateOnFocus: true, dedupingInterval: 5000 }
  );

  const handleRefresh = async () => {
    setIsRefreshing(true);
    try {
      await Promise.all([mutate(), mutateHistory()]);
    } finally {
      setTimeout(() => setIsRefreshing(false), 600);
    }
  };

  const lastSyncTimestamp = useAppStore((state) => state.lastSyncTimestamp);

  // Sinkronisasi instan saat tombol Master Sync diklik
  useEffect(() => {
    if (lastSyncTimestamp > 0) {
      handleRefresh();
    }
  }, [lastSyncTimestamp]);

  useEffect(() => {
    const handleSyncEvent = () => {
      handleRefresh();
    };
    window.addEventListener("investowl:sync", handleSyncEvent);
    return () => window.removeEventListener("investowl:sync", handleSyncEvent);
  }, []);

  // Smooth scroll into radar detail when a card is selected
  useEffect(() => {
    if (selectedSector && radarDetailRef.current) {
      const timer = setTimeout(() => {
        radarDetailRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }, 80);
      return () => clearTimeout(timer);
    }
  }, [selectedSector]);

  const filteredSectors = useMemo(() => {
    if (!data?.sectors) return [];
    let list = [...data.sectors];

    if (selectedQuadrant !== "all") {
      list = list.filter((s) => s.quadrant.toLowerCase() === selectedQuadrant.toLowerCase());
    }

    list.sort((a, b) => {
      if (timeframe === "5d") return b.ret_5d - a.ret_5d;
      if (timeframe === "20d") return b.ret_20d - a.ret_20d;
      return b.ret_1d - a.ret_1d;
    });

    return list;
  }, [data?.sectors, selectedQuadrant, timeframe]);

  // Quadrant counts
  const quadrantCounts = useMemo(() => {
    if (!data?.sectors) return { Leading: 0, Improving: 0, Weakening: 0, Lagging: 0 };
    return data.sectors.reduce(
      (acc, s) => {
        acc[s.quadrant] = (acc[s.quadrant] || 0) + 1;
        return acc;
      },
      { Leading: 0, Improving: 0, Weakening: 0, Lagging: 0 } as Record<string, number>
    );
  }, [data?.sectors]);

  // Foreign Exodus state counts across all 11 sectors
  const foreignStateCounts = useMemo(() => {
    if (!data?.sectors) return { surge: 0, warning: 0, exodus: 0, bottoming: 0 };
    return data.sectors.reduce(
      (acc, s) => {
        if (s.foreign_state === "INFLOW SURGE") acc.surge += 1;
        else if (s.foreign_state === "HIDDEN DISTRIBUTION") acc.warning += 1;
        else if (s.foreign_state === "SECTOR EXODUS") acc.exodus += 1;
        else if (s.foreign_state === "BOTTOMING") acc.bottoming += 1;
        return acc;
      },
      { surge: 0, warning: 0, exodus: 0, bottoming: 0 }
    );
  }, [data?.sectors]);

  // Total Foreign Net 1D with comprehensive fallback
  const computedTotalForeign1d = useMemo(() => {
    if (data?.total_foreign_net_1d != null && !Number.isNaN(data.total_foreign_net_1d)) {
      return data.total_foreign_net_1d;
    }
    if (data?.sectors && data.sectors.length > 0) {
      return data.sectors.reduce((acc, s) => acc + (s.foreign_net_1d || 0), 0);
    }
    return 0;
  }, [data]);

  const activeSectorDetail = useMemo(() => {
    if (!selectedSector || !data?.sectors) return null;
    return data.sectors.find((s) => s.code === selectedSector) || null;
  }, [selectedSector, data?.sectors]);

  // Dual-axis history data processing
  const historyTimeline = useMemo(() => {
    return historyData?.data || [];
  }, [historyData]);

  // 1D and 5D Net Foreign flow with multi-source fallback
  const fn1d = useMemo(() => {
    if (activeSectorDetail?.foreign_net_1d != null && !Number.isNaN(activeSectorDetail.foreign_net_1d)) {
      return activeSectorDetail.foreign_net_1d;
    }
    if (historyTimeline.length > 0) {
      return historyTimeline[historyTimeline.length - 1].foreign_net ?? null;
    }
    return null;
  }, [activeSectorDetail?.foreign_net_1d, historyTimeline]);

  const fn5d = useMemo(() => {
    if (activeSectorDetail?.foreign_net_5d != null && !Number.isNaN(activeSectorDetail.foreign_net_5d)) {
      return activeSectorDetail.foreign_net_5d;
    }
    if (historyTimeline.length >= 5) {
      return historyTimeline.slice(-5).reduce((acc, curr) => acc + (curr.foreign_net || 0), 0);
    }
    if (historyTimeline.length > 0) {
      return historyTimeline.reduce((acc, curr) => acc + (curr.foreign_net || 0), 0);
    }
    return null;
  }, [activeSectorDetail?.foreign_net_5d, historyTimeline]);

  const isNetOutflow = useMemo(() => {
    if (!historyTimeline.length) return false;
    return historyTimeline[historyTimeline.length - 1].cumulative_foreign_flow < 0;
  }, [historyTimeline]);

  const gradientOffset = useMemo(() => {
    if (!historyTimeline.length) return 0;
    const flows = historyTimeline.map((d) => d.cumulative_foreign_flow);
    const max = Math.max(...flows);
    const min = Math.min(...flows);
    if (max <= 0) return 0;
    if (min >= 0) return 1;
    return max / (max - min);
  }, [historyTimeline]);

  const formatShortDate = (dateStr: string) => {
    if (!dateStr) return "";
    try {
      const parts = dateStr.split("-");
      if (parts.length === 3) {
        const months = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"];
        return `${parseInt(parts[2], 10)} ${months[parseInt(parts[1], 10) - 1]}`;
      }
      return dateStr;
    } catch {
      return dateStr;
    }
  };

  const getForeignStateBadge = (state: SectorItem["foreign_state"]) => {
    switch (state) {
      case "INFLOW SURGE":
        return {
          label: "INFLOW SURGE",
          icon: "ph:trend-up-bold",
          className: "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border-emerald-500/30",
          dotColor: "bg-emerald-500",
        };
      case "SECTOR EXODUS":
        return {
          label: "SECTOR EXODUS",
          icon: "ph:warning-octagon-fill",
          className: "bg-rose-500/15 text-rose-600 dark:text-rose-400 border-rose-500/30 animate-pulse",
          dotColor: "bg-rose-500",
        };
      case "HIDDEN DISTRIBUTION":
        return {
          label: "HIDDEN DISTRIB",
          icon: "ph:warning-circle-fill",
          className: "bg-amber-500/15 text-amber-600 dark:text-amber-400 border-amber-500/30",
          dotColor: "bg-amber-500",
        };
      case "BOTTOMING":
        return {
          label: "BOTTOMING",
          icon: "ph:arrow-circle-up-fill",
          className: "bg-sky-500/15 text-sky-600 dark:text-sky-400 border-sky-500/30",
          dotColor: "bg-sky-500",
        };
      default:
        return {
          label: "FLOW STABIL",
          icon: "ph:shield-check-duotone",
          className: "bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-on-surface-variant)] border-[var(--md-sys-color-outline-variant)]",
          dotColor: "bg-slate-400",
        };
    }
  };

  if (isLoading) {
    return (
      <div className="py-24 text-center bg-[var(--md-sys-color-surface-container)] rounded-2xl border border-[var(--md-sys-color-outline-variant)] shadow-xs flex flex-col items-center justify-center gap-3">
        <Icon icon="ph:spinner-gap-bold" className="animate-spin text-[var(--md-sys-color-primary)]" width="28" />
        <span className="text-xs font-semibold text-[var(--md-sys-color-on-surface-variant)] uppercase tracking-wider">
          Menganalisis rotasi sektor &amp; radar modal asing...
        </span>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="p-6 text-center bg-[var(--md-sys-color-surface-container-low)] rounded-2xl border border-[var(--md-sys-color-outline-variant)] space-y-2">
        <Icon icon="ph:warning-circle-duotone" width="36" className="text-amber-500 mx-auto" />
        <h3 className="text-sm font-bold text-[var(--md-sys-color-on-surface)]">Gagal Memuat Data Rotasi Sektor</h3>
        <p className="text-xs text-[var(--md-sys-color-on-surface-variant)]">
          Pastikan data `idx_index_summary` dan `broker_flow` telah tersedia di database.
        </p>
      </div>
    );
  }

  const { benchmark, date } = data;

  return (
    <div className="space-y-5">
      {/* MARKET MACRO & ROTATION OVERVIEW CARD */}
      <div className="bg-[var(--md-sys-color-surface-container)] border border-[var(--md-sys-color-outline-variant)] rounded-2xl p-4 sm:p-6 shadow-xs space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-3.5 border-b border-[var(--md-sys-color-outline-variant)]/60 gap-3">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 sm:w-11 sm:h-11 rounded-xl bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-primary)] flex items-center justify-center shrink-0 border border-[var(--md-sys-color-outline-variant)] shadow-2xs">
              <Icon icon="ph:chart-polar-duotone" width="24" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-base sm:text-lg font-extrabold text-[var(--md-sys-color-on-surface)] tracking-tight">
                  Peta Rotasi Sektor &amp; Foreign Exodus Radar
                </h2>
                <div className="flex items-center gap-1.5">
                  <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-on-surface-variant)] border border-[var(--md-sys-color-outline-variant)] font-mono">
                    {date}
                  </span>
                  <button
                    onClick={handleRefresh}
                    disabled={isRefreshing}
                    title="Sinkronkan data rotasi & arus asing bursa"
                    className="p-1 rounded-full text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-primary)] hover:bg-[var(--md-sys-color-surface-container-high)] transition-all cursor-pointer"
                  >
                    <Icon icon="ph:arrows-clockwise-bold" className={isRefreshing ? "animate-spin text-[var(--md-sys-color-primary)]" : ""} width="14" />
                  </button>
                </div>
              </div>
              <p className="text-[11px] text-[var(--md-sys-color-on-surface-variant)] mt-0.5">
                Relative Strength (RRG) 11 sektor IDX dipadukan radar deteksi akumulasi vs eksodus modal asing
              </p>
            </div>
          </div>

          {/* Macro Mini Badges */}
          <div className="flex items-center gap-2.5 self-start sm:self-auto flex-wrap">
            {/* IHSG Benchmark */}
            <div className="flex items-center gap-2.5 p-2 rounded-xl bg-[var(--md-sys-color-surface-container-low)] border border-[var(--md-sys-color-outline-variant)]">
              <div className="flex flex-col">
                <div className="flex items-center gap-1.5">
                  <span className="text-[9px] font-bold text-[var(--md-sys-color-on-surface-variant)] uppercase tracking-wider">
                    IHSG (COMPOSITE)
                  </span>
                  {(data?.macro_market_state || benchmark.market_state) && (
                    <span
                      className={`text-[8px] font-extrabold px-1.5 py-0.2 rounded ${
                        (data?.macro_market_state || benchmark.market_state) === "CRASH"
                          ? "bg-rose-500/15 text-rose-600 dark:text-rose-400 border border-rose-500/30"
                          : (data?.macro_market_state || benchmark.market_state) === "WARNING"
                          ? "bg-amber-500/15 text-amber-600 dark:text-amber-400 border border-amber-500/30"
                          : (data?.macro_market_state || benchmark.market_state) === "BOTTOMING"
                          ? "bg-sky-500/15 text-sky-600 dark:text-sky-400 border border-sky-500/30"
                          : (data?.macro_market_state || benchmark.market_state) === "RECOVERY_TESTING"
                          ? "bg-amber-500/15 text-amber-600 dark:text-amber-400 border border-amber-500/30 animate-pulse"
                          : (data?.macro_market_state || benchmark.market_state) === "CONFIRMED_BOTTOM"
                          ? "bg-emerald-600/15 text-emerald-700 dark:text-emerald-400 border border-emerald-600/30"
                          : "bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-on-surface-variant)]"
                      }`}
                    >
                      {data?.macro_market_state || benchmark.market_state}
                    </span>
                  )}
                </div>
                <span className="text-xs font-extrabold text-[var(--md-sys-color-on-surface)] font-mono">
                  {benchmark.close.toLocaleString("id-ID", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}
                </span>
              </div>
              <span
                className={`text-[10px] font-bold px-1.5 py-0.5 rounded-md ${
                  benchmark.ret_1d >= 0
                    ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border border-emerald-500/30"
                    : "bg-rose-500/15 text-rose-600 dark:text-rose-400 border border-rose-500/30"
                }`}
              >
                {benchmark.ret_1d > 0 ? `+${benchmark.ret_1d}%` : `${benchmark.ret_1d}%`}
              </span>
            </div>

            {/* Total Foreign Net 1D (Guaranteed Always Rendered) */}
            <div className="flex items-center gap-2.5 p-2 rounded-xl bg-[var(--md-sys-color-surface-container-low)] border border-[var(--md-sys-color-outline-variant)]">
              <div className="flex flex-col">
                <span className="text-[9px] font-bold text-[var(--md-sys-color-on-surface-variant)] uppercase tracking-wider">
                  Total Foreign Net (1D)
                </span>
                <div className="flex items-center gap-1.5 mt-0.5">
                  <span
                    className="text-xs sm:text-sm font-extrabold font-mono"
                    style={{ color: signedColor(computedTotalForeign1d) }}
                  >
                    {computedTotalForeign1d > 0 ? `+${fmtRadarFlow(computedTotalForeign1d)}` : fmtRadarFlow(computedTotalForeign1d)}
                  </span>
                  <span
                    className={`text-[9px] font-bold px-1.5 py-0.2 rounded-md ${
                      computedTotalForeign1d > 0
                        ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border border-emerald-500/30"
                        : computedTotalForeign1d < 0
                        ? "bg-rose-500/15 text-rose-600 dark:text-rose-400 border border-rose-500/30"
                        : "bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-on-surface-variant)]"
                    }`}
                  >
                    {computedTotalForeign1d > 0 ? "NET BUY" : computedTotalForeign1d < 0 ? "NET SELL" : "NETRAL"}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* 4 QUADRANTS RRG SUMMARY CARDS */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5">
          {/* LEADING */}
          <button
            onClick={() => setSelectedQuadrant(selectedQuadrant === "leading" ? "all" : "leading")}
            className={`p-3 rounded-xl border text-left transition-all cursor-pointer ${
              selectedQuadrant === "leading"
                ? "bg-emerald-500/15 border-emerald-500 shadow-xs"
                : "bg-[var(--md-sys-color-surface-container-low)] border-[var(--md-sys-color-outline-variant)] hover:border-emerald-500/50"
            }`}
          >
            <div className="flex items-center justify-between text-xs font-semibold mb-1">
              <span className="flex items-center gap-1.5 text-emerald-600 dark:text-emerald-400">
                <span className="w-2.5 h-2.5 rounded-full bg-emerald-500" />
                Leading
              </span>
              <span className="px-1.5 py-0.2 rounded-full text-[10px] font-extrabold bg-emerald-500/20 text-emerald-600 dark:text-emerald-400">
                {quadrantCounts["Leading"] || 0} Sektor
              </span>
            </div>
            <p className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] line-clamp-1">
              Outperforming &amp; Momentum Kuat
            </p>
          </button>

          {/* IMPROVING */}
          <button
            onClick={() => setSelectedQuadrant(selectedQuadrant === "improving" ? "all" : "improving")}
            className={`p-3 rounded-xl border text-left transition-all cursor-pointer ${
              selectedQuadrant === "improving"
                ? "bg-sky-500/15 border-sky-500 shadow-xs"
                : "bg-[var(--md-sys-color-surface-container-low)] border-[var(--md-sys-color-outline-variant)] hover:border-sky-500/50"
            }`}
          >
            <div className="flex items-center justify-between text-xs font-semibold mb-1">
              <span className="flex items-center gap-1.5 text-sky-600 dark:text-sky-400">
                <span className="w-2.5 h-2.5 rounded-full bg-sky-500" />
                Improving
              </span>
              <span className="px-1.5 py-0.2 rounded-full text-[10px] font-extrabold bg-sky-500/20 text-sky-600 dark:text-sky-400">
                {quadrantCounts["Improving"] || 0} Sektor
              </span>
            </div>
            <p className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] line-clamp-1">
              Momentum Bangkit Menuju Outperform
            </p>
          </button>

          {/* WEAKENING */}
          <button
            onClick={() => setSelectedQuadrant(selectedQuadrant === "weakening" ? "all" : "weakening")}
            className={`p-3 rounded-xl border text-left transition-all cursor-pointer ${
              selectedQuadrant === "weakening"
                ? "bg-amber-500/15 border-amber-500 shadow-xs"
                : "bg-[var(--md-sys-color-surface-container-low)] border-[var(--md-sys-color-outline-variant)] hover:border-amber-500/50"
            }`}
          >
            <div className="flex items-center justify-between text-xs font-semibold mb-1">
              <span className="flex items-center gap-1.5 text-amber-600 dark:text-amber-400">
                <span className="w-2.5 h-2.5 rounded-full bg-amber-500" />
                Weakening
              </span>
              <span className="px-1.5 py-0.2 rounded-full text-[10px] font-extrabold bg-amber-500/20 text-amber-600 dark:text-amber-400">
                {quadrantCounts["Weakening"] || 0} Sektor
              </span>
            </div>
            <p className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] line-clamp-1">
              Diatas IHSG tapi Momentum Melambat
            </p>
          </button>

          {/* LAGGING */}
          <button
            onClick={() => setSelectedQuadrant(selectedQuadrant === "lagging" ? "all" : "lagging")}
            className={`p-3 rounded-xl border text-left transition-all cursor-pointer ${
              selectedQuadrant === "lagging"
                ? "bg-rose-500/15 border-rose-500 shadow-xs"
                : "bg-[var(--md-sys-color-surface-container-low)] border-[var(--md-sys-color-outline-variant)] hover:border-rose-500/50"
            }`}
          >
            <div className="flex items-center justify-between text-xs font-semibold mb-1">
              <span className="flex items-center gap-1.5 text-rose-600 dark:text-rose-400">
                <span className="w-2.5 h-2.5 rounded-full bg-rose-500" />
                Lagging
              </span>
              <span className="px-1.5 py-0.2 rounded-full text-[10px] font-extrabold bg-rose-500/20 text-rose-600 dark:text-rose-400">
                {quadrantCounts["Lagging"] || 0} Sektor
              </span>
            </div>
            <p className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] line-clamp-1">
              Underperforming &amp; Aliran Lemah
            </p>
          </button>
        </div>

        {/* FOREIGN ACTION RADAR MINI TICKER */}
        <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-[var(--md-sys-color-outline-variant)]/40 text-[11px]">
          <span className="text-[var(--md-sys-color-on-surface-variant)] font-semibold flex items-center gap-1">
            <Icon icon="ph:radar-duotone" width="14" className="text-[var(--md-sys-color-primary)]" />
            Distribusi Status Asing Sektoral:
          </span>
          <span className="px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20 font-bold">
            {foreignStateCounts.surge} Inflow Surge
          </span>
          <span className="px-2 py-0.5 rounded-full bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20 font-bold">
            {foreignStateCounts.warning} Hidden Distrib
          </span>
          <span className="px-2 py-0.5 rounded-full bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20 font-bold">
            {foreignStateCounts.exodus} Sector Exodus
          </span>
          <span className="px-2 py-0.5 rounded-full bg-sky-500/10 text-sky-600 dark:text-sky-400 border border-sky-500/20 font-bold">
            {foreignStateCounts.bottoming} Bottoming
          </span>
        </div>
      </div>

      {/* FILTER & TIMEFRAME BAR */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        {/* Quadrant Quick Filter Pills */}
        <div className="flex gap-1.5 overflow-x-auto pb-1 no-scrollbar text-xs font-medium">
          <button
            onClick={() => handleQuadrantChange("all")}
            className={`px-3 py-1.5 rounded-full shrink-0 transition-all cursor-pointer ${
              selectedQuadrant === "all"
                ? "bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] shadow-xs"
                : "bg-[var(--md-sys-color-surface-container)] text-[var(--md-sys-color-on-surface-variant)] hover:bg-[var(--md-sys-color-surface-container-high)]"
            }`}
          >
            Semua Sektor (11)
          </button>
          {["Leading", "Improving", "Weakening", "Lagging"].map((q) => (
            <button
              key={q}
              onClick={() => handleQuadrantChange(q.toLowerCase())}
              className={`px-3 py-1.5 rounded-full shrink-0 transition-all cursor-pointer ${
                selectedQuadrant === q.toLowerCase()
                  ? "bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] shadow-xs"
                  : "bg-[var(--md-sys-color-surface-container)] text-[var(--md-sys-color-on-surface-variant)] hover:bg-[var(--md-sys-color-surface-container-high)]"
              }`}
            >
              {q} ({quadrantCounts[q] || 0})
            </button>
          ))}
        </div>

        {/* Timeframe Selector */}
        <div className="flex items-center p-1 rounded-xl bg-[var(--md-sys-color-surface-container-high)] border border-[var(--md-sys-color-outline-variant)] self-start sm:self-auto text-xs font-semibold">
          <button
            onClick={() => handleTimeframeChange("1d")}
            className={`px-3 py-1 rounded-lg transition-all cursor-pointer ${
              timeframe === "1d"
                ? "bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] shadow-2xs"
                : "text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)]"
            }`}
          >
            1 Hari
          </button>
          <button
            onClick={() => handleTimeframeChange("5d")}
            className={`px-3 py-1 rounded-lg transition-all cursor-pointer ${
              timeframe === "5d"
                ? "bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] shadow-2xs"
                : "text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)]"
            }`}
          >
            5 Hari
          </button>
          <button
            onClick={() => handleTimeframeChange("20d")}
            className={`px-3 py-1 rounded-lg transition-all cursor-pointer ${
              timeframe === "20d"
                ? "bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] shadow-2xs"
                : "text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)]"
            }`}
          >
            20 Hari
          </button>
        </div>
      </div>

      {/* SECTOR CARDS GRID WITH INLINE DYNAMIC RADAR DRAWER */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
        {filteredSectors.map((sector) => {
          const isSelected = selectedSector === sector.code;
          const ret =
            timeframe === "5d" ? sector.ret_5d : timeframe === "20d" ? sector.ret_20d : sector.ret_1d;
          const foreignFlow =
            timeframe === "5d"
              ? sector.foreign_net_5d
              : timeframe === "20d"
              ? sector.foreign_net_20d
              : sector.foreign_net_1d;

          const isUp = ret > 0;
          const isDown = ret < 0;

          const quadrantBadgeColor =
            sector.quadrant === "Leading"
              ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border-emerald-500/30"
              : sector.quadrant === "Improving"
              ? "bg-sky-500/15 text-sky-600 dark:text-sky-400 border-sky-500/30"
              : sector.quadrant === "Weakening"
              ? "bg-amber-500/15 text-amber-600 dark:text-amber-400 border-amber-500/30"
              : "bg-rose-500/15 text-rose-600 dark:text-rose-400 border-rose-500/30";

          const fBadge = getForeignStateBadge(sector.foreign_state);

          return (
            <React.Fragment key={sector.code}>
              {/* CARD SEKTOR */}
              <div
                onClick={() => {
                  handleSelectSector(isSelected ? null : sector.code);
                }}
                className={`p-4 rounded-2xl border transition-all cursor-pointer flex flex-col justify-between ${
                  isSelected
                    ? "bg-[var(--md-sys-color-surface-container-high)] border-[var(--md-sys-color-primary)] shadow-sm ring-2 ring-[var(--md-sys-color-primary)]/50 scale-[1.01]"
                    : "bg-[var(--md-sys-color-surface-container)] border-[var(--md-sys-color-outline-variant)] hover:border-[var(--md-sys-color-primary)]/40 hover:bg-[var(--md-sys-color-surface-container-high)]"
                }`}
              >
                <div>
                  {/* Sector Header */}
                  <div className="flex items-start justify-between gap-2 mb-2">
                    <div className="flex items-center gap-2.5">
                      <div className="w-8 h-8 rounded-lg bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-primary)] flex items-center justify-center shrink-0 border border-[var(--md-sys-color-outline-variant)]">
                        <Icon icon={sector.icon} width="18" />
                      </div>
                      <div>
                        <h3
                          className="text-xs font-extrabold text-[var(--md-sys-color-on-surface)] truncate max-w-[160px]"
                          title={sector.name}
                        >
                          {sector.name}
                        </h3>
                        <span className="text-[10px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                          {sector.code}
                        </span>
                      </div>
                    </div>

                    <div className="flex flex-col items-end gap-1">
                      {/* Foreign State Badge */}
                      <span
                        className={`text-[9px] font-bold px-1.5 py-0.5 rounded-md border flex items-center gap-1 ${fBadge.className}`}
                        title={sector.foreign_state_label}
                      >
                        <Icon icon={fBadge.icon} width="11" />
                        <span>{fBadge.label}</span>
                      </span>

                      {/* RRG Quadrant Badge */}
                      <span className={`text-[9px] font-semibold px-1.5 py-0.2 rounded-md border ${quadrantBadgeColor}`}>
                        {sector.quadrant}
                      </span>
                    </div>
                  </div>

                  {/* Price & Foreign Flow Display */}
                  <div className="grid grid-cols-2 gap-2 mt-3 pt-2.5 border-t border-[var(--md-sys-color-outline-variant)]/50">
                    {/* Price & Return */}
                    <div className="flex flex-col">
                      <span className="text-[9px] text-[var(--md-sys-color-on-surface-variant)]">
                        Indeks ({timeframe.toUpperCase()})
                      </span>
                      <div className="flex items-baseline gap-1.5 mt-0.5">
                        <span className="text-xs font-bold text-[var(--md-sys-color-on-surface)] font-mono">
                          {sector.close.toLocaleString("id-ID", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}
                        </span>
                        <span
                          className={`text-[11px] font-extrabold ${
                            isUp
                              ? "text-emerald-500 dark:text-emerald-400"
                              : isDown
                              ? "text-rose-500 dark:text-rose-400"
                              : "text-[var(--md-sys-color-on-surface-variant)]"
                          }`}
                        >
                          {ret > 0 ? `+${ret}%` : `${ret}%`}
                        </span>
                      </div>
                    </div>

                    {/* Foreign Net Flow */}
                    <div className="flex flex-col items-end">
                      <span className="text-[9px] text-[var(--md-sys-color-on-surface-variant)]">
                        Net Foreign ({timeframe.toUpperCase()})
                      </span>
                      <span
                        className="text-xs font-extrabold font-mono mt-0.5"
                        style={{ color: signedColor(foreignFlow) }}
                      >
                        {foreignFlow > 0 ? `+${fmtRadarFlow(foreignFlow)}` : fmtRadarFlow(foreignFlow)}
                      </span>
                    </div>
                  </div>

                  {/* Turnover Share Progress Bar */}
                  <div className="mt-3 space-y-1">
                    <div className="flex items-center justify-between text-[10px] text-[var(--md-sys-color-on-surface-variant)]">
                      <span>Turnover: {fmtRp(sector.value)}</span>
                      <span className="font-semibold text-[var(--md-sys-color-on-surface)]">
                        {sector.value_share_pct}% pasar
                      </span>
                    </div>
                    <div className="h-1.5 w-full bg-[var(--md-sys-color-surface-container-highest)] rounded-full overflow-hidden">
                      <div
                        style={{ width: `${Math.min(sector.value_share_pct * 3.5, 100)}%` }}
                        className="h-full bg-[var(--md-sys-color-primary)] rounded-full transition-all"
                      />
                    </div>
                  </div>
                </div>

                {/* Top Constituent Stocks Chips & Accordion Indicator */}
                <div className="mt-3.5 pt-2.5 border-t border-[var(--md-sys-color-outline-variant)]/50 space-y-2">
                  <div className="flex items-center justify-between text-[10px] text-[var(--md-sys-color-on-surface-variant)]">
                    <span className="font-semibold">Top Penggerak Sektor:</span>
                    <span className="text-[9px]">Klik emiten</span>
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {sector.top_stocks.map((ticker) => (
                      <Link
                        key={ticker}
                        href={`/${ticker}`}
                        onClick={(e) => e.stopPropagation()}
                        className="text-[10px] font-mono font-bold px-2 py-0.5 rounded-md bg-[var(--md-sys-color-surface-container-low)] text-[var(--md-sys-color-primary)] hover:bg-[var(--md-sys-color-primary)] hover:text-[var(--md-sys-color-on-primary)] border border-[var(--md-sys-color-outline-variant)] transition-all"
                      >
                        {ticker}
                      </Link>
                    ))}
                  </div>

                  {/* Dynamic Action Trigger Bar */}
                  <div className="flex items-center justify-between pt-1 text-[11px] font-bold text-[var(--md-sys-color-primary)] border-t border-[var(--md-sys-color-outline-variant)]/30">
                    <span className="flex items-center gap-1">
                      <Icon icon={isSelected ? "ph:caret-up-bold" : "ph:caret-down-bold"} width="14" />
                      <span>{isSelected ? "Tutup Radar Sektor" : "Buka Radar & Dinamika Asing"}</span>
                    </span>
                    {isSelected && (
                      <span className="flex h-2 w-2 relative">
                        <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-[var(--md-sys-color-primary)] opacity-75"></span>
                        <span className="relative inline-flex rounded-full h-2 w-2 bg-[var(--md-sys-color-primary)]"></span>
                      </span>
                    )}
                  </div>
                </div>
              </div>

              {/* INLINE DYNAMIC RADAR DRAWER LANGSUNG MUNCUL DIBAWAH KARTU SEKTOR */}
              {isSelected && activeSectorDetail && (
                <div
                  ref={radarDetailRef}
                  className="col-span-1 md:col-span-2 lg:col-span-3 w-full rounded-[22px] bg-[var(--md-sys-color-surface-container)] border-2 border-[var(--md-sys-color-primary)]/60 p-4 sm:p-6 shadow-lg space-y-5 transition-all duration-300 ease-out animate-in fade-in-50 slide-in-from-top-3"
                >
                  {/* Header Drawer */}
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-3.5 border-b border-[var(--md-sys-color-outline-variant)]/60 gap-3">
                    <div className="flex items-center gap-3">
                      <div className="w-10 h-10 rounded-xl bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-primary)] flex items-center justify-center shrink-0 border border-[var(--md-sys-color-outline-variant)]">
                        <Icon icon={activeSectorDetail.icon} width="22" />
                      </div>
                      <div>
                        <h3 className="text-sm sm:text-base font-bold text-[var(--md-sys-color-on-surface)] flex items-center gap-2">
                          <span>{activeSectorDetail.name}</span>
                          <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)]">
                            {activeSectorDetail.code}
                          </span>
                        </h3>
                        <p className="text-[11px] text-[var(--md-sys-color-on-surface-variant)]">
                          {activeSectorDetail.foreign_state_label} • Relative Strength RRG: {activeSectorDetail.quadrant}
                        </p>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <span
                        className={`text-xs font-bold px-2.5 py-1 rounded-lg border flex items-center gap-1.5 ${
                          getForeignStateBadge(activeSectorDetail.foreign_state).className
                        }`}
                      >
                        <Icon icon={getForeignStateBadge(activeSectorDetail.foreign_state).icon} width="13" />
                        <span>Radar: {activeSectorDetail.foreign_state}</span>
                      </span>
                      <button
                        onClick={() => handleSelectSector(null)}
                        className="text-xs text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)] p-1 rounded-lg hover:bg-[var(--md-sys-color-surface-container-high)] transition-colors cursor-pointer"
                        title="Tutup Detail"
                      >
                        <Icon icon="ph:x-bold" width="14" />
                      </button>
                    </div>
                  </div>

                  {/* Quick Metrics of Active Sector */}
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                    <div className="p-3 rounded-xl bg-[var(--md-sys-color-surface-container-low)] border border-[var(--md-sys-color-outline-variant)]">
                      <span className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] block">RS Ratio vs IHSG</span>
                      <span className="text-sm sm:text-base font-bold text-[var(--md-sys-color-on-surface)] font-mono">
                        {activeSectorDetail.rs_ratio}
                      </span>
                      <span className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] block mt-0.5">
                        {activeSectorDetail.rs_ratio >= 100 ? "Outperforming (>100)" : "Underperforming (<100)"}
                      </span>
                    </div>

                    <div className="p-3 rounded-xl bg-[var(--md-sys-color-surface-container-low)] border border-[var(--md-sys-color-outline-variant)]">
                      <span className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] block">RS Momentum (Smooth)</span>
                      <span className="text-sm sm:text-base font-bold text-[var(--md-sys-color-on-surface)] font-mono">
                        {activeSectorDetail.rs_momentum}
                      </span>
                      <span className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] block mt-0.5">
                        {activeSectorDetail.rs_momentum >= 100 ? "Akselerasi Positif" : "Perlambatan Momentum"}
                      </span>
                    </div>

                    <div className="p-3 rounded-xl bg-[var(--md-sys-color-surface-container-low)] border border-[var(--md-sys-color-outline-variant)]">
                      <span className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] block">Net Foreign (1D / 5D)</span>
                      <div className="flex flex-col">
                        <span
                          className="text-xs sm:text-sm font-bold font-mono"
                          style={{ color: signedColor(fn1d) }}
                        >
                          1D: {fn1d != null ? (fn1d > 0 ? `+${fmtRadarFlow(fn1d)}` : fmtRadarFlow(fn1d)) : "-"}
                        </span>
                        <span
                          className="text-[10px] font-mono"
                          style={{ color: signedColor(fn5d) }}
                        >
                          5D: {fn5d != null ? (fn5d > 0 ? `+${fmtRadarFlow(fn5d)}` : fmtRadarFlow(fn5d)) : "-"}
                        </span>
                      </div>
                    </div>

                    <div className="p-3 rounded-xl bg-[var(--md-sys-color-surface-container-low)] border border-[var(--md-sys-color-outline-variant)]">
                      <span className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] block">Turnover Harian</span>
                      <span className="text-sm sm:text-base font-bold text-[var(--md-sys-color-primary)] font-mono">
                        {fmtRp(activeSectorDetail.value)}
                      </span>
                      <span className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] block mt-0.5">
                        Porsi {activeSectorDetail.value_share_pct}% total bursa
                      </span>
                    </div>
                  </div>

                  {/* DUAL-AXIS RECHARTS TIMELINE: INDEKS SEKTOR vs CUMULATIVE FOREIGN FLOW */}
                  <div className="space-y-2">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between text-xs gap-2">
                      <span className="font-semibold text-[var(--md-sys-color-on-surface)] flex items-center gap-1.5">
                        <Icon icon="ph:chart-line-up-bold" width="16" className="text-[var(--md-sys-color-primary)]" />
                        Dinamika Indeks Sektor vs Aliran Modal Asing Kumulatif (30 Hari)
                      </span>
                      <div className="flex items-center gap-3 text-[11px] font-mono">
                        <span className="inline-flex items-center gap-1.5">
                          <span className="w-2.5 h-2.5 rounded-full bg-[#38bdf8]"></span>
                          <span>Close Indeks (Kiri)</span>
                        </span>
                        <span className="inline-flex items-center gap-1.5">
                          <span
                            className={`w-2.5 h-2.5 rounded-full ${isNetOutflow ? "bg-rose-500" : "bg-emerald-500"}`}
                          ></span>
                          <span>Kumulatif Net Foreign (Kanan)</span>
                        </span>
                      </div>
                    </div>

                    <div className="h-[260px] sm:h-[300px] w-full bg-[var(--md-sys-color-surface-container-low)] rounded-2xl p-3 border border-[var(--md-sys-color-outline-variant)]/60">
                      {isHistoryLoading ? (
                        <div className="h-full flex items-center justify-center text-xs font-mono text-[var(--md-sys-color-on-surface-variant)] animate-pulse gap-2">
                          <Icon icon="ph:spinner-gap-bold" className="animate-spin text-[var(--md-sys-color-primary)]" width="16" />
                          <span>Memuat dinamika arus asing sektor...</span>
                        </div>
                      ) : historyTimeline.length === 0 ? (
                        <div className="h-full flex items-center justify-center text-xs font-mono text-[var(--md-sys-color-on-surface-variant)]">
                          Data historis sektor tidak tersedia.
                        </div>
                      ) : (
                        <ResponsiveContainer width="100%" height="100%">
                          <ComposedChart data={historyTimeline} margin={{ top: 10, right: 10, left: -10, bottom: 0 }}>
                            <defs>
                              <linearGradient id={`flowGrad-${activeSectorDetail.code}`} x1="0" y1="0" x2="0" y2="1">
                                <stop offset={gradientOffset} stopColor="#10b981" stopOpacity={0.35} />
                                <stop offset={gradientOffset} stopColor="#f43f5e" stopOpacity={0.35} />
                                <stop offset="100%" stopColor={isNetOutflow ? "#f43f5e" : "#10b981"} stopOpacity={0.05} />
                              </linearGradient>
                            </defs>

                            <CartesianGrid strokeDasharray="3 3" stroke="var(--md-sys-color-outline-variant)" opacity={0.3} />

                            <XAxis
                              dataKey="date"
                              tickFormatter={formatShortDate}
                              stroke="var(--md-sys-color-on-surface-variant)"
                              fontSize={10}
                              tickLine={false}
                              axisLine={{ stroke: "var(--md-sys-color-outline-variant)", opacity: 0.5 }}
                            />

                            {/* Left Y-Axis: Sector Close Price */}
                            <YAxis
                              yAxisId="left"
                              domain={["auto", "auto"]}
                              stroke="var(--md-sys-color-on-surface-variant)"
                              fontSize={10}
                              tickFormatter={(v) => Math.round(v).toLocaleString("id-ID")}
                              tickLine={false}
                              axisLine={{ stroke: "var(--md-sys-color-outline-variant)", opacity: 0.5 }}
                            />

                            {/* Right Y-Axis: Cumulative Sector Foreign Net Flow */}
                            <YAxis
                              yAxisId="right"
                              orientation="right"
                              domain={["auto", "auto"]}
                              stroke="var(--md-sys-color-on-surface-variant)"
                              fontSize={10}
                              tickFormatter={(v) => fmtRadarFlow(v)}
                              tickLine={false}
                              axisLine={{ stroke: "var(--md-sys-color-outline-variant)", opacity: 0.5 }}
                            />

                            <Tooltip
                              content={({ active, payload }) => {
                                if (active && payload && payload.length) {
                                  const p = payload[0].payload as SectorHistoryPoint;
                                  return (
                                    <div className="bg-[var(--md-sys-color-surface-container-highest)] border border-[var(--md-sys-color-outline-variant)] rounded-xl p-3 shadow-lg text-xs font-mono space-y-1.5 z-50">
                                      <div className="text-[var(--md-sys-color-on-surface-variant)] font-bold border-b border-[var(--md-sys-color-outline-variant)] pb-1">
                                        Tanggal: <span className="text-[var(--md-sys-color-on-surface)]">{p.date}</span>
                                      </div>
                                      <div className="flex justify-between gap-4">
                                        <span className="text-[#38bdf8]">Close Indeks:</span>
                                        <strong className="text-[var(--md-sys-color-on-surface)]">
                                          {p.close.toLocaleString("id-ID")}
                                        </strong>
                                      </div>
                                      <div className="flex justify-between gap-4">
                                        <span>Foreign Net (Hari Ini):</span>
                                        <strong style={{ color: signedColor(p.foreign_net) }}>
                                          {p.foreign_net > 0 ? "+" : ""}{fmtRadarFlow(p.foreign_net)}
                                        </strong>
                                      </div>
                                      <div className="flex justify-between gap-4">
                                        <span>Kumulatif Flow:</span>
                                        <strong style={{ color: signedColor(p.cumulative_foreign_flow) }}>
                                          {p.cumulative_foreign_flow > 0 ? "+" : ""}{fmtRadarFlow(p.cumulative_foreign_flow)}
                                        </strong>
                                      </div>
                                    </div>
                                  );
                                }
                                return null;
                              }}
                            />

                            <ReferenceLine yAxisId="right" y={0} stroke="var(--md-sys-color-outline)" strokeDasharray="3 3" opacity={0.5} />

                            {/* Cumulative Area */}
                            <Area
                              yAxisId="right"
                              type="monotone"
                              dataKey="cumulative_foreign_flow"
                              baseValue={0}
                              fill={`url(#flowGrad-${activeSectorDetail.code})`}
                              stroke={isNetOutflow ? "#f43f5e" : "#10b981"}
                              strokeWidth={2}
                              isAnimationActive={false}
                            />

                            {/* Sector Index Close Line */}
                            <Line
                              yAxisId="left"
                              type="monotone"
                              dataKey="close"
                              stroke="#38bdf8"
                              strokeWidth={2.5}
                              dot={false}
                              activeDot={{ r: 5, fill: "#38bdf8" }}
                              isAnimationActive={false}
                            />
                          </ComposedChart>
                        </ResponsiveContainer>
                      )}
                    </div>
                  </div>

                  {/* TOP INSTITUTIONAL MOVERS (SAVIOR vs CULPRIT BROKERS) */}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                    {/* Savior Brokers (Top Net Buy Asing) */}
                    <div className="p-4 rounded-xl bg-[var(--md-sys-color-surface-container-low)] border border-emerald-500/30 space-y-2.5">
                      <div className="flex items-center justify-between text-xs font-bold text-emerald-600 dark:text-emerald-400">
                        <span className="flex items-center gap-1.5">
                          <Icon icon="ph:arrow-fat-line-up-fill" width="16" />
                          Top Pembeli Asing (Savior Brokers - 14 Hari)
                        </span>
                        <span className="text-[10px] font-normal text-[var(--md-sys-color-on-surface-variant)]">
                          Akumulasi Terbanyak
                        </span>
                      </div>
                      <div className="space-y-1.5">
                        {historyData?.savior_brokers && historyData.savior_brokers.length > 0 ? (
                          historyData.savior_brokers.map((b) => (
                            <div
                              key={b.broker_code}
                              className="flex items-center justify-between p-2 rounded-lg bg-[var(--md-sys-color-surface-container)] border border-[var(--md-sys-color-outline-variant)]/50 text-xs font-mono"
                            >
                              <div className="flex items-center gap-2">
                                <span className="font-extrabold text-emerald-500 bg-emerald-500/10 px-2 py-0.5 rounded-md">
                                  {b.broker_code}
                                </span>
                                <span className="text-[var(--md-sys-color-on-surface)] font-sans truncate max-w-[140px]">
                                  {b.broker_name}
                                </span>
                              </div>
                              <span className="font-bold text-emerald-500">
                                +{fmtRadarFlow(b.net_value)}
                              </span>
                            </div>
                          ))
                        ) : (
                          <span className="text-[11px] text-[var(--md-sys-color-on-surface-variant)] block text-center py-2">
                            Belum ada akumulasi asing dominan.
                          </span>
                        )}
                      </div>
                    </div>

                    {/* Culprit Brokers (Top Net Sell Asing) */}
                    <div className="p-4 rounded-xl bg-[var(--md-sys-color-surface-container-low)] border border-rose-500/30 space-y-2.5">
                      <div className="flex items-center justify-between text-xs font-bold text-rose-600 dark:text-rose-400">
                        <span className="flex items-center gap-1.5">
                          <Icon icon="ph:arrow-fat-line-down-fill" width="16" />
                          Top Penjual Asing (Culprit Brokers - 14 Hari)
                        </span>
                        <span className="text-[10px] font-normal text-[var(--md-sys-color-on-surface-variant)]">
                          Distribusi Terbanyak
                        </span>
                      </div>
                      <div className="space-y-1.5">
                        {historyData?.culprit_brokers && historyData.culprit_brokers.length > 0 ? (
                          historyData.culprit_brokers.map((b) => (
                            <div
                              key={b.broker_code}
                              className="flex items-center justify-between p-2 rounded-lg bg-[var(--md-sys-color-surface-container)] border border-[var(--md-sys-color-outline-variant)]/50 text-xs font-mono"
                            >
                              <div className="flex items-center gap-2">
                                <span className="font-extrabold text-rose-500 bg-rose-500/10 px-2 py-0.5 rounded-md">
                                  {b.broker_code}
                                </span>
                                <span className="text-[var(--md-sys-color-on-surface)] font-sans truncate max-w-[140px]">
                                  {b.broker_name}
                                </span>
                              </div>
                              <span className="font-bold text-rose-500">
                                {fmtRadarFlow(b.net_value)}
                              </span>
                            </div>
                          ))
                        ) : (
                          <span className="text-[11px] text-[var(--md-sys-color-on-surface-variant)] block text-center py-2">
                            Belum ada distribusi asing dominan.
                          </span>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Historical Table / Points */}
                  <div className="space-y-2">
                    <span className="text-xs font-semibold text-[var(--md-sys-color-on-surface)] flex items-center gap-1.5">
                      <Icon icon="ph:clock-counter-clockwise-duotone" width="14" className="text-[var(--md-sys-color-primary)]" />
                      Histori Harian Indeks, Transaksi &amp; Arus Asing ({activeSectorDetail.code} vs COMPOSITE)
                    </span>

                    {isHistoryLoading ? (
                      <div className="py-6 text-center text-xs text-[var(--md-sys-color-on-surface-variant)] flex items-center justify-center gap-2">
                        <Icon icon="ph:spinner-gap-bold" className="animate-spin text-[var(--md-sys-color-primary)]" width="16" />
                        <span>Memuat deret waktu sektor...</span>
                      </div>
                    ) : historyTimeline.length > 0 ? (
                      <div className="overflow-x-auto rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-low)]">
                        <table className="w-full text-left text-xs">
                          <thead>
                            <tr className="border-b border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-on-surface-variant)] font-semibold text-[11px]">
                              <th className="py-2 px-3">Tanggal</th>
                              <th className="py-2 px-3 text-right">Close Indeks</th>
                              <th className="py-2 px-3 text-right">Turnover</th>
                              <th className="py-2 px-3 text-right">Foreign Net</th>
                              <th className="py-2 px-3 text-right">RS Ratio</th>
                              <th className="py-2 px-3 text-center">RRG Status</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/50">
                            {[...historyTimeline].reverse().slice(0, 10).map((pt) => {
                              const isStrong = pt.rs_ratio >= 100;
                              return (
                                <tr key={pt.date} className="hover:bg-[var(--md-sys-color-surface-container)] transition-colors">
                                  <td className="py-2 px-3 font-medium text-[var(--md-sys-color-on-surface)] font-mono text-[11px]">
                                    {pt.date}
                                  </td>
                                  <td className="py-2 px-3 text-right font-mono font-semibold text-[var(--md-sys-color-on-surface)]">
                                    {pt.close.toLocaleString("id-ID", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}
                                  </td>
                                  <td className="py-2 px-3 text-right font-mono text-[var(--md-sys-color-on-surface-variant)]">
                                    {fmtRp(pt.value)}
                                  </td>
                                  <td
                                    className="py-2 px-3 text-right font-mono font-bold"
                                    style={{ color: signedColor(pt.foreign_net) }}
                                  >
                                    {pt.foreign_net > 0 ? `+${fmtRadarFlow(pt.foreign_net)}` : fmtRadarFlow(pt.foreign_net)}
                                  </td>
                                  <td className="py-2 px-3 text-right font-mono font-bold text-[var(--md-sys-color-on-surface)]">
                                    {pt.rs_ratio}
                                  </td>
                                  <td className="py-2 px-3 text-center">
                                    <span
                                      className={`text-[9px] font-bold px-2 py-0.5 rounded-full ${
                                        isStrong
                                          ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
                                          : "bg-rose-500/15 text-rose-600 dark:text-rose-400"
                                      }`}
                                    >
                                      {isStrong ? "OUTPERFORM" : "UNDERPERFORM"}
                                    </span>
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    ) : null}
                  </div>
                </div>
              )}
            </React.Fragment>
          );
        })}
      </div>
    </div>
  );
}

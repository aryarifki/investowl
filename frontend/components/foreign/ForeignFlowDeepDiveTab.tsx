"use client";

import React, { useState, useMemo, useRef, useEffect } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import useSWR from "swr";
import { useAppStore } from "@/store/useAppStore";
import { useForeignFlowAnalytics } from "@/hooks/useForeignFlow";
import { Icon } from "@iconify/react";

const fetcher = (url: string) => fetch(url).then((r) => r.json());

const ForeignCostBasisChart = dynamic(() => import("./ForeignCostBasisChart"), { ssr: false });
const CounterpartyFlowChart = dynamic(() => import("./CounterpartyFlowChart"), { ssr: false });
const KseiRealityChart = dynamic(() => import("./KseiRealityChart"), { ssr: false });
const BrokerHeatmap = dynamic(() => import("./BrokerHeatmap"), { ssr: false });

const POPULAR_TICKERS = ["BBCA", "BBRI", "BMRI", "BBNI", "TLKM", "ASII", "ADRO", "BREN", "AMMN", "BRPT"];
const WINDOW_OPTIONS = [
  { value: 20, label: "20 Hari" },
  { value: 30, label: "30 Hari" },
  { value: 60, label: "60 Hari" },
  { value: 90, label: "90 Hari" },
  { value: 180, label: "180 Hari" },
];

interface BrokerEntry {
  broker_code: string;
  broker_name: string;
  net_value: number;
  net_lot: number;
  buy_value: number;
  sell_value: number;
  avg_buy_price: number;
  avg_sell_price: number;
  floating_pnl_pct: number;
  active_days: number;
}

interface T5Entry {
  date: string;
  investor_name: string;
  broker: string;
  action: string;
  change_lot: number;
  value_m: number;
  price: number;
}

function formatIdrCompact(val: number): string {
  const abs = Math.abs(val);
  const sign = val < 0 ? "-" : val > 0 ? "+" : "";
  if (abs >= 1e12) return `${sign}Rp ${(abs / 1e12).toFixed(2)} T`;
  if (abs >= 1e9) return `${sign}Rp ${(abs / 1e9).toFixed(1)} M`;
  if (abs >= 1e6) return `${sign}Rp ${(abs / 1e6).toFixed(0)} Jt`;
  return `${sign}Rp ${abs.toLocaleString("id-ID")}`;
}

function getToneColor(tone?: string): string {
  if (tone === "positive") return "var(--color-positive)";
  if (tone === "negative") return "var(--color-negative)";
  if (tone === "warning") return "#f59e0b";
  return "var(--md-sys-color-outline)";
}

export default function ForeignFlowDeepDiveTab() {
  const { activeTicker, setActiveTicker, windowDays, setWindowDays } = useAppStore();
  const { data, isLoading, isFetching, isError } = useForeignFlowAnalytics(activeTicker, windowDays);
  const [searchTerm, setSearchTerm] = useState("");
  const [isOpen, setIsOpen] = useState(false);
  const [brokerTab, setBrokerTab] = useState<"holders" | "sellers">("holders");
  const inputRef = useRef<HTMLInputElement>(null);

  const { data: allUniverseData, isLoading: isLoadingUniverse } = useSWR("/api/bandar/universe/all", fetcher);
  const allTickers = useMemo(() => allUniverseData?.tickers || [], [allUniverseData?.tickers]);

  const filteredTickers = useMemo(() => {
    const term = searchTerm.trim().toUpperCase().replace(".JK", "");
    if (!term) return [];
    return allTickers.filter((t: string) => t.includes(term)).slice(0, 10);
  }, [allTickers, searchTerm]);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "/" && document.activeElement !== inputRef.current) {
        e.preventDefault();
        inputRef.current?.focus();
      } else if (e.key === "Escape") {
        setIsOpen(false);
        inputRef.current?.blur();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  const handleSelectTicker = (t: string) => {
    const clean = t.trim().toUpperCase().replace(".JK", "");
    if (!clean) return;
    setActiveTicker(clean);
    setSearchTerm("");
    setIsOpen(false);
    inputRef.current?.blur();
  };

  const handleEnterSubmit = () => {
    const term = searchTerm.trim().toUpperCase().replace(".JK", "");
    if (!term) return;

    const exact = allTickers.find((t: string) => t === term);
    if (exact) {
      handleSelectTicker(exact);
      return;
    }
    if (filteredTickers.length > 0) {
      handleSelectTicker(filteredTickers[0]);
      return;
    }
    handleSelectTicker(term);
  };

  const companyName = data?.company?.name || "Perusahaan Terdaftar IDX";
  const groupName = data?.company?.group || "Independen / Non-Afiliasi";

  const cb = data?.cost_basis;
  const imp = data?.impact_divergence;
  const cp = data?.counterparty;
  const ksei = data?.ksei_reality;

  const hhiValue = data?.features?.foreign_hhi || 0;
  const zScoreValue = data?.features?.foreign_zscore || 0;
  const pnlPct = Number(cb?.floating_pnl_pct || 0);
  const pnlTone = (cb?.total_net_value || 0) < 0 ? "negative" : pnlPct >= 0 ? "positive" : "warning";
  const streakDays = Number(imp?.streak_days || 0);
  const brokersList: BrokerEntry[] =
    brokerTab === "holders" ? cb?.top_holders || [] : cb?.top_sellers || [];

  return (
    <div className="flex flex-col gap-5 sm:gap-6 pb-20 transition-colors duration-300">
      {/* KONTROL EMITEN & INTELLIGENCE BAR */}
      <div className="bg-[var(--md-sys-color-surface-container)] border border-[var(--md-sys-color-outline-variant)] rounded-2xl p-4 sm:p-5 shadow-xs space-y-4">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3.5 pb-3.5 border-b border-[var(--md-sys-color-outline-variant)]/60">
          <div className="flex items-center gap-3">
            <div className="w-11 h-11 sm:w-12 sm:h-12 rounded-xl bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-primary)] flex items-center justify-center shrink-0 border border-[var(--md-sys-color-outline-variant)] shadow-2xs font-extrabold text-base sm:text-lg">
              {activeTicker}
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-lg sm:text-xl font-extrabold text-[var(--md-sys-color-on-surface)] tracking-tight">
                  {activeTicker}
                </h2>
                <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)]">
                  {groupName}
                </span>
                {data?.latest_date && (
                  <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-on-surface-variant)] border border-[var(--md-sys-color-outline-variant)]/60">
                    Data s/d {data.latest_date}
                  </span>
                )}
                <Link
                  href={`/${activeTicker}`}
                  className="text-xs text-[var(--md-sys-color-primary)] hover:underline flex items-center gap-0.5 font-medium ml-1"
                  title="Lihat halaman analisis lengkap emiten ini"
                >
                  <span>Detail Saham</span>
                  <Icon icon="ph:arrow-square-out-duotone" width="13" />
                </Link>
              </div>
              <p className="text-xs text-[var(--md-sys-color-on-surface-variant)] mt-0.5 font-medium">
                {companyName}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 self-start md:self-auto">
            {isFetching && !isLoading && (
              <span className="text-[10px] font-bold uppercase text-blue-500 bg-blue-500/10 px-2.5 py-1 rounded-lg border border-blue-500/20 shadow-2xs flex items-center gap-1.5">
                <Icon icon="ph:spinner-gap-bold" className="animate-spin" width="12" />
                <span>Update...</span>
              </span>
            )}

            <div className="flex items-center p-1 rounded-xl bg-[var(--md-sys-color-surface-container-high)] border border-[var(--md-sys-color-outline-variant)] text-xs font-semibold">
              {WINDOW_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  onClick={() => setWindowDays(opt.value)}
                  className={`px-2.5 sm:px-3 py-1 rounded-lg transition-all text-[11px] ${
                    windowDays === opt.value
                      ? "bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] shadow-2xs"
                      : "text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)]"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Baris 2: Search Input & Quick Emiten Chips */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="relative sm:w-80 z-30">
            <div className="flex items-center bg-[var(--md-sys-color-surface)] border border-[var(--md-sys-color-outline-variant)] hover:border-[var(--md-sys-color-primary)] focus-within:border-[var(--md-sys-color-primary)] rounded-xl px-3 py-1.5 shadow-2xs transition-all duration-200">
              <Icon
                icon="ph:magnifying-glass-duotone"
                className="text-[var(--md-sys-color-primary)] mr-2 flex-shrink-0"
                width="16"
                height="16"
              />
              <input
                ref={inputRef}
                type="text"
                placeholder="Cari kode saham (misal: BBCA, ASII)..."
                value={searchTerm}
                onChange={(e) => {
                  setSearchTerm(e.target.value);
                  setIsOpen(true);
                }}
                onFocus={() => setIsOpen(true)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    handleEnterSubmit();
                  } else if (e.key === "Escape") {
                    setIsOpen(false);
                    inputRef.current?.blur();
                  }
                }}
                className="w-full bg-transparent border-none outline-none text-xs text-[var(--md-sys-color-on-surface)] placeholder-[var(--md-sys-color-on-surface-variant)] font-mono uppercase tracking-wider"
              />
              {searchTerm ? (
                <button
                  type="button"
                  onClick={() => {
                    setSearchTerm("");
                    setIsOpen(false);
                  }}
                  className="text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)] p-0.5 cursor-pointer"
                >
                  <Icon icon="ph:x-circle-fill" width="14" />
                </button>
              ) : (
                <div className="hidden sm:flex items-center gap-1 text-[9px] font-mono font-bold text-[var(--md-sys-color-on-surface-variant)] bg-[var(--md-sys-color-surface-container-high)] border border-[var(--md-sys-color-outline-variant)] px-1.5 py-0.5 rounded shrink-0">
                  <kbd className="text-[var(--md-sys-color-primary)]">/</kbd>
                </div>
              )}
            </div>

            {isOpen && searchTerm.trim() && (
              <>
                <div className="fixed inset-0 z-40" onClick={() => setIsOpen(false)} />
                <div className="absolute top-full left-0 right-0 mt-1.5 bg-[var(--md-sys-color-surface-container-highest)] border border-[var(--md-sys-color-outline-variant)] rounded-xl overflow-hidden shadow-xl z-50 max-h-72 overflow-y-auto">
                  {isLoadingUniverse && allTickers.length === 0 ? (
                    <div className="px-4 py-3 text-xs text-[var(--md-sys-color-on-surface-variant)] font-mono flex items-center gap-2">
                      <Icon icon="ph:spinner-gap-bold" className="animate-spin text-[var(--md-sys-color-primary)]" width="14" />
                      <span>Memuat daftar saham bursa...</span>
                    </div>
                  ) : filteredTickers.length > 0 ? (
                    filteredTickers.map((t: string) => (
                      <button
                        key={t}
                        type="button"
                        className="w-full flex items-center justify-between px-3.5 py-2.5 text-xs font-mono font-bold text-[var(--md-sys-color-on-surface)] hover:bg-[var(--md-sys-color-surface-container-low)] hover:text-[var(--md-sys-color-primary)] transition-colors border-b border-[var(--md-sys-color-outline-variant)] last:border-0 cursor-pointer text-left"
                        onClick={() => handleSelectTicker(t)}
                      >
                        <div className="flex items-center gap-2.5">
                          <span className="w-2 h-2 rounded-full bg-emerald-500"></span>
                          <span className="text-[var(--md-sys-color-primary)] font-extrabold">{t}</span>
                          <span className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] font-normal">Saham IDX</span>
                        </div>
                        <Icon icon="ph:arrow-up-right-bold" className="text-[var(--md-sys-color-on-surface-variant)]" width="12" />
                      </button>
                    ))
                  ) : (
                    <div
                      className="px-4 py-3 text-xs text-[var(--md-sys-color-on-surface-variant)] font-mono flex items-center justify-between hover:bg-[var(--md-sys-color-surface-container-low)] cursor-pointer"
                      onClick={handleEnterSubmit}
                    >
                      <span>Cari langsung saham &quot;{searchTerm.toUpperCase().trim()}&quot;</span>
                      <kbd className="text-[var(--md-sys-color-primary)] font-bold text-[10px] bg-[var(--md-sys-color-surface-container-high)] px-2 py-0.5 rounded border border-[var(--md-sys-color-outline-variant)]">
                        ↵ Enter
                      </kbd>
                    </div>
                  )}
                </div>
              </>
            )}
          </div>

          <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5 no-scrollbar text-xs font-medium">
            <span className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] uppercase mr-0.5 shrink-0 font-semibold">
              Populer:
            </span>
            {POPULAR_TICKERS.map((t) => (
              <button
                key={t}
                onClick={() => setActiveTicker(t)}
                className={`px-2 py-0.5 rounded-md font-mono text-[11px] shrink-0 transition-all ${
                  activeTicker === t
                    ? "bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] font-bold shadow-2xs"
                    : "bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-on-surface)] hover:bg-[var(--md-sys-color-surface-container-highest)] border border-[var(--md-sys-color-outline-variant)]"
                }`}
              >
                {t}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* LOADING STATE */}
      {isLoading && (
        <div className="flex flex-col items-center justify-center py-20 text-[var(--md-sys-color-on-surface-variant)] bg-[var(--md-sys-color-surface-container)] rounded-2xl border border-[var(--md-sys-color-outline-variant)] shadow-xs gap-3">
          <Icon icon="ph:spinner-gap-bold" className="animate-spin text-[var(--md-sys-color-primary)]" width="28" />
          <span className="font-bold tracking-wider uppercase text-xs">
            Memuat Foreign Smart Money Forensic ({activeTicker})...
          </span>
        </div>
      )}

      {/* ERROR STATE */}
      {isError && !isLoading && (
        <div className="p-6 text-center bg-[var(--md-sys-color-surface-container-low)] rounded-2xl border border-[var(--md-sys-color-outline-variant)] space-y-3">
          <Icon icon="ph:warning-circle-duotone" width="36" className="mx-auto text-amber-500" />
          <h3 className="text-sm font-bold text-[var(--md-sys-color-on-surface)]">
            Data Forensik {activeTicker} Belum Mencukupi
          </h3>
          <p className="text-xs text-[var(--md-sys-color-on-surface-variant)] max-w-md mx-auto">
            Histori transaksi asing untuk {activeTicker} pada window {windowDays} hari belum mencukupi untuk analisis forensik.
          </p>
          <div className="pt-2 flex justify-center gap-2">
            {["BBCA", "BBRI", "BMRI"].map((fallback) => (
              <button
                key={fallback}
                onClick={() => setActiveTicker(fallback)}
                className="px-3 py-1 rounded-lg bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] text-xs font-bold shadow-xs hover:opacity-90"
              >
                Coba {fallback}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* DASHBOARD KONTEN: 4 MODUL FOREIGN SMART MONEY FORENSIC */}
      {!isLoading && !isError && data && (
        <>
          {/* ROW 1: 4 KPI CARDS */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5 sm:gap-4">
            {/* Card 1: Divergence & Streak */}
            <div className="bg-[var(--md-sys-color-surface-container)] border border-[var(--md-sys-color-outline-variant)] rounded-2xl p-4 shadow-xs relative overflow-hidden flex flex-col justify-between">
              <div className="absolute top-0 left-0 w-1.5 h-full" style={{ backgroundColor: getToneColor(imp?.divergence_tone) }} />
              <div className="pl-2">
                <div className="flex items-center justify-between gap-1 text-[10px] font-semibold text-[var(--md-sys-color-on-surface-variant)] mb-1.5">
                  <span className="uppercase tracking-wider">Radar Divergensi</span>
                  <span
                    className="px-2 py-0.5 rounded-full font-bold font-mono"
                    style={{ backgroundColor: `${getToneColor(imp?.divergence_tone)}20`, color: getToneColor(imp?.divergence_tone) }}
                  >
                    {streakDays > 0 ? `+${streakDays}d Beli` : streakDays < 0 ? `${streakDays}d Jual` : "0d"}
                  </span>
                </div>
                <div className="text-sm sm:text-base font-extrabold tracking-tight leading-snug" style={{ color: getToneColor(imp?.divergence_tone) }}>
                  {imp?.divergence_label || "Netral"}
                </div>
                <p className="text-[11px] text-[var(--md-sys-color-on-surface-variant)] mt-1.5 leading-relaxed">
                  {imp?.summary_text}
                </p>
                {imp?.crossing_warning && (
                  <span className="inline-flex items-center gap-1 mt-2 text-[10px] font-bold px-2 py-0.5 rounded-md bg-amber-500/15 text-amber-500 border border-amber-500/30">
                    <Icon icon="ph:warning-bold" width="11" />
                    Dominasi 1 Hari ({imp.max_single_day_share_pct}% — indikasi crossing)
                  </span>
                )}
              </div>
            </div>

            {/* Card 2: Foreign Avg Cost & Floating PnL */}
            <div className="bg-[var(--md-sys-color-surface-container)] border border-[var(--md-sys-color-outline-variant)] rounded-2xl p-4 shadow-xs relative overflow-hidden flex flex-col justify-between">
              <div className="absolute top-0 left-0 w-1.5 h-full" style={{ backgroundColor: getToneColor(pnlTone) }} />
              <div className="pl-2">
                <div className="flex items-center justify-between gap-1 text-[10px] font-semibold text-[var(--md-sys-color-on-surface-variant)] mb-1.5">
                  <span className="uppercase tracking-wider">Modal Asing (VWAP)</span>
                  <span
                    className="px-2 py-0.5 rounded-full font-bold font-mono"
                    style={{ backgroundColor: `${getToneColor(pnlTone)}20`, color: getToneColor(pnlTone) }}
                  >
                    {pnlPct >= 0 ? `+${pnlPct.toFixed(2)}%` : `${pnlPct.toFixed(2)}%`}
                  </span>
                </div>
                <div className="text-lg font-extrabold font-mono text-[var(--md-sys-color-on-surface)]">
                  Rp {Number(cb?.avg_buy_price || 0).toLocaleString("id-ID", { maximumFractionDigits: 0 })}
                </div>
                <div className="text-[11px] text-[var(--md-sys-color-on-surface-variant)] mt-1.5 flex items-center justify-between">
                  <span>{cb?.position_status}</span>
                  <span className="font-mono font-bold text-[var(--md-sys-color-on-surface)]">
                    Retensi {cb?.inventory_retention_pct ?? 0}%
                  </span>
                </div>
                <div className="w-full h-1.5 rounded-full bg-[var(--md-sys-color-surface-container-high)] mt-2 overflow-hidden">
                  <div
                    className="h-full rounded-full bg-emerald-500 transition-all"
                    style={{ width: `${Math.min(100, Math.max(0, cb?.inventory_retention_pct || 0))}%` }}
                  />
                </div>
              </div>
            </div>

            {/* Card 3: Foreign Power & Impact */}
            <div className="bg-[var(--md-sys-color-surface-container)] border border-[var(--md-sys-color-outline-variant)] rounded-2xl p-4 shadow-xs relative overflow-hidden flex flex-col justify-between">
              <div
                className="absolute top-0 left-0 w-1.5 h-full"
                style={{
                  backgroundColor:
                    imp?.foreign_power_badge === "HFP"
                      ? "var(--color-positive)"
                      : imp?.foreign_power_badge === "MFP"
                      ? "#06b6d4"
                      : "var(--md-sys-color-outline)",
                }}
              />
              <div className="pl-2">
                <div className="flex items-center justify-between gap-1 text-[10px] font-semibold text-[var(--md-sys-color-on-surface-variant)] mb-1.5">
                  <span className="uppercase tracking-wider">Dampak &amp; Partisipasi</span>
                  <span className="px-2 py-0.5 rounded-full font-bold bg-[var(--md-sys-color-primary)]/15 text-[var(--md-sys-color-primary)] font-mono">
                    {imp?.foreign_power_badge || "LFP"}
                    {imp?.foreign_power_score !== null && imp?.foreign_power_score !== undefined ? ` · ${imp.foreign_power_score}` : ""}
                  </span>
                </div>
                <div className="text-lg font-extrabold font-mono text-[var(--md-sys-color-on-surface)]">
                  {Number(imp?.avg_participation_pct || 0).toFixed(1)}%{" "}
                  <span className="text-xs font-normal text-[var(--md-sys-color-on-surface-variant)]">porsi asing</span>
                </div>
                <div className="text-[11px] text-[var(--md-sys-color-on-surface-variant)] mt-1.5 flex items-center justify-between">
                  <span>Korelasi Harga: <strong className="font-mono text-[var(--md-sys-color-on-surface)]">{Number(imp?.foreign_price_corr || 0).toFixed(2)}</strong></span>
                  <span>Z: <strong className="font-mono text-[var(--md-sys-color-on-surface)]">{zScoreValue > 0 ? `+${zScoreValue.toFixed(1)}` : zScoreValue.toFixed(1)}σ</strong></span>
                </div>
              </div>
            </div>

            {/* Card 4: Counterparty & KSEI Reality */}
            <div className="bg-[var(--md-sys-color-surface-container)] border border-[var(--md-sys-color-outline-variant)] rounded-2xl p-4 shadow-xs relative overflow-hidden flex flex-col justify-between">
              <div className="absolute top-0 left-0 w-1.5 h-full" style={{ backgroundColor: getToneColor(cp?.matchup_tone) }} />
              <div className="pl-2">
                <div className="flex items-center justify-between gap-1 text-[10px] font-semibold text-[var(--md-sys-color-on-surface-variant)] mb-1.5">
                  <span className="uppercase tracking-wider">Lawan Transaksi &amp; KSEI</span>
                  <span className="px-2 py-0.5 rounded-full font-bold font-mono bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-on-surface)]">
                    KSEI {ksei?.latest_pct_asing !== null && ksei?.latest_pct_asing !== undefined ? `${ksei.latest_pct_asing}%` : "N/A"}
                  </span>
                </div>
                <div className="text-xs sm:text-sm font-extrabold text-[var(--md-sys-color-on-surface)] leading-snug">
                  {cp?.matchup_verdict}
                </div>
                <div className="text-[11px] text-[var(--md-sys-color-on-surface-variant)] mt-1.5 flex items-center justify-between">
                  <span>{ksei?.alignment_status}</span>
                  {ksei?.delta_1m_pp !== null && ksei?.delta_1m_pp !== undefined && (
                    <span className={`font-mono font-bold ${ksei.delta_1m_pp >= 0 ? "text-emerald-500" : "text-rose-500"}`}>
                      MoM {ksei.delta_1m_pp >= 0 ? `+${ksei.delta_1m_pp}` : ksei.delta_1m_pp} pp
                    </span>
                  )}
                </div>
              </div>
            </div>
          </div>

          {/* ROW 2: MODUL 1 — FOREIGN COST BASIS CHART & TOP BROKERS */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 sm:gap-5">
            <div className="lg:col-span-7 bg-[var(--md-sys-color-surface-container)] p-4 sm:p-5 rounded-2xl border border-[var(--md-sys-color-outline-variant)] shadow-xs flex flex-col justify-between">
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2 pb-3 mb-3 border-b border-[var(--md-sys-color-outline-variant)]/60">
                  <div className="flex items-center gap-2">
                    <Icon icon="ph:coins-duotone" className="text-[var(--md-sys-color-primary)]" width="20" />
                    <h3 className="text-xs sm:text-sm font-extrabold text-[var(--md-sys-color-on-surface)] uppercase tracking-tight">
                      Harga vs Foreign Avg Cost (VWAP) &amp; Akumulasi
                    </h3>
                  </div>
                  <div className="text-[11px] font-mono font-bold text-[var(--md-sys-color-on-surface)]">
                    Net {windowDays}D:{" "}
                    <span className={(cb?.total_net_value || 0) >= 0 ? "text-emerald-500" : "text-rose-500"}>
                      {formatIdrCompact(cb?.total_net_value || 0)}
                    </span>
                  </div>
                </div>
                <div className="w-full h-[300px] relative z-0">
                  <ForeignCostBasisChart timeSeries={data.timeseries} />
                </div>
              </div>
              <p className="mt-3 pt-2.5 border-t border-[var(--md-sys-color-outline-variant)]/50 text-[11px] text-[var(--md-sys-color-on-surface-variant)]">
                Garis biru putus-putus adalah rata-rata harga beli asing (VWAP) selama {windowDays} hari. Harga saat ini (Rp{" "}
                {Number(cb?.latest_close || 0).toLocaleString("id-ID")}) berada{" "}
                <strong className="text-[var(--md-sys-color-on-surface)]">
                  {pnlPct >= 0 ? `${pnlPct.toFixed(2)}% di atas` : `${Math.abs(pnlPct).toFixed(2)}% di bawah`}
                </strong>{" "}
                modal rata-rata asing.
              </p>
            </div>

            <div className="lg:col-span-5 bg-[var(--md-sys-color-surface-container)] p-4 sm:p-5 rounded-2xl border border-[var(--md-sys-color-outline-variant)] shadow-xs flex flex-col">
              <div className="flex items-center justify-between gap-2 pb-3 mb-3 border-b border-[var(--md-sys-color-outline-variant)]/60">
                <div className="flex items-center gap-2">
                  <Icon icon="ph:buildings-duotone" className="text-[var(--md-sys-color-primary)]" width="20" />
                  <h3 className="text-xs sm:text-sm font-extrabold text-[var(--md-sys-color-on-surface)] uppercase tracking-tight">
                    Top Broker Asing
                  </h3>
                </div>
                <div className="flex items-center p-0.5 rounded-lg bg-[var(--md-sys-color-surface-container-high)] border border-[var(--md-sys-color-outline-variant)] text-[10px] font-bold">
                  <button
                    onClick={() => setBrokerTab("holders")}
                    className={`px-2.5 py-1 rounded-md transition-all ${
                      brokerTab === "holders"
                        ? "bg-emerald-500 text-white"
                        : "text-[var(--md-sys-color-on-surface-variant)]"
                    }`}
                  >
                    Akumulasi
                  </button>
                  <button
                    onClick={() => setBrokerTab("sellers")}
                    className={`px-2.5 py-1 rounded-md transition-all ${
                      brokerTab === "sellers"
                        ? "bg-rose-500 text-white"
                        : "text-[var(--md-sys-color-on-surface-variant)]"
                    }`}
                  >
                    Distribusi
                  </button>
                </div>
              </div>

              <div className="overflow-x-auto flex-1">
                {brokersList.length === 0 ? (
                  <div className="flex h-48 items-center justify-center text-xs text-[var(--md-sys-color-on-surface-variant)]">
                    Tidak ada broker asing pada kategori ini.
                  </div>
                ) : (
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="text-[10px] uppercase text-[var(--md-sys-color-on-surface-variant)] border-b border-[var(--md-sys-color-outline-variant)]/60">
                        <th className="py-2 pr-2">Broker</th>
                        <th className="py-2 px-2 text-right">Net Val</th>
                        <th className="py-2 px-2 text-right">Avg {brokerTab === "holders" ? "Beli" : "Jual"}</th>
                        <th className="py-2 pl-2 text-right">PnL / Hari</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                      {brokersList.map((b) => (
                        <tr key={b.broker_code} className="hover:bg-[var(--md-sys-color-surface-container-low)]">
                          <td className="py-2.5 pr-2">
                            <div className="font-mono font-extrabold text-[var(--md-sys-color-on-surface)]">
                              {b.broker_code}
                            </div>
                            <div className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] truncate max-w-[130px]">
                              {b.broker_name}
                            </div>
                          </td>
                          <td className="py-2.5 px-2 text-right font-mono">
                            <div className={`font-bold ${b.net_value >= 0 ? "text-emerald-500" : "text-rose-500"}`}>
                              {formatIdrCompact(b.net_value)}
                            </div>
                            <div className="text-[10px] text-[var(--md-sys-color-on-surface-variant)]">
                              {Math.abs(b.net_lot).toLocaleString("id-ID")} lot
                            </div>
                          </td>
                          <td className="py-2.5 px-2 text-right font-mono font-semibold text-[var(--md-sys-color-on-surface)]">
                            {Number(brokerTab === "holders" ? b.avg_buy_price : b.avg_sell_price).toLocaleString("id-ID", {
                              maximumFractionDigits: 0,
                            })}
                          </td>
                          <td className="py-2.5 pl-2 text-right font-mono">
                            <div className={`font-bold ${b.floating_pnl_pct >= 0 ? "text-emerald-500" : "text-rose-500"}`}>
                              {brokerTab === "holders"
                                ? `${b.floating_pnl_pct >= 0 ? "+" : ""}${b.floating_pnl_pct.toFixed(1)}%`
                                : "-"}
                            </div>
                            <div className="text-[10px] text-[var(--md-sys-color-on-surface-variant)]">
                              {b.active_days}h aktif
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </div>
          </div>

          {/* ROW 3: MODUL 3 (COUNTERPARTY) & MODUL 2 (FLOW CONSISTENCY / IMPACT) */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 sm:gap-5">
            <div className="bg-[var(--md-sys-color-surface-container)] p-4 sm:p-5 rounded-2xl border border-[var(--md-sys-color-outline-variant)] shadow-xs flex flex-col justify-between">
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2 pb-3 mb-3 border-b border-[var(--md-sys-color-outline-variant)]/60">
                  <div className="flex items-center gap-2">
                    <Icon icon="ph:users-three-duotone" className="text-[var(--md-sys-color-primary)]" width="20" />
                    <h3 className="text-xs sm:text-sm font-extrabold text-[var(--md-sys-color-on-surface)] uppercase tracking-tight">
                      Tarik-Ulur: Asing vs Institusi Lokal vs Ritel
                    </h3>
                  </div>
                </div>
                <div className="grid grid-cols-3 gap-2 mb-3 text-[11px]">
                  <div className="p-2 rounded-xl bg-[var(--md-sys-color-surface-container-low)] border border-[var(--md-sys-color-outline-variant)]/50">
                    <div className="text-[10px] text-[var(--md-sys-color-on-surface-variant)]">Asing</div>
                    <div className={`font-mono font-extrabold ${(cp?.totals?.foreign || 0) >= 0 ? "text-emerald-500" : "text-rose-500"}`}>
                      {formatIdrCompact(cp?.totals?.foreign || 0)}
                    </div>
                  </div>
                  <div className="p-2 rounded-xl bg-[var(--md-sys-color-surface-container-low)] border border-[var(--md-sys-color-outline-variant)]/50">
                    <div className="text-[10px] text-[var(--md-sys-color-on-surface-variant)]">Inst. Lokal</div>
                    <div className={`font-mono font-extrabold ${(cp?.totals?.local_inst || 0) >= 0 ? "text-indigo-400" : "text-rose-500"}`}>
                      {formatIdrCompact(cp?.totals?.local_inst || 0)}
                    </div>
                  </div>
                  <div className="p-2 rounded-xl bg-[var(--md-sys-color-surface-container-low)] border border-[var(--md-sys-color-outline-variant)]/50">
                    <div className="text-[10px] text-[var(--md-sys-color-on-surface-variant)]">Ritel</div>
                    <div className={`font-mono font-extrabold ${(cp?.totals?.retail || 0) >= 0 ? "text-amber-500" : "text-emerald-500"}`}>
                      {formatIdrCompact(cp?.totals?.retail || 0)}
                    </div>
                  </div>
                </div>
                <div className="w-full h-[250px] relative z-0">
                  <CounterpartyFlowChart data={cp} />
                </div>
              </div>
              <p className="mt-3 pt-2.5 border-t border-[var(--md-sys-color-outline-variant)]/50 text-[11px] text-[var(--md-sys-color-on-surface-variant)]">
                Akumulasi paling sehat terjadi ketika kurva <span className="text-emerald-500 font-bold">Asing</span> menanjak sementara <span className="text-rose-500 font-bold">Ritel</span> menurun (distribusi barang dari ritel ke big money).
              </p>
            </div>

            <div className="bg-[var(--md-sys-color-surface-container)] p-4 sm:p-5 rounded-2xl border border-[var(--md-sys-color-outline-variant)] shadow-xs flex flex-col justify-between">
              <div>
                <div className="flex items-center justify-between pb-3 mb-3 border-b border-[var(--md-sys-color-outline-variant)]/60">
                  <div className="flex items-center gap-2">
                    <Icon icon="ph:squares-four-bold" className="text-[var(--md-sys-color-primary)]" width="20" />
                    <h3 className="text-xs sm:text-sm font-extrabold text-[var(--md-sys-color-on-surface)] uppercase tracking-tight">
                      Heatmap Broker Asing &amp; Konsistensi Arus
                    </h3>
                  </div>
                  <span className="text-[10px] font-mono font-semibold text-[var(--md-sys-color-on-surface-variant)]">
                    HHI {hhiValue.toFixed(3)} · {imp?.buy_days || 0}B / {imp?.sell_days || 0}S ({imp?.consistency_pct || 0}%)
                  </span>
                </div>
                <div className="w-full h-[305px] relative z-0">
                  <BrokerHeatmap heatmapData={data.models?.broker_heatmap} />
                </div>
              </div>
              <p className="mt-3 pt-2.5 border-t border-[var(--md-sys-color-outline-variant)]/50 text-[11px] text-[var(--md-sys-color-on-surface-variant)]">
                Menunjukkan konsistensi harian top 15 broker asing. HHI &gt; 0,4 menandakan akumulasi/distribusi terpusat pada sedikit broker jangkar.
              </p>
            </div>
          </div>

          {/* ROW 4: MODUL 4 — KSEI REALITY CHECK & T5 */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 sm:gap-5">
            <div className="lg:col-span-7 bg-[var(--md-sys-color-surface-container)] p-4 sm:p-5 rounded-2xl border border-[var(--md-sys-color-outline-variant)] shadow-xs flex flex-col justify-between">
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2 pb-3 mb-3 border-b border-[var(--md-sys-color-outline-variant)]/60">
                  <div className="flex items-center gap-2">
                    <Icon icon="ph:bank-duotone" className="text-[var(--md-sys-color-primary)]" width="20" />
                    <h3 className="text-xs sm:text-sm font-extrabold text-[var(--md-sys-color-on-surface)] uppercase tracking-tight">
                      KSEI Reality Check (6 Bulan Kepemilikan Resmi)
                    </h3>
                  </div>
                  <span className="text-[10px] font-bold px-2.5 py-0.5 rounded-full bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-on-surface)] border border-[var(--md-sys-color-outline-variant)]">
                    {ksei?.alignment_status}
                  </span>
                </div>
                <div className="w-full h-[250px] relative z-0">
                  <KseiRealityChart history={ksei?.history} />
                </div>
              </div>
              <div className="mt-3 pt-2.5 border-t border-[var(--md-sys-color-outline-variant)]/50 flex flex-wrap items-center justify-between gap-2 text-[11px] text-[var(--md-sys-color-on-surface-variant)]">
                <span>
                  Periode KSEI terakhir: <strong className="text-[var(--md-sys-color-on-surface)]">{ksei?.latest_period || "-"}</strong>
                </span>
                <span className="font-mono">
                  Asing &gt;1%: <strong>{ksei?.pct_asing_gt1 ?? 0}%</strong> · Asing &lt;1%: <strong>{ksei?.pct_asing_lt1 ?? 0}%</strong> · Ritel Murni: <strong>{ksei?.latest_pct_ritel_pure ?? 0}%</strong>
                </span>
              </div>
            </div>

            <div className="lg:col-span-5 bg-[var(--md-sys-color-surface-container)] p-4 sm:p-5 rounded-2xl border border-[var(--md-sys-color-outline-variant)] shadow-xs flex flex-col">
              <div className="flex items-center justify-between gap-2 pb-3 mb-3 border-b border-[var(--md-sys-color-outline-variant)]/60">
                <div className="flex items-center gap-2">
                  <Icon icon="ph:list-magnifying-glass-duotone" className="text-[var(--md-sys-color-primary)]" width="20" />
                  <h3 className="text-xs sm:text-sm font-extrabold text-[var(--md-sys-color-on-surface)] uppercase tracking-tight">
                    Transaksi Pemegang Saham &gt;1% (T5)
                  </h3>
                </div>
              </div>
              <div className="overflow-x-auto flex-1">
                {!ksei?.t5_recent || ksei.t5_recent.length === 0 ? (
                  <div className="flex h-48 items-center justify-center text-xs text-[var(--md-sys-color-on-surface-variant)] text-center px-4">
                    Belum ada catatan mutasi pemegang saham &gt;1% (T5) terbaru untuk {activeTicker}.
                  </div>
                ) : (
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="text-[10px] uppercase text-[var(--md-sys-color-on-surface-variant)] border-b border-[var(--md-sys-color-outline-variant)]/60">
                        <th className="py-2 pr-2">Tanggal / Investor</th>
                        <th className="py-2 px-2">Aksi</th>
                        <th className="py-2 pl-2 text-right">Nilai (M)</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                      {(ksei.t5_recent as T5Entry[]).map((t, idx) => (
                        <tr key={`${t.date}-${t.investor_name}-${idx}`} className="hover:bg-[var(--md-sys-color-surface-container-low)]">
                          <td className="py-2 pr-2">
                            <div className="font-semibold text-[var(--md-sys-color-on-surface)] truncate max-w-[180px]">
                              {t.investor_name}
                            </div>
                            <div className="text-[10px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                              {t.date} · Broker {t.broker}
                            </div>
                          </td>
                          <td className="py-2 px-2">
                            <span
                              className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                                t.action.toUpperCase().includes("BUY")
                                  ? "bg-emerald-500/15 text-emerald-500"
                                  : "bg-rose-500/15 text-rose-500"
                              }`}
                            >
                              {t.action}
                            </span>
                          </td>
                          <td className="py-2 pl-2 text-right font-mono font-bold text-[var(--md-sys-color-on-surface)]">
                            {t.value_m > 0 ? `Rp ${t.value_m.toLocaleString("id-ID")} M` : `${t.change_lot.toLocaleString("id-ID")} lot`}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

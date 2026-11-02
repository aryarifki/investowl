"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import useSWR from "swr";
import dynamic from "next/dynamic";
import { Icon } from "@iconify/react";
import type { EChartsOption } from "echarts";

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
  fmtRupiah,
  fmtSignedPct,
  toneFor,
} from "@/components/research/format";
import { StockBadges } from "@/components/research/StockBadges";

const ReactECharts = dynamic(() => import("echarts-for-react"), { ssr: false });

interface GroupTopStock {
  ticker: string;
  name: string;
  mtd_pct: number | null;
}

interface GroupSummary {
  id: string;
  name: string;
  description: string;
  hub_entity: string;
  logo_url?: string | null;
  catalog_code?: string | null;
  ticker_count: number;
  covered_tickers: number;
  avg_mtd_pct: number | null;
  advancers: number;
  decliners: number;
  public_pct_avg: number | null;
  controlling_pct_avg: number | null;
  holder_rows: number;
  monthly_covered: number;
  sid_total_covered: number | null;
  sid_total: number | null;
  top_stocks: GroupTopStock[];
  market_cap: number | null;
  market_cap_b: number | null;
  market_cap_available: boolean;
  market_cap_unit: string;
  ct_baseline: boolean;
}

interface GroupsResponse {
  as_of: string | null;
  coverage: {
    mapped_groups: number;
    mapped_tickers: number;
    total_tickers: number;
    market_cap_available: boolean;
    t5_available: boolean;
    ct_baseline: boolean;
    note: string;
  };
  top_groups: GroupSummary[];
  groups: GroupSummary[];
  notes: string[];
}

interface Constituent {
  ticker: string;
  name: string;
  sector: string;
  badges?: string[];
  badge?: string | null;
  conglomerate?: string | null;
  konglo?: string | null;
  price: number | null;
  price_date: string | null;
  change_1d_pct: number | null;
  mtd_pct: number | null;
  holder_count: number;
  controlling_pct: number;
  public_pct: number;
  max_holder_pct: number;
  free_float_est: number;
  market_cap_b: number | null;
  big_player_pct: number | null;
  foreign_total_pct: number | null;
  foreign_hidden_pct: number | null;
  retail_pct: number | null;
  sid: number | null;
  monthly: {
    period_label: string;
    total_sid: number;
    retail_pct: number;
    foreign_named_pct: number;
    foreign_hidden_pct: number;
    local_non_retail_pct: number;
  } | null;
}

interface GroupHolding {
  ticker: string;
  pct: number;
  is_controlling: boolean;
}

interface GroupTopHolding {
  name: string;
  ticker_count: number;
  total_pct: number;
  holdings: GroupHolding[];
}

interface T5Transaction {
  ticker: string;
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

interface GroupDetail {
  group: GroupSummary;
  constituents: Constituent[];
  top_holdings: GroupTopHolding[];
  transactions: T5Transaction[];
  t5_summary: T5Summary;
  data_quality: {
    monthly_composition: boolean;
    market_cap: boolean;
    t5_transactions: boolean;
    sid_history: boolean;
    ct_baseline: boolean;
    notes: string[];
  };
}

interface NetworkNode {
  id: string;
  label: string;
  name: string;
  type: "hub" | "owner" | "emiten";
  val?: number;
}

interface NetworkLink {
  source: string;
  target: string;
  pct: number;
  is_controlling: boolean;
  label: string;
}

interface NetworkData {
  group_id: string;
  group_name: string;
  hub_entity: string;
  nodes: NetworkNode[];
  links: NetworkLink[];
  stats: {
    total_nodes: number;
    total_emitens: number;
    total_links: number;
    hub_entity: string;
  };
}

type View = "jejaring" | "matriks" | "emiten";

const VIEWS = [
  { id: "jejaring", label: "Jejaring", icon: "ph:share-network-duotone" },
  { id: "matriks", label: "Matriks", icon: "ph:table-duotone" },
  { id: "emiten", label: "Emiten", icon: "ph:buildings-duotone" },
] as const;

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

export default function GroupDashboard() {
  const [selectedGroup, setSelectedGroup] = useState<string | null>(null);
  const [minPct, setMinPct] = useState(1);
  const [view, setView] = useState<View>("jejaring");
  const [isSyncing, setIsSyncing] = useState(false);
  const [syncStatus, setSyncStatus] = useState<string | null>(null);

  const { data: groupsData, error: groupsError, isLoading: groupsLoading, mutate: mutateGroups } = useSWR<GroupsResponse>(
    "/api/v1/ownership/groups",
    fetcher
  );

  const effectiveGroup = selectedGroup || groupsData?.top_groups[0]?.id || "barito";

  const { data: detail, error: detailError, isLoading: detailLoading, mutate: mutateDetail } = useSWR<GroupDetail>(
    `/api/v1/ownership/groups/${encodeURIComponent(effectiveGroup)}`,
    fetcher
  );

  const handleSyncCatalog = async () => {
    setIsSyncing(true);
    setSyncStatus(null);
    try {
      const resp = await fetch("/api/v1/ownership/groups/sync-catalog", { method: "POST" });
      const res = await resp.json();
      if (resp.ok && res.status === "success") {
        setSyncStatus(`Sukses: ${res.catalogs_synced} katalog disinkronkan (${res.unique_tickers} ticker).`);
        await mutateGroups();
        await mutateDetail();
      } else {
        setSyncStatus(res.message || "Gagal sinkronisasi katalog");
      }
    } catch {
      setSyncStatus("Gagal menghubungi server");
    } finally {
      setIsSyncing(false);
    }
  };

  const { data: network, error: networkError, isLoading: networkLoading } = useSWR<NetworkData>(
    `/api/bandar/shareholders/network-graph?group=${encodeURIComponent(effectiveGroup)}&min_pct=${minPct}`,
    fetcher
  );

  const graphOption = useMemo<EChartsOption>(() => {
    if (!network || network.nodes.length === 0) return {};
    const nameById = new Map(network.nodes.map((node) => [node.id, node.label]));
    const categoryIndex: Record<string, number> = { hub: 0, emiten: 1, owner: 2 };
    const nodes = network.nodes.map((node) => ({
      name: node.label,
      value: node.val ?? 1,
      category: categoryIndex[node.type] ?? 1,
      symbolSize: node.type === "hub" ? 52 : node.type === "emiten" ? 30 : 18,
      itemStyle: {
        color:
          node.type === "hub"
            ? "#B45309"
            : node.type === "emiten"
              ? "var(--md-sys-color-primary)"
              : "#3A7BD5",
        borderColor: "var(--md-sys-color-surface-container)",
        borderWidth: 2,
      },
      label: {
        show: true,
        position: "right" as const,
        fontSize: 9,
        color: "var(--md-sys-color-on-surface)",
      },
    }));
    const links = network.links.map((link) => ({
      source: nameById.get(link.source) ?? link.source,
      target: nameById.get(link.target) ?? link.target,
      value: link.pct,
      lineStyle: {
        width: Math.min(4, 1 + Math.max(0, link.pct) / 12),
        opacity: link.is_controlling ? 0.8 : 0.45,
        curveness: 0.12,
        color: link.is_controlling ? "#B45309" : "#64748B",
      },
      label: {
        show: link.pct >= 5,
        formatter: `${link.pct.toFixed(1)}%`,
        fontSize: 8,
        color: "var(--md-sys-color-on-surface-variant)",
      },
    }));

    return {
      backgroundColor: "transparent",
      tooltip: { trigger: "item" },
      legend: [
        {
          data: ["Hub", "Emiten", "Pemegang"],
          bottom: 0,
          textStyle: { fontSize: 10, color: "var(--md-sys-color-on-surface-variant)" },
          itemWidth: 10,
          itemHeight: 10,
        },
      ],
      series: [
        {
          type: "graph",
          layout: "force",
          roam: true,
          draggable: true,
          categories: [{ name: "Hub" }, { name: "Emiten" }, { name: "Pemegang" }],
          data: nodes,
          links,
          force: { repulsion: 190, edgeLength: [70, 145], gravity: 0.08 },
          emphasis: { focus: "adjacency", lineStyle: { width: 4 } },
          lineStyle: { color: "source", curveness: 0.12 },
          labelLayout: { hideOverlap: true },
        },
      ],
    };
  }, [network]);

  const matrixTickers = useMemo(
    () => (detail?.constituents ?? []).map((item) => item.ticker),
    [detail]
  );

  if (groupsLoading) return <LoadingBlock label="Memuat peta konglomerasi..." />;
  if (groupsError) return <ErrorBlock message={`Gagal memuat grup: ${groupsError.message}`} />;
  if (!groupsData) return <EmptyState title="Data grup tidak tersedia" />;

  return (
    <div className="max-w-7xl mx-auto space-y-4">
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div className="flex items-center gap-3.5">
          <div className="w-11 h-11 sm:w-12 sm:h-12 rounded-2xl bg-[var(--md-sys-color-surface-container)] text-[var(--md-sys-color-primary)] flex items-center justify-center shrink-0 border border-[var(--md-sys-color-outline-variant)] shadow-2xs">
            <Icon icon="ph:share-network-duotone" width="26" />
          </div>
          <div>
            <div className="inline-flex items-center gap-2 text-[9px] font-mono font-bold text-[var(--md-sys-color-primary)] uppercase tracking-wider mb-0.5">
              <span>CONGLOMERATE MAP</span>
              <span className="opacity-40">•</span>
              <span>OWNERSHIP GRAPH</span>
            </div>
            <h1 className="text-xl sm:text-2xl font-extrabold tracking-tight">
              Konglomerasi & Jejaring
            </h1>
          </div>
        </div>
        <ResearchTabs />
      </div>

      <Card className="p-4 sm:p-5">
        <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <Badge tone="primary">Grup terpilih</Badge>
              <Badge>{groupsData.coverage.mapped_groups} grup terpetakan</Badge>
              {detail?.group.ct_baseline || groupsData.coverage.ct_baseline ? (
                <Badge tone="up">Baseline CT (statis)</Badge>
              ) : null}
              {detail?.group.catalog_code ? (
                <Badge tone="neutral">Stockbit ({detail.group.catalog_code})</Badge>
              ) : null}
              <span className="text-[10px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                Harga per {fmtDate(groupsData.as_of)}
              </span>
            </div>

            <div className="mt-2.5 flex items-center gap-3">
              {detail?.group.logo_url ? (
                <div className="w-12 h-12 rounded-xl bg-white/95 p-1.5 flex items-center justify-center border border-[var(--md-sys-color-outline-variant)] shadow-2xs shrink-0 overflow-hidden">
                  <img
                    src={detail.group.logo_url}
                    alt={detail.group.name}
                    className="max-h-full max-w-full object-contain"
                    onError={(e) => {
                      (e.target as HTMLElement).style.display = "none";
                    }}
                  />
                </div>
              ) : null}
              <div className="min-w-0">
                <h2 className="text-lg sm:text-2xl font-extrabold tracking-tight truncate">
                  {detail?.group.name ?? groupsData.top_groups[0]?.name ?? "Konglomerasi"}
                </h2>
                {detail?.group.catalog_code ? (
                  <span className="text-[10px] font-mono text-[var(--md-sys-color-primary)] font-semibold">
                    Stockbit Catalog: {detail.group.catalog_code}
                  </span>
                ) : null}
              </div>
            </div>

            <p className="mt-1 text-[11px] text-[var(--md-sys-color-on-surface-variant)] max-w-2xl leading-relaxed">
              {detail?.group.description ?? groupsData.coverage.note}
            </p>
            {detail ? (
              <div className="mt-2 flex flex-wrap items-center gap-2 text-[10px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                <span>Hub: {detail.group.hub_entity || "—"}</span>
                <span className="opacity-40">•</span>
                <span>{detail.group.covered_tickers}/{detail.group.ticker_count} emiten tercakup</span>
                <span className="opacity-40">•</span>
                <span>
                  {detail.group.ct_baseline
                    ? `${fmtNumber(detail.group.sid_total)} SID tercakup`
                    : `${detail.group.monthly_covered} emiten punya snapshot KSEI`}
                </span>
              </div>
            ) : null}
          </div>

          <div className="flex flex-col sm:flex-row gap-2 w-full lg:w-auto items-stretch sm:items-end">
            <label className="block">
              <span className="block text-[9px] font-mono font-bold uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)] mb-1">
                Grup
              </span>
              <select
                value={effectiveGroup}
                onChange={(event) => setSelectedGroup(event.target.value)}
                className="w-full sm:w-[280px] rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] px-3 py-2.5 text-xs text-[var(--md-sys-color-on-surface)] focus:outline-none focus:border-[var(--md-sys-color-primary)]"
              >
                {groupsData.groups.map((group) => (
                  <option key={group.id} value={group.id}>
                    {group.name} · {group.ticker_count} saham
                  </option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="block text-[9px] font-mono font-bold uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)] mb-1">
                Min. porsi
              </span>
              <select
                value={minPct}
                onChange={(event) => setMinPct(Number(event.target.value))}
                className="w-full sm:w-[120px] rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] px-3 py-2.5 text-xs font-mono text-[var(--md-sys-color-on-surface)] focus:outline-none focus:border-[var(--md-sys-color-primary)]"
              >
                {[0.5, 1, 2, 5].map((value) => (
                  <option key={value} value={value}>
                    ≥ {value}%
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              onClick={handleSyncCatalog}
              disabled={isSyncing}
              className="px-3 py-2.5 rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] hover:bg-[var(--md-sys-color-primary-container)] text-xs font-medium text-[var(--md-sys-color-on-surface)] flex items-center justify-center gap-1.5 transition-colors disabled:opacity-50 h-[38px] cursor-pointer"
              title="Sinkronisasi Katalog Konglomerasi dari Stockbit Exodus"
            >
              <Icon
                icon={isSyncing ? "ph:spinner-gap-bold" : "ph:arrows-clockwise-bold"}
                width="15"
                className={isSyncing ? "animate-spin text-[var(--md-sys-color-primary)]" : ""}
              />
              <span>{isSyncing ? "Syncing..." : "Sync Katalog"}</span>
            </button>
          </div>
        </div>
        {syncStatus ? (
          <div className="mt-3 text-[11px] font-mono px-3 py-1.5 rounded-lg bg-[var(--md-sys-color-surface-container-highest)] text-[var(--md-sys-color-on-surface-variant)] flex items-center justify-between border border-[var(--md-sys-color-outline-variant)]/60">
            <span>{syncStatus}</span>
            <button
              type="button"
              onClick={() => setSyncStatus(null)}
              className="text-[10px] text-[var(--md-sys-color-outline)] hover:text-[var(--md-sys-color-on-surface)] ml-2"
            >
              ✕
            </button>
          </div>
        ) : null}
      </Card>

      <div>
        <div className="flex items-center justify-between gap-2 mb-2">
          <h2 className="text-xs font-bold uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)] flex items-center gap-1.5">
            <Icon icon="ph:trophy-duotone" width="15" className="text-amber-500" />
            Top 10 grup · rata-rata MTD
          </h2>
          <span className="text-[9px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
            Klik untuk memilih
          </span>
        </div>
        <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
          {groupsData.top_groups.map((group, index) => {
            const active = group.id === effectiveGroup;
            return (
              <button
                key={group.id}
                type="button"
                onClick={() => setSelectedGroup(group.id)}
                className={`rounded-xl border p-3 text-left transition-all ${
                  active
                    ? "border-[var(--md-sys-color-primary)]/50 bg-[var(--md-sys-color-primary-container)]/55 shadow-xs"
                    : "border-[var(--md-sys-color-outline-variant)]/60 bg-[var(--md-sys-color-surface-container)] hover:bg-[var(--md-sys-color-surface-container-high)]/60"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 min-w-0">
                    <span className="text-[9px] font-mono font-bold text-[var(--md-sys-color-on-surface-variant)]">
                      #{index + 1}
                    </span>
                    {group.logo_url ? (
                      <div className="w-4 h-4 rounded-full bg-white/90 p-0.5 border border-[var(--md-sys-color-outline-variant)]/40 flex items-center justify-center shrink-0 overflow-hidden">
                        <img
                          src={group.logo_url}
                          alt=""
                          className="max-h-full max-w-full object-contain"
                          onError={(e) => {
                            (e.target as HTMLElement).style.display = "none";
                          }}
                        />
                      </div>
                    ) : null}
                  </div>
                  <span className={`text-[11px] font-mono font-bold ${pctClass(group.avg_mtd_pct)}`}>
                    {fmtSignedPct(group.avg_mtd_pct)}
                  </span>
                </div>
                <div className="mt-1 text-[11px] font-bold leading-snug line-clamp-2 min-h-[28px]">
                  {group.name}
                </div>
                <div className="mt-1.5 text-[9px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                  {group.ticker_count} saham · {group.covered_tickers} tercakup
                </div>
                {group.top_stocks[0] ? (
                  <div className="mt-1 text-[9px] text-[var(--md-sys-color-on-surface-variant)] truncate">
                    Top: <span className="font-mono font-bold text-[var(--md-sys-color-primary)]">{group.top_stocks[0].ticker}</span>{" "}
                    {fmtSignedPct(group.top_stocks[0].mtd_pct)}
                  </div>
                ) : null}
              </button>
            );
          })}
        </div>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-2.5">
        <StatCard
          label="Rata-rata MTD"
          value={fmtSignedPct(detail?.group.avg_mtd_pct)}
          sub={`${detail?.group.advancers ?? 0} naik · ${detail?.group.decliners ?? 0} turun`}
          icon="ph:trend-up-duotone"
          tone={toneFor(detail?.group.avg_mtd_pct)}
        />
        <StatCard
          label="Emiten tercakup"
          value={`${detail?.group.covered_tickers ?? 0}/${detail?.group.ticker_count ?? 0}`}
          sub="Punya baris pemegang saham"
          icon="ph:buildings-duotone"
          tone="primary"
        />
        <StatCard
          label="Rata-rata publik"
          value={fmtPct(detail?.group.public_pct_avg)}
          sub="Snapshot pemegang saham"
          icon="ph:users-three-duotone"
        />
        <StatCard
          label="Rata-rata pengendali"
          value={fmtPct(detail?.group.controlling_pct_avg)}
          sub="Berdasarkan flag controlling"
          icon="ph:crown-duotone"
        />
        <StatCard
          label="Market cap grup"
          value={fmtMarketCapB(detail?.group.market_cap_b)}
          sub={detail?.group.market_cap_available ? "Baseline CT / harga x shares" : "Belum tersedia"}
          icon="ph:currency-circle-dollar-duotone"
          tone="primary"
        />
      </div>

      <div className="border-b border-[var(--md-sys-color-outline-variant)]">
        <div className="flex gap-1.5 overflow-x-auto scrollbar-none pb-2">
          {VIEWS.map((item) => {
            const active = view === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setView(item.id)}
                className={`flex items-center gap-2 rounded-lg border px-3.5 py-2 text-xs font-bold transition-all whitespace-nowrap ${
                  active
                    ? "border-[var(--md-sys-color-primary)] bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)]"
                    : "border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container)] text-[var(--md-sys-color-on-surface-variant)] hover:bg-[var(--md-sys-color-surface-container-high)]"
                }`}
              >
                <Icon icon={item.icon} width="15" />
                {item.label}
              </button>
            );
          })}
        </div>
      </div>

      {view === "jejaring" ? (
        <Card className="p-4 sm:p-5">
          <SectionTitle
            icon="ph:share-network-duotone"
            title="Jejaring kepemilikan"
            subtitle={
              network
                ? `${network.stats.total_nodes} simpul · ${network.stats.total_links} relasi · min ${minPct}%`
                : "Memuat jejaring..."
            }
            action={
              network ? <Badge tone="primary">{network.stats.total_emitens} emiten</Badge> : null
            }
          />
          <div className="mt-3">
            {networkLoading ? <LoadingBlock label="Memuat graph kepemilikan..." /> : null}
            {networkError ? <ErrorBlock message={`Gagal memuat graph: ${networkError.message}`} /> : null}
            {network && network.nodes.length > 0 ? (
              <div className="rounded-xl border border-[var(--md-sys-color-outline-variant)]/50 bg-[var(--md-sys-color-surface-container-low)]/40 overflow-hidden">
                <ReactECharts option={graphOption} style={{ height: 540, width: "100%" }} notMerge lazyUpdate />
              </div>
            ) : !networkLoading && !networkError ? (
              <EmptyState
                icon="ph:share-network-duotone"
                title="Tidak ada relasi pada ambang ini"
                description="Turunkan minimum porsi atau pilih grup lain untuk melihat jejaring."
              />
            ) : null}
          </div>
          <p className="mt-3 text-[10px] leading-relaxed text-[var(--md-sys-color-on-surface-variant)]">
            Node emiten dan pemegang saham berasal dari snapshot company_shareholders. Garis
            menunjukkan porsi kepemilikan; garis tebal/oranye menandai status pengendali.
          </p>
        </Card>
      ) : null}

      {view === "matriks" ? (
        <div className="space-y-4">
          <Card className="overflow-hidden">
            <div className="p-4 sm:p-5 border-b border-[var(--md-sys-color-outline-variant)]/60">
              <SectionTitle
                icon="ph:table-duotone"
                title="Matriks kepemilikan silang"
                subtitle="Pemegang yang muncul di minimal 2 emiten dalam grup"
                action={<Badge>{detail?.top_holdings.length ?? 0} entitas</Badge>}
              />
            </div>
            {detailLoading ? (
              <div className="p-5">
                <LoadingBlock label="Memuat matriks..." />
              </div>
            ) : detail && detail.top_holdings.length > 0 ? (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[10px]">
                  <thead className="bg-[var(--md-sys-color-surface-container-high)]/70 text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                    <tr>
                      <th className="sticky left-0 z-10 bg-[var(--md-sys-color-surface-container-high)] px-3 py-2.5 font-bold min-w-[210px]">
                        Pemegang
                      </th>
                      <th className="px-2 py-2.5 font-bold text-right">Total</th>
                      {matrixTickers.map((ticker) => (
                        <th key={ticker} className="px-2 py-2.5 font-bold text-center min-w-[62px]">
                          {ticker}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                    {detail.top_holdings.map((holder) => {
                      const byTicker = new Map(holder.holdings.map((item) => [item.ticker, item]));
                      return (
                        <tr
                          key={holder.name}
                          className="hover:bg-[var(--md-sys-color-surface-container-high)]/40"
                        >
                          <td className="sticky left-0 z-10 bg-[var(--md-sys-color-surface-container)] px-3 py-2 font-medium max-w-[260px]">
                            <span className="line-clamp-1">{holder.name}</span>
                            <span className="text-[8px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                              {holder.ticker_count} emiten
                            </span>
                          </td>
                          <td className="px-2 py-2 text-right font-mono font-bold text-[var(--md-sys-color-primary)]">
                            {fmtPct(holder.total_pct)}
                          </td>
                          {matrixTickers.map((ticker) => {
                            const item = byTicker.get(ticker);
                            if (!item) {
                              return (
                                <td key={ticker} className="px-2 py-2 text-center text-[var(--md-sys-color-on-surface-variant)]/40">
                                  ·
                                </td>
                              );
                            }
                            return (
                              <td
                                key={ticker}
                                className={`px-2 py-2 text-center font-mono ${
                                  item.is_controlling
                                    ? "text-amber-700 dark:text-amber-400 font-bold"
                                    : "text-[var(--md-sys-color-on-surface)]"
                                }`}
                                title={`${holder.name} di ${ticker}: ${fmtPct(item.pct, 3)}`}
                              >
                                {item.pct > 0 ? item.pct.toFixed(2) : "0"}
                              </td>
                            );
                          })}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : !detailLoading ? (
              <div className="p-5">
                <EmptyState
                  icon="ph:table-duotone"
                  title="Matriks belum tersedia"
                  description="Tidak ada pemegang yang muncul di lebih dari satu emiten pada grup ini."
                />
              </div>
            ) : null}
            <div className="p-4 border-t border-[var(--md-sys-color-outline-variant)]/60">
              <div className="text-[9px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                Nilai adalah persentase saham emiten. Sel kosong berarti pemegang tidak tercatat di emiten tersebut.
              </div>
            </div>
          </Card>

          <Card className="p-4 sm:p-5">
            <SectionTitle
              icon="ph:receipt-duotone"
              title="Transaksi T5 grup"
              subtitle={
                detail?.t5_summary
                  ? `${detail.t5_summary.count} transaksi · ${detail.t5_summary.buy_count} beli / ${detail.t5_summary.sell_count} jual`
                  : "Transaksi besar emiten dalam grup"
              }
              action={
                detail?.t5_summary && detail.t5_summary.count > 0 ? (
                  <Badge tone={detail.t5_summary.net_value_m >= 0 ? "up" : "down"}>
                    Net {detail.t5_summary.net_value_m >= 0 ? "+" : ""}
                    {fmtNumber(detail.t5_summary.net_value_m, 2)} M
                  </Badge>
                ) : null
              }
            />
            {detail && detail.transactions.length > 0 ? (
              <div className="mt-3 max-h-[520px] overflow-auto rounded-xl border border-[var(--md-sys-color-outline-variant)]/50">
                <table className="w-full min-w-[1050px] text-left text-[11px]">
                  <thead className="sticky top-0 z-10 bg-[var(--md-sys-color-surface-container-high)] text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                    <tr>
                      <th className="px-3 py-2.5 font-bold">Tanggal</th>
                      <th className="px-3 py-2.5 font-bold">Emiten</th>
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
                    {detail.transactions.map((tx, index) => {
                      const action = (tx.action ?? "").toUpperCase();
                      const lot = tx.change_lot ?? 0;
                      return (
                        <tr
                          key={`${tx.ticker}-${tx.date}-${tx.broker}-${tx.name}-${index}`}
                          className="hover:bg-[var(--md-sys-color-surface-container-high)]/40"
                        >
                          <td className="px-3 py-2.5 font-mono whitespace-nowrap">{tx.date ?? "—"}</td>
                          <td className="px-3 py-2.5 font-mono font-bold text-[var(--md-sys-color-primary)]">
                            {tx.ticker}
                          </td>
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
              <div className="mt-3">
                <EmptyState
                  icon="ph:receipt-duotone"
                  title="Belum ada transaksi T5 untuk grup ini"
                  description="Baseline CT tidak memuat transaksi T5 untuk emiten di grup ini. Tidak ada data sintetis yang ditampilkan."
                />
              </div>
            )}
          </Card>
        </div>
      ) : null}

      {view === "emiten" ? (
        <Card className="overflow-hidden">
          <div className="p-4 sm:p-5 border-b border-[var(--md-sys-color-outline-variant)]/60">
            <SectionTitle
              icon="ph:buildings-duotone"
              title="Emiten dalam grup"
              subtitle="Harga, kepemilikan, dan snapshot KSEI"
              action={<Badge>{detail?.constituents.length ?? 0} emiten</Badge>}
            />
          </div>
          {detailLoading ? (
            <div className="p-5">
              <LoadingBlock label="Memuat emiten grup..." />
            </div>
          ) : detailError ? (
            <div className="p-5">
              <ErrorBlock message={`Gagal memuat grup: ${detailError.message}`} />
            </div>
          ) : detail ? (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[1420px] text-left text-[11px]">
                <thead className="bg-[var(--md-sys-color-surface-container-high)]/70 text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                  <tr>
                    <th className="px-4 py-2.5 font-bold">#</th>
                    <th className="px-4 py-2.5 font-bold">Emiten</th>
                    <th className="px-4 py-2.5 font-bold">Sektor</th>
                    <th className="px-4 py-2.5 font-bold text-right">Harga</th>
                    <th className="px-4 py-2.5 font-bold text-right">1D</th>
                    <th className="px-4 py-2.5 font-bold text-right">MTD</th>
                    <th className="px-4 py-2.5 font-bold text-right">Big Player</th>
                    <th className="px-4 py-2.5 font-bold text-right">Foreign Hidden</th>
                    <th className="px-4 py-2.5 font-bold text-right">Retail</th>
                    <th className="px-4 py-2.5 font-bold text-right">SID</th>
                    <th className="px-4 py-2.5 font-bold text-right">Market Cap</th>
                    <th className="px-4 py-2.5 font-bold text-right">Holders</th>
                    <th className="px-4 py-2.5 font-bold text-right">Pengendali</th>
                    <th className="px-4 py-2.5 font-bold text-right">Publik</th>
                    <th className="px-4 py-2.5 font-bold text-right">Free float</th>
                    <th className="px-4 py-2.5 font-bold">KSEI</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                  {detail.constituents.map((item, index) => (
                    <tr key={item.ticker} className="hover:bg-[var(--md-sys-color-surface-container-high)]/40">
                      <td className="px-4 py-2.5 font-mono text-[var(--md-sys-color-on-surface-variant)]">
                        {index + 1}
                      </td>
                      <td className="px-4 py-2.5">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <Link
                            href={`/ownership?tab=saham&ticker=${encodeURIComponent(item.ticker)}`}
                            className="font-mono font-bold text-[var(--md-sys-color-primary)] hover:underline"
                          >
                            {item.ticker}
                          </Link>
                          <StockBadges
                            badges={item.badges}
                            badge={item.badge}
                            showConglomerate={false}
                            size="sm"
                          />
                        </div>
                        <div className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] max-w-[220px] line-clamp-1">
                          {item.name}
                        </div>
                      </td>
                      <td className="px-4 py-2.5 text-[10px] text-[var(--md-sys-color-on-surface-variant)]">
                        {item.sector}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono">{fmtRupiah(item.price)}</td>
                      <td className={`px-4 py-2.5 text-right font-mono font-bold ${pctClass(item.change_1d_pct)}`}>
                        {fmtSignedPct(item.change_1d_pct)}
                      </td>
                      <td className={`px-4 py-2.5 text-right font-mono font-bold ${pctClass(item.mtd_pct)}`}>
                        {fmtSignedPct(item.mtd_pct)}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono whitespace-nowrap">{fmtPct(item.big_player_pct)}</td>
                      <td className="px-4 py-2.5 text-right font-mono whitespace-nowrap">{fmtPct(item.foreign_hidden_pct)}</td>
                      <td className="px-4 py-2.5 text-right font-mono whitespace-nowrap">{fmtPct(item.retail_pct)}</td>
                      <td className="px-4 py-2.5 text-right font-mono whitespace-nowrap">
                        {item.sid != null ? fmtNumber(item.sid) : "—"}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono whitespace-nowrap">
                        {fmtMarketCapB(item.market_cap_b)}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono">{fmtNumber(item.holder_count)}</td>
                      <td className="px-4 py-2.5 text-right font-mono">{fmtPct(item.controlling_pct)}</td>
                      <td className="px-4 py-2.5 text-right font-mono">{fmtPct(item.public_pct)}</td>
                      <td className="px-4 py-2.5 text-right font-mono">{fmtPct(item.free_float_est)}</td>
                      <td className="px-4 py-2.5 text-[9px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                        {item.monthly?.period_label ?? "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
          <div className="p-4 border-t border-[var(--md-sys-color-outline-variant)]/60">
            <DataNote tone={detail?.data_quality.ct_baseline ? "info" : "warning"}>
              <ul className="list-disc pl-4 space-y-1">
                <li>
                  {detail?.data_quality.market_cap
                    ? "Market cap dihitung dari baseline CT atau harga terakhir x listed shares IDX."
                    : "Market cap per emiten belum tersedia, sehingga urutan memakai MTD."}
                </li>
                <li>
                  {detail?.data_quality.t5_transactions
                    ? "Transaksi T5 berasal dari baseline CT (quarantined), bukan data sinyal."
                    : "Transaksi T5 belum tersedia untuk emiten di grup ini."}
                </li>
                <li>
                  {groupsData.coverage.ct_baseline
                    ? `Grup yang dipetakan: ${groupsData.coverage.mapped_groups} grup baseline CT.`
                    : `Grup yang dipetakan: ${groupsData.coverage.mapped_groups} preset.`}
                </li>
              </ul>
            </DataNote>
          </div>
        </Card>
      ) : null}
    </div>
  );
}

function fmtMarketCapB(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  if (value >= 1_000) return `Rp ${(value / 1_000).toFixed(2)} T`;
  return `Rp ${fmtNumber(value, 0)} M`;
}

function fmtLot(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  const abs = Math.abs(value);
  const sign = value < 0 ? "-" : "";
  if (abs >= 1_000_000) return `${sign}${(abs / 1_000_000).toFixed(1)} jt`;
  if (abs >= 1_000) return `${sign}${(abs / 1_000).toFixed(0)}k`;
  return `${sign}${fmtNumber(abs)}`;
}

function pctClass(value: number | null | undefined): string {
  const tone = toneFor(value);
  if (tone === "up") return "text-emerald-600 dark:text-emerald-400";
  if (tone === "down") return "text-rose-600 dark:text-rose-400";
  return "text-[var(--md-sys-color-on-surface-variant)]";
}

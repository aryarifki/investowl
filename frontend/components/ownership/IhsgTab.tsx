"use client";

import React, { useMemo } from "react";
import useSWR from "swr";
import { Icon } from "@iconify/react";

import {
  Badge,
  Card,
  DataNote,
  EmptyState,
  ErrorBlock,
  LoadingBlock,
  MiniBars,
  SectionTitle,
  StatCard,
} from "@/components/research/ui";
import {
  fmtCompact,
  fmtDate,
  fmtNumber,
  fmtSignedPct,
  toneFor,
} from "@/components/research/format";

interface IndexPoint {
  date: string;
  close: number;
  volume: number;
  value: number;
  market_cap: number | null;
}

interface SectorRow {
  code: string;
  name: string;
  close: number;
  change_1d_pct: number | null;
  change_1w_pct: number | null;
  change_1m_pct: number | null;
  date: string;
}

interface MarketOverview {
  index: {
    code: string;
    name: string;
    date: string;
    close: number;
    change_1d_pct: number | null;
    return_1w_pct: number | null;
    return_1m_pct: number | null;
    return_3m_pct: number | null;
    return_6m_pct: number | null;
    return_1y_pct: number | null;
    return_ytd_pct: number | null;
    high_52w: number | null;
    low_52w: number | null;
    market_cap: number | null;
    value: number | null;
    volume: number | null;
  };
  history: IndexPoint[];
  sectors: SectorRow[];
  breadth: {
    advancers: number;
    decliners: number;
    unchanged: number;
    total: number;
  };
  foreign_flow: {
    date: string | null;
    "1d": number | null;
    "1w": number | null;
    "1m": number | null;
  };
  ownership_coverage: {
    covered_tickers: number;
    total_tickers: number;
    period_date: string | null;
    composition_available: boolean;
    top20_available: boolean;
    note: string;
  };
  data_quality: {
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

export default function IhsgTab() {
  const { data, error, isLoading } = useSWR<MarketOverview>(
    "/api/v1/ownership/market?history_limit=260",
    fetcher
  );

  const topSectors = useMemo(() => (data?.sectors ?? []).slice(0, 14), [data]);
  const coveragePct = data
    ? Math.min(100, (data.ownership_coverage.covered_tickers / Math.max(1, data.ownership_coverage.total_tickers)) * 100)
    : 0;

  if (isLoading) return <LoadingBlock label="Memuat IHSG dan rotasi sektor..." />;
  if (error) return <ErrorBlock message={`Gagal memuat IHSG: ${error.message}`} />;
  if (!data) return <EmptyState title="Data IHSG tidak tersedia" />;

  return (
    <div className="space-y-4">
      <Card className="p-4 sm:p-5 overflow-hidden relative">
        <div className="absolute -right-16 -top-20 h-56 w-56 rounded-full bg-[var(--md-sys-color-primary)]/5 blur-3xl pointer-events-none" />
        <div className="relative flex flex-col sm:flex-row sm:items-end justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <Badge tone="primary">IHSG</Badge>
              <Badge tone="neutral">COMPOSITE</Badge>
              <span className="text-[10px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                Per {fmtDate(data.index.date)}
              </span>
            </div>
            <div className="mt-2 flex items-end gap-3 flex-wrap">
              <span className="text-3xl sm:text-4xl font-extrabold tracking-tight">
                {fmtNumber(data.index.close, 3)}
              </span>
              <span
                className={`text-sm font-mono font-bold mb-1 ${
                  toneFor(data.index.change_1d_pct) === "up"
                    ? "text-emerald-600 dark:text-emerald-400"
                    : toneFor(data.index.change_1d_pct) === "down"
                      ? "text-rose-600 dark:text-rose-400"
                      : "text-[var(--md-sys-color-on-surface-variant)]"
                }`}
              >
                {fmtSignedPct(data.index.change_1d_pct)}
              </span>
            </div>
            <p className="mt-1 text-[11px] text-[var(--md-sys-color-on-surface-variant)]">
              {fmtDate(data.history[0]?.date)} — {fmtDate(data.history[data.history.length - 1]?.date)}
              {" · "}
              {data.history.length} titik data
            </p>
          </div>
          <div className="grid grid-cols-3 gap-2 w-full sm:w-auto">
            <MiniStat label="1W" value={data.index.return_1w_pct} />
            <MiniStat label="1M" value={data.index.return_1m_pct} />
            <MiniStat label="YTD" value={data.index.return_ytd_pct} />
          </div>
        </div>

        <div className="relative mt-5">
          <IndexChart points={data.history} />
        </div>
      </Card>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5">
        <StatCard
          label="3 bulan"
          value={fmtSignedPct(data.index.return_3m_pct)}
          sub="Return harga"
          icon="ph:chart-line-up-duotone"
          tone={toneFor(data.index.return_3m_pct)}
        />
        <StatCard
          label="6 bulan"
          value={fmtSignedPct(data.index.return_6m_pct)}
          sub="Return harga"
          icon="ph:chart-line-duotone"
          tone={toneFor(data.index.return_6m_pct)}
        />
        <StatCard
          label="52W high / low"
          value={`${fmtNumber(data.index.high_52w, 0)} / ${fmtNumber(data.index.low_52w, 0)}`}
          sub="Batas 52 minggu"
          icon="ph:arrows-down-up-duotone"
        />
        <StatCard
          label="Market cap"
          value={data.index.market_cap ? `Rp ${fmtCompact(data.index.market_cap)}` : "—"}
          sub="Nilai pasar indeks"
          icon="ph:coins-duotone"
          tone="primary"
        />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-[1.05fr_0.95fr] gap-4">
        <Card className="p-4 sm:p-5">
          <SectionTitle
            icon="ph:chart-bar-duotone"
            title="Breadth pasar"
            subtitle="Perubahan harga harian seluruh emiten"
            action={<Badge>{data.breadth.total} emiten</Badge>}
          />
          <div className="mt-4 grid grid-cols-1 sm:grid-cols-[1fr_180px] gap-5 items-center">
            <MiniBars
              items={[
                { label: "Naik", value: data.breadth.advancers, color: "#10B981" },
                { label: "Turun", value: data.breadth.decliners, color: "#F43F5E" },
                { label: "Stagnan", value: data.breadth.unchanged, color: "#9CA3AF" },
              ]}
            />
            <div className="rounded-xl border border-[var(--md-sys-color-outline-variant)]/60 bg-[var(--md-sys-color-surface-container-high)]/45 p-3.5 text-center">
              <div className="text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                Rasio naik
              </div>
              <div className="text-2xl font-extrabold text-emerald-600 dark:text-emerald-400 mt-1">
                {data.breadth.total > 0
                  ? `${((data.breadth.advancers / data.breadth.total) * 100).toFixed(1)}%`
                  : "—"}
              </div>
              <div className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] mt-1">
                dari {data.breadth.total} emiten
              </div>
            </div>
          </div>
        </Card>

        <Card className="p-4 sm:p-5">
          <SectionTitle
            icon="ph:globe-hemisphere-west-duotone"
            title="Foreign flow pasar"
            subtitle={`Agregat foreign_net_broker · ${fmtDate(data.foreign_flow.date)}`}
          />
          <div className="mt-4 grid grid-cols-3 gap-2.5">
            <FlowCard label="1 hari" value={data.foreign_flow["1d"]} />
            <FlowCard label="1 minggu" value={data.foreign_flow["1w"]} />
            <FlowCard label="1 bulan" value={data.foreign_flow["1m"]} />
          </div>
          <p className="mt-3 text-[10px] leading-relaxed text-[var(--md-sys-color-on-surface-variant)]">
            Angka ini adalah arus neto broker asing, bukan perubahan kepemilikan asing.
            Nilai positif berarti net buy.
          </p>
        </Card>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-[1.15fr_0.85fr] gap-4">
        <Card className="overflow-hidden">
          <div className="p-4 sm:p-5 border-b border-[var(--md-sys-color-outline-variant)]/60">
            <SectionTitle
              icon="ph:squares-four-duotone"
              title="Indeks & sektor"
              subtitle="Diurutkan berdasarkan return 1 bulan"
              action={<Badge>{data.sectors.length} indeks</Badge>}
            />
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[11px]">
              <thead className="bg-[var(--md-sys-color-surface-container-high)]/70 text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                <tr>
                  <th className="px-4 py-2.5 font-bold">Kode</th>
                  <th className="px-4 py-2.5 font-bold">Nama</th>
                  <th className="px-4 py-2.5 font-bold text-right">Close</th>
                  <th className="px-4 py-2.5 font-bold text-right">1D</th>
                  <th className="px-4 py-2.5 font-bold text-right">1W</th>
                  <th className="px-4 py-2.5 font-bold text-right">1M</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                {topSectors.map((sector) => (
                  <tr key={sector.code} className="hover:bg-[var(--md-sys-color-surface-container-high)]/40">
                    <td className="px-4 py-2.5 font-mono font-bold text-[var(--md-sys-color-primary)]">
                      {sector.code}
                    </td>
                    <td className="px-4 py-2.5 text-[10px] text-[var(--md-sys-color-on-surface-variant)] max-w-[220px] truncate">
                      {sector.name}
                    </td>
                    <td className="px-4 py-2.5 text-right font-mono">{fmtNumber(sector.close, 2)}</td>
                    <td className={`px-4 py-2.5 text-right font-mono font-bold ${pctClass(sector.change_1d_pct)}`}>
                      {fmtSignedPct(sector.change_1d_pct)}
                    </td>
                    <td className={`px-4 py-2.5 text-right font-mono font-bold ${pctClass(sector.change_1w_pct)}`}>
                      {fmtSignedPct(sector.change_1w_pct)}
                    </td>
                    <td className={`px-4 py-2.5 text-right font-mono font-bold ${pctClass(sector.change_1m_pct)}`}>
                      {fmtSignedPct(sector.change_1m_pct)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>

        <div className="space-y-4">
          <Card className="p-4 sm:p-5">
            <SectionTitle
              icon="ph:chart-donut-duotone"
              title="Kepemilikan IHSG"
              subtitle="Cakupan snapshot KSEI"
            />
            <div className="mt-4">
              <div className="flex items-end justify-between gap-3">
                <div>
                  <div className="text-2xl font-extrabold text-[var(--md-sys-color-primary)]">
                    {data.ownership_coverage.covered_tickers}
                  </div>
                  <div className="text-[10px] text-[var(--md-sys-color-on-surface-variant)]">
                    dari {data.ownership_coverage.total_tickers} emiten
                  </div>
                </div>
                <Badge tone="warning">Terbatas</Badge>
              </div>
              <div className="mt-3 h-2 rounded-full bg-[var(--md-sys-color-surface-container-highest)] overflow-hidden">
                <div
                  className="h-full rounded-full bg-[var(--md-sys-color-primary)]"
                  style={{ width: `${coveragePct}%` }}
                />
              </div>
              <p className="mt-3 text-[10px] leading-relaxed text-[var(--md-sys-color-on-surface-variant)]">
                {data.ownership_coverage.note}
              </p>
            </div>
          </Card>

          <Card className="p-4 sm:p-5">
            <SectionTitle
              icon="ph:database-duotone"
              title="Sumber & batas"
              subtitle="Transparansi data"
            />
            <div className="mt-3 space-y-2">
              <DataNote tone="warning">
                <ul className="list-disc pl-4 space-y-1">
                  {data.data_quality.notes.map((note) => (
                    <li key={note}>{note}</li>
                  ))}
                  <li>Komposisi kepemilikan IHSG dan Top 20 konstituen belum tersedia.</li>
                </ul>
              </DataNote>
              <div className="grid grid-cols-2 gap-2 text-[10px] font-mono">
                <SourceRow label="IHSG" ok />
                <SourceRow label="Breadth" ok />
                <SourceRow label="Foreign flow" ok />
                <SourceRow label="Top 20" ok={false} />
                <SourceRow label="Komposisi IHSG" ok={false} />
                <SourceRow label="Market cap emiten" ok={false} />
              </div>
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}

function MiniStat({ label, value }: { label: string; value: number | null }) {
  return (
    <div className="rounded-lg border border-[var(--md-sys-color-outline-variant)]/60 bg-[var(--md-sys-color-surface-container-high)]/50 px-2.5 py-2 text-center">
      <div className="text-[8px] font-mono font-bold uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
        {label}
      </div>
      <div className={`text-xs font-mono font-bold mt-0.5 ${pctClass(value)}`}>
        {fmtSignedPct(value)}
      </div>
    </div>
  );
}

function FlowCard({ label, value }: { label: string; value: number | null }) {
  const tone = toneFor(value);
  return (
    <div className="rounded-xl border border-[var(--md-sys-color-outline-variant)]/50 bg-[var(--md-sys-color-surface-container-high)]/45 p-3">
      <div className="text-[8px] font-mono font-bold uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
        {label}
      </div>
      <div className={`mt-1 text-sm font-extrabold font-mono ${pctClass(value)}`}>
        {value === null ? "—" : `Rp ${fmtCompact(value)}`}
      </div>
      <div className="mt-0.5 text-[9px] text-[var(--md-sys-color-on-surface-variant)]">
        {tone === "up" ? "net buy" : tone === "down" ? "net sell" : "flat"}
      </div>
    </div>
  );
}

function SourceRow({ label, ok }: { label: string; ok: boolean }) {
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

function pctClass(value: number | null | undefined): string {
  const tone = toneFor(value);
  if (tone === "up") return "text-emerald-600 dark:text-emerald-400";
  if (tone === "down") return "text-rose-600 dark:text-rose-400";
  return "text-[var(--md-sys-color-on-surface-variant)]";
}

function IndexChart({ points }: { points: IndexPoint[] }) {
  if (points.length < 2) return <EmptyState title="Riwayat IHSG belum cukup" />;

  const width = 900;
  const height = 220;
  const closes = points.map((point) => point.close);
  const min = Math.min(...closes);
  const max = Math.max(...closes);
  const range = max - min || 1;
  const coords = points.map((point, index) => {
    const x = (index / (points.length - 1)) * width;
    const y = height - 12 - ((point.close - min) / range) * (height - 24);
    return { x, y };
  });
  const line = coords.map((point) => `${point.x.toFixed(2)},${point.y.toFixed(2)}`).join(" ");
  const area = `0,${height} ${line} ${width},${height}`;

  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-[190px] sm:h-[230px]" preserveAspectRatio="none" role="img" aria-label="Grafik IHSG">
      <defs>
        <linearGradient id="ihsg-area" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="var(--md-sys-color-primary)" stopOpacity="0.22" />
          <stop offset="100%" stopColor="var(--md-sys-color-primary)" stopOpacity="0" />
        </linearGradient>
      </defs>
      {[0.25, 0.5, 0.75].map((ratio) => (
        <line
          key={ratio}
          x1="0"
          x2={width}
          y1={height * ratio}
          y2={height * ratio}
          stroke="var(--md-sys-color-outline-variant)"
          strokeWidth="0.5"
          strokeDasharray="3 5"
          opacity="0.55"
        />
      ))}
      <polygon points={area} fill="url(#ihsg-area)" />
      <polyline
        points={line}
        fill="none"
        stroke="var(--md-sys-color-primary)"
        strokeWidth="2"
        strokeLinejoin="round"
        strokeLinecap="round"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

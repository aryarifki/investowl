"use client";

import React, { useDeferredValue, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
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
import {
  categoryLabel,
  fmtDate,
  fmtPct,
  fmtRupiah,
  fmtSignedPct,
  toneFor,
} from "@/components/research/format";

interface InvestorSearchItem {
  name: string;
  ticker_count: number;
  total_pct: number;
  max_pct: number;
  controlling_count: number;
}

interface InvestorSearchResponse {
  query: string;
  count: number;
  results: InvestorSearchItem[];
}

interface InvestorHolding {
  ticker: string;
  name: string;
  sector: string;
  pct: number;
  is_controlling: boolean;
  category: string;
  price: {
    date: string | null;
    close: number;
    change_1d_pct: number | null;
    mtd_pct: number | null;
  } | null;
  monthly: {
    period_label: string;
    total_sid: number;
    retail_pct: number;
    foreign_named_pct: number;
    foreign_hidden_pct: number;
    local_non_retail_pct: number;
  } | null;
}

interface InvestorDetail {
  name: string;
  summary: {
    ticker_count: number;
    total_pct: number;
    max_pct: number;
    controlling_count: number;
    substantial_count: number;
    public_count: number;
    sectors: string[];
  };
  holdings: InvestorHolding[];
  data_quality: {
    periodized_holdings: boolean;
    t5_transactions: boolean;
    gl: boolean;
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

export default function InvestorOwnershipTab() {
  const searchParams = useSearchParams();
  const nameParam = searchParams.get("name")?.trim() ?? "";
  const [query, setQuery] = useState("");
  const [selectedName, setSelectedName] = useState<string | null>(nameParam || null);
  const deferredQuery = useDeferredValue(query.trim());

  const { data: search, isLoading: searchLoading } = useSWR<InvestorSearchResponse>(
    `/api/v1/ownership/investors?q=${encodeURIComponent(deferredQuery)}&limit=15`,
    fetcher
  );

  const effectiveName = selectedName || search?.results[0]?.name || "";
  const { data: detail, error, isLoading } = useSWR<InvestorDetail>(
    effectiveName
      ? `/api/v1/ownership/investors/detail?name=${encodeURIComponent(effectiveName)}`
      : null,
    fetcher
  );

  const sectors = useMemo(() => detail?.summary.sectors ?? [], [detail]);

  return (
    <div className="grid grid-cols-1 lg:grid-cols-[310px_minmax(0,1fr)] gap-4">
      <Card className="p-4 h-fit lg:sticky lg:top-20">
        <SectionTitle
          icon="ph:users-three-duotone"
          title="Investor"
          subtitle="Kepemilikan tercatat di snapshot"
        />
        <div className="relative mt-3">
          <Icon
            icon="ph:magnifying-glass-duotone"
            width="15"
            className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--md-sys-color-on-surface-variant)]"
          />
          <input
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setSelectedName(null);
            }}
            placeholder="Cari nama investor..."
            aria-label="Cari investor"
            className="w-full rounded-xl border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-high)] pl-9 pr-3 py-2.5 text-xs text-[var(--md-sys-color-on-surface)] placeholder:text-[var(--md-sys-color-on-surface-variant)] focus:outline-none focus:border-[var(--md-sys-color-primary)]"
          />
        </div>

        <div className="mt-3 space-y-1.5 max-h-[520px] overflow-y-auto pr-1">
          {searchLoading ? (
            <div className="py-6 text-center text-[10px] font-mono text-[var(--md-sys-color-on-surface-variant)] animate-pulse">
              Mencari investor...
            </div>
          ) : search && search.results.length > 0 ? (
            search.results.map((item) => {
              const active = item.name === effectiveName;
              return (
                <button
                  key={item.name}
                  type="button"
                  onClick={() => setSelectedName(item.name)}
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
                    <span>{fmtPct(item.total_pct)} total</span>
                    {item.controlling_count > 0 ? (
                      <>
                        <span className="opacity-40">•</span>
                        <span className="text-amber-600 dark:text-amber-400">pengendali</span>
                      </>
                    ) : null}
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
          <DataNote tone="warning">
            Daftar ini berasal dari snapshot pemegang saham. Investor kecil di bawah ambang
            pencatatan bisa tidak muncul.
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
                    <Badge tone="primary">Investor</Badge>
                    <Badge tone="warning">Snapshot</Badge>
                  </div>
                  <h2 className="mt-2 text-lg sm:text-2xl font-extrabold tracking-tight">
                    {detail.name}
                  </h2>
                  <p className="mt-0.5 text-[11px] text-[var(--md-sys-color-on-surface-variant)]">
                    {detail.summary.ticker_count} emiten tercatat · {sectors.length} sektor
                  </p>
                </div>
                <div className="text-right shrink-0">
                  <div className="text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                    Total porsi tercatat
                  </div>
                  <div className="text-xl font-extrabold text-[var(--md-sys-color-primary)]">
                    {fmtPct(detail.summary.total_pct)}
                  </div>
                </div>
              </div>
            </Card>

            <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5">
              <StatCard
                label="Jumlah emiten"
                value={detail.summary.ticker_count}
                sub="Emiten yang tercatat"
                icon="ph:buildings-duotone"
                tone="primary"
              />
              <StatCard
                label="Porsi terbesar"
                value={fmtPct(detail.summary.max_pct)}
                sub="Satu emiten"
                icon="ph:chart-pie-slice-duotone"
              />
              <StatCard
                label="Saham pengendali"
                value={detail.summary.controlling_count}
                sub="Emiten dengan status pengendali"
                icon="ph:crown-duotone"
                tone={detail.summary.controlling_count > 0 ? "up" : "neutral"}
              />
              <StatCard
                label="Substantial >5%"
                value={detail.summary.substantial_count}
                sub="Emiten dengan porsi >5%"
                icon="ph:stack-duotone"
              />
            </div>

            <Card className="overflow-hidden">
              <div className="p-4 sm:p-5 border-b border-[var(--md-sys-color-outline-variant)]/60">
                <SectionTitle
                  icon="ph:briefcase-duotone"
                  title="Portofolio tercatat"
                  subtitle="Snapshot saat ini · bukan portofolio lengkap"
                  action={<Badge>{detail.holdings.length} baris</Badge>}
                />
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[11px]">
                  <thead className="bg-[var(--md-sys-color-surface-container-high)]/70 text-[9px] font-mono uppercase tracking-wider text-[var(--md-sys-color-on-surface-variant)]">
                    <tr>
                      <th className="px-4 py-2.5 font-bold">Emiten</th>
                      <th className="px-4 py-2.5 font-bold">Sektor</th>
                      <th className="px-4 py-2.5 font-bold text-right">Porsi</th>
                      <th className="px-4 py-2.5 font-bold">Kategori</th>
                      <th className="px-4 py-2.5 font-bold text-right">Harga</th>
                      <th className="px-4 py-2.5 font-bold text-right">MTD</th>
                      <th className="px-4 py-2.5 font-bold">KSEI</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--md-sys-color-outline-variant)]/40">
                    {detail.holdings.map((holding) => (
                      <tr
                        key={holding.ticker}
                        className="hover:bg-[var(--md-sys-color-surface-container-high)]/40"
                      >
                        <td className="px-4 py-2.5">
                          <div className="font-mono font-bold text-[var(--md-sys-color-primary)]">
                            {holding.ticker}
                          </div>
                          <div className="text-[10px] text-[var(--md-sys-color-on-surface-variant)] max-w-[220px] line-clamp-1">
                            {holding.name}
                          </div>
                        </td>
                        <td className="px-4 py-2.5 text-[10px] text-[var(--md-sys-color-on-surface-variant)]">
                          {holding.sector}
                        </td>
                        <td className="px-4 py-2.5 text-right font-mono font-bold">
                          {fmtPct(holding.pct, 3)}
                        </td>
                        <td className="px-4 py-2.5">
                          <Badge tone={holding.category === "controlling" ? "warning" : "neutral"}>
                            {categoryLabel(holding.category)}
                          </Badge>
                        </td>
                        <td className="px-4 py-2.5 text-right font-mono">
                          {fmtRupiah(holding.price?.close)}
                        </td>
                        <td
                          className={`px-4 py-2.5 text-right font-mono font-bold ${
                            toneFor(holding.price?.mtd_pct) === "up"
                              ? "text-emerald-600 dark:text-emerald-400"
                              : toneFor(holding.price?.mtd_pct) === "down"
                                ? "text-rose-600 dark:text-rose-400"
                                : ""
                          }`}
                        >
                          {fmtSignedPct(holding.price?.mtd_pct)}
                        </td>
                        <td className="px-4 py-2.5 text-[9px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                          {holding.monthly?.period_label ?? "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="p-4 border-t border-[var(--md-sys-color-outline-variant)]/60">
                <div className="flex flex-wrap items-center gap-2 text-[9px] font-mono text-[var(--md-sys-color-on-surface-variant)]">
                  <span>Harga per {fmtDate(detail.holdings[0]?.price?.date)}</span>
                  <span className="opacity-40">•</span>
                  <span>Porsi adalah persentase saham emiten, bukan bobot portofolio</span>
                </div>
              </div>
            </Card>

            <Card className="p-4 sm:p-5">
              <SectionTitle
                icon="ph:database-duotone"
                title="Kualitas data"
                subtitle="Batas interpretasi snapshot investor"
              />
              <div className="mt-3 space-y-2.5">
                <DataNote tone="warning">
                  <ul className="list-disc pl-4 space-y-1">
                    {detail.data_quality.notes.map((note) => (
                      <li key={note}>{note}</li>
                    ))}
                  </ul>
                </DataNote>
                <div className="grid grid-cols-2 gap-2 text-[10px] font-mono">
                  <QualityRow label="Snapshot pemegang saham" ok />
                  <QualityRow label="Periodized holdings" ok={detail.data_quality.periodized_holdings} />
                  <QualityRow label="Transaksi T5" ok={detail.data_quality.t5_transactions} />
                  <QualityRow label="G/L portofolio" ok={detail.data_quality.gl} />
                </div>
              </div>
            </Card>
          </>
        ) : !isLoading && !error ? (
          <EmptyState
            icon="ph:user-circle-duotone"
            title="Pilih investor"
            description="Ketik nama investor di panel kiri atau pilih salah satu hasil untuk melihat portofolio tercatat."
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

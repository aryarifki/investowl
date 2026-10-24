import ExplorerDashboard from "@/components/explorer/ExplorerDashboard";

export default function ExplorerPage() {
  return (
    <main className="min-h-screen bg-[var(--md-sys-color-surface)] text-[var(--md-sys-color-on-surface)] p-4 md:p-6 transition-colors duration-300 pb-24">
      <ExplorerDashboard />
    </main>
  );
}

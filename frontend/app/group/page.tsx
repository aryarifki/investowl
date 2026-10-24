import GroupDashboard from "@/components/group/GroupDashboard";

export default function GroupPage() {
  return (
    <main className="min-h-screen bg-[var(--md-sys-color-surface)] text-[var(--md-sys-color-on-surface)] p-4 md:p-6 transition-colors duration-300 pb-24">
      <GroupDashboard />
    </main>
  );
}

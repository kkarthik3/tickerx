import { useLocation } from "react-router-dom";
import { NAV } from "../../app/nav";
import { useModules } from "../../app/modules";
import { Badge, Card, PageHeader } from "../../components/ui";

// Shown for navigation entries whose module is not integrated yet. It deliberately does not
// imitate the feature: it states which phase delivers it and which original apps it comes from.
export default function PlannedPage() {
  const { pathname } = useLocation();
  const modules = useModules();
  const item = NAV.flatMap((g) => g.items).find((i) => i.path === pathname);
  const mod = item ? modules[item.module] : undefined;
  return (
    <>
      <PageHeader title={item?.label ?? "Not found"} />
      <Card>
        {item ? (
          <>
            <p><Badge tone="neutral">Not yet integrated</Badge> This capability arrives in <b>Phase {mod?.phase ?? "?"}</b> ({mod?.title ?? item.module}).</p>
            <p className="muted">Consolidated from: {item.sources.join(", ") || "platform core"}. Until then, the original application remains available as the reference implementation.</p>
          </>
        ) : (
          <p>No page lives at this address.</p>
        )}
      </Card>
    </>
  );
}

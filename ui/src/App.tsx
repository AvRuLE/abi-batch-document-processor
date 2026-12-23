import { useRef, useState, useSyncExternalStore, type KeyboardEvent } from "react";
import { Claims, Inspector, type InspectionTarget } from "./features/claims";
import { SystemStatus } from "./features/health/SystemStatus";
import { Submission } from "./features/submission";

const tabs = [
  { id: "claims", label: "Claims" },
  { id: "submission", label: "Submit batch" },
  { id: "status", label: "System status" },
] as const;

type Tab = (typeof tabs)[number]["id"];

const sidebarQuery = window.matchMedia("(min-width: 56rem)");

function subscribeToSidebarLayout(onChange: () => void) {
  sidebarQuery.addEventListener("change", onChange);
  return () => sidebarQuery.removeEventListener("change", onChange);
}

function sidebarIsVertical() {
  return sidebarQuery.matches;
}

export function App() {
  const [tab, setTab] = useState<Tab>("claims");
  const [refreshKey, setRefreshKey] = useState(0);
  const [inspection, setInspection] = useState<InspectionTarget>();
  const tabButtons = useRef<Partial<Record<Tab, HTMLButtonElement>>>({});
  const vertical = useSyncExternalStore(subscribeToSidebarLayout, sidebarIsVertical);

  function activateTab(id: Tab) {
    setTab(id);
    tabButtons.current[id]?.focus();
  }

  function navigateTabs(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const forward = vertical ? "ArrowDown" : "ArrowRight";
    const back = vertical ? "ArrowUp" : "ArrowLeft";
    let next: number;
    switch (event.key) {
      case forward: next = (index + 1) % tabs.length; break;
      case back: next = (index + tabs.length - 1) % tabs.length; break;
      case "Home": next = 0; break;
      case "End": next = tabs.length - 1; break;
      default: return;
    }

    event.preventDefault();
    activateTab(tabs[next].id);
  }

  function viewBatch(batchId: string) {
    setInspection({ kind: "batch", batchId });
  }

  return (
    <div className="workspace">
      <header className="workspace-sidebar">
        <div className="workspace-brand">
          <span className="workspace-mark" aria-hidden="true"><span /></span>
          <div className="workspace-brand-name">
            <strong>ABI Claims</strong>
            <span>Batch document processor</span>
          </div>
        </div>

        <div className="workspace-tabs" role="tablist" aria-label="Claims workspace"
          aria-orientation={vertical ? "vertical" : "horizontal"}>
          {tabs.map(({ id, label }, index) => (
            <button key={id} id={`tab-${id}`} className="workspace-tab" type="button" role="tab"
              ref={(element) => { if (element) tabButtons.current[id] = element; }}
              aria-selected={tab === id} aria-controls={`panel-${id}`} tabIndex={tab === id ? 0 : -1}
              onClick={() => setTab(id)} onKeyDown={(event) => navigateTabs(event, index)}>
              <span className={`workspace-icon workspace-icon--${id}`} aria-hidden="true" />
              {label}
            </button>
          ))}
        </div>
      </header>

      <main className="workspace-main">
        <div id="panel-claims" role="tabpanel" aria-labelledby="tab-claims" tabIndex={0} hidden={tab !== "claims"}>
          <Claims
            refreshKey={refreshKey}
            onSubmitBatch={() => activateTab("submission")}
            onInspect={(claim) => setInspection({ kind: "claim", claim })}
            onViewBatch={viewBatch}
          />
        </div>
        <div id="panel-submission" role="tabpanel" aria-labelledby="tab-submission" tabIndex={0} hidden={tab !== "submission"}>
          <h1 className="workspace-sr-only">Batch submission</h1>
          <Submission
            onSubmitted={() => setRefreshKey((key) => key + 1)}
            onViewExisting={(providerCode, externalClaimId) => setInspection({ kind: "existing", providerCode, externalClaimId })}
            onViewBatch={viewBatch}
          />
        </div>
        <div id="panel-status" role="tabpanel" aria-labelledby="tab-status" tabIndex={0} hidden={tab !== "status"}>
          {tab === "status" && <SystemStatus />}
        </div>
      </main>

      {inspection && <Inspector target={inspection} onClose={() => setInspection(undefined)} />}
    </div>
  );
}

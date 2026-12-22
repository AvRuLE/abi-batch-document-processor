import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { checkHealth, checks, type HealthResult } from "./health";
import "./style.css";

const statusNames = { healthy: "Operational", unavailable: "Unavailable", error: "Check failed" };

function App() {
  const [attempt, setAttempt] = useState(0);
  const [snapshot, setSnapshot] = useState<{ results: HealthResult[]; time: Date }>();
  const [pending, setPending] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 5000);
    let active = true;
    Promise.all(checks.map(({ id }) => checkHealth(id, controller.signal))).then((results) => {
      if (!active) return;
      window.clearTimeout(timeout);
      setSnapshot({ results, time: new Date() });
      setPending(false);
    });

    return () => {
      active = false;
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [attempt]);

  function refresh() {
    setPending(true);
    setAttempt((previous) => previous + 1);
  }

  return (
    <>
      <header className="topbar">
        <div className="brand"><span className="brand-mark" aria-hidden="true">A</span>ABI Batch Document Processor</div>
      </header>
      <main>
        <div className="page-heading">
          <div>
            <h1>System status</h1>
            <p>Monitor API availability and database readiness.</p>
          </div>
          <button type="button" onClick={refresh} disabled={pending}>
            {pending ? "Checking…" : "Refresh checks"}
          </button>
        </div>
        <section aria-label="Health checks" aria-live="polite" aria-busy={pending}>
          {checks.map(({ id, name, description }, index) => {
            const result = snapshot?.results[index];
            return (
              <article key={id} aria-labelledby={id}>
                <div className="check-heading">
                  <h2 id={id}>{name}</h2>
                  <span className={`status ${result?.state ?? "pending"}`}>
                    <span className="status-dot" aria-hidden="true" />
                    {result ? statusNames[result.state] : "Checking"}
                  </span>
                </div>
                <p>{description}</p>
                {result && result.state !== "healthy" && <p className="detail">{result.detail}</p>}
              </article>
            );
          })}
          {snapshot && (
            <p className="timestamp">
              Last checked <time dateTime={snapshot.time.toISOString()}>{snapshot.time.toLocaleTimeString()}</time>
            </p>
          )}
        </section>
      </main>
    </>
  );
}

createRoot(document.getElementById("root")!).render(<App />);

import { useEffect, useState } from "react";
import { checkHealth, checks, type HealthResult } from "../../health";
import "./system-status.css";

const statusNames = { healthy: "Operational", unavailable: "Unavailable", error: "Check failed" };

export function SystemStatus() {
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
    <div className="system-status">
      <div className="system-heading">
        <div>
          <h1>System status</h1>
          <p>Monitor API availability and database readiness.</p>
        </div>
        <button type="button" onClick={refresh} disabled={pending}>
          {pending ? "Checking…" : "Refresh checks"}
        </button>
      </div>
      <section aria-label="Health checks" aria-live="polite" aria-busy={pending}>
        <div className="system-checks">
          {checks.map(({ id, name, description }, index) => {
            const result = snapshot?.results[index];
            return (
              <article key={id} aria-labelledby={`health-${id}`} className="system-check">
                <div className="system-check-heading">
                  <h2 id={`health-${id}`}>{name}</h2>
                  <span className={`system-state system-state--${result?.state ?? "pending"}`}>
                    {result ? statusNames[result.state] : "Checking"}
                  </span>
                </div>
                <p>{description}</p>
                {result && result.state !== "healthy" && <p className="system-detail">{result.detail}</p>}
              </article>
            );
          })}
        </div>
        {snapshot && (
          <p className="system-timestamp">
            Last checked <time dateTime={snapshot.time.toISOString()}>{snapshot.time.toLocaleTimeString()}</time>
          </p>
        )}
      </section>
    </div>
  );
}

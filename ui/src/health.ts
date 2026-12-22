export type HealthResult =
  | { state: "healthy" }
  | { state: "unavailable"; detail: string }
  | { state: "error"; detail: string };

export const checks = [
  { id: "live", name: "API", description: "Checks whether the application server is responding." },
  { id: "ready", name: "Database", description: "Checks whether the application can reach PostgreSQL." },
] as const;

export type CheckId = (typeof checks)[number]["id"];

export async function checkHealth(
  id: CheckId,
  signal: AbortSignal,
  baseUrl = import.meta.env.VITE_API_BASE_URL ?? "",
): Promise<HealthResult> {
  const url = `${baseUrl.trim().replace(/\/+$/, "")}/api/v1/health/${id}`;
  try {
    const response = await fetch(url, { signal, cache: "no-store" });
    if (response.status === 503 && id === "ready") {
      return { state: "unavailable", detail: "The readiness check returned HTTP 503." };
    }
    if (!response.ok) {
      return { state: "error", detail: `The health check returned HTTP ${response.status}.` };
    }
    const body: unknown = await response.json().catch(() => null);
    if (typeof body === "object" && body !== null && "status" in body && body.status === "ok") {
      return { state: "healthy" };
    }
    return { state: "error", detail: "The health check returned an unexpected response." };
  } catch {
    return {
      state: "error",
      detail: signal.aborted ? "The health check timed out or was canceled." : "Could not connect to the API.",
    };
  }
}

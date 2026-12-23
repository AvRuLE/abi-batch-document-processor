import { useEffect, useState } from "react";
import { ApiError, ApiProtocolError } from "../../api";

type Loader<T> = (signal: AbortSignal) => Promise<T>;
type Result<T> = { state: "ready"; data: T } | { state: "error"; error: unknown };
type ReadState<T> = Result<T> | { state: "idle" } | { state: "loading" };
const readTimeoutMs = 30_000;

export function startRead<T>(load: Loader<T>, settle: (result: Result<T>) => void) {
  const controller = new AbortController();
  const timeout = setTimeout(() => {
    settle({ state: "error", error: new Error("The request timed out.") });
    controller.abort();
  }, readTimeoutMs);

  void load(controller.signal).then(
    (data) => {
      if (!controller.signal.aborted) settle({ state: "ready", data });
    },
    (error: unknown) => {
      if (!controller.signal.aborted) settle({ state: "error", error });
    },
  ).finally(() => clearTimeout(timeout));

  return () => {
    clearTimeout(timeout);
    controller.abort();
  };
}

export function useClaimRead<T>(load: Loader<T> | null) {
  const [attempt, setAttempt] = useState(0);
  const [snapshot, setSnapshot] = useState<{ load: Loader<T>; attempt: number; result: Result<T> }>();
  useEffect(() => {
    if (load) return startRead(load, (result) => setSnapshot({ load, attempt, result }));
  }, [load, attempt]);

  const result: ReadState<T> = !load
    ? { state: "idle" }
    : snapshot?.load === load && snapshot.attempt === attempt
      ? snapshot.result
      : { state: "loading" };

  return { result, retry: () => setAttempt((number) => number + 1) };
}

export function describeReadError(error: unknown): string {
  if (error instanceof ApiError) {
    return [error.message, ...error.errors.map((issue) => issue.message)].join(" ");
  }
  if (error instanceof ApiProtocolError) return error.message;
  if (error instanceof Error && error.message === "The request timed out.") return error.message;
  return "Check your connection and try again.";
}

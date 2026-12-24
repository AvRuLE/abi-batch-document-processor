import { afterEach, describe, expect, it, vi } from "vitest";
import { startRead } from "./read";

afterEach(() => vi.useRealTimers());

function deferredRead() {
  let resolve!: (value: string) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<string>((onResolve, onReject) => {
    resolve = onResolve;
    reject = onReject;
  });
  return { promise, resolve, reject };
}

describe("claim reads", () => {
  it("keeps the latest result when a canceled request resolves late", async () => {
    // Given two reads that can complete out of order
    const older = deferredRead();
    const newer = deferredRead();
    const loadOlder = vi.fn((_signal: AbortSignal) => older.promise);
    const settle = vi.fn();

    // When the canceled request finishes after its replacement
    const cancelOlder = startRead(loadOlder, settle);
    cancelOlder();
    startRead(() => newer.promise, settle);
    newer.resolve("current");
    await newer.promise;
    older.resolve("stale");
    await older.promise;

    // Then only the replacement reaches the caller
    expect(loadOlder.mock.calls[0][0].aborted).toBe(true);
    expect(settle.mock.calls).toEqual([[{ state: "ready", data: "current" }]]);
  });

  it("keeps the inspection closed when a canceled request fails", async () => {
    // Given an open inspection with a pending read
    const pending = deferredRead();
    const settle = vi.fn();
    const close = startRead(() => pending.promise, settle);

    // When the inspection closes and the request later fails
    close();
    pending.reject(new Error("obsolete"));
    await pending.promise.catch(() => undefined);

    // Then the obsolete result is ignored
    expect(settle).not.toHaveBeenCalled();
  });

  it("reports the failure and accepts the retried result", async () => {
    // Given a failed request
    const error = new Error("unavailable");
    const failed = Promise.reject(error);
    const settle = vi.fn();

    // When the failed read settles
    startRead(() => failed, settle);
    await failed.catch(() => undefined);

    // Then the caller receives the error
    expect(settle).toHaveBeenLastCalledWith({ state: "error", error });

    // When a fresh read succeeds
    const retried = Promise.resolve("current");
    startRead(() => retried, settle);
    await retried;

    // Then the caller receives the new result
    expect(settle).toHaveBeenLastCalledWith({ state: "ready", data: "current" });
  });

  it("reports one timeout when an aborted request resolves late", async () => {
    // Given a pending read under fake timers
    vi.useFakeTimers();
    const pending = deferredRead();
    const load = vi.fn((_signal: AbortSignal) => pending.promise);
    const settle = vi.fn();
    startRead(load, settle);

    // When the read reaches its timeout
    await vi.advanceTimersByTimeAsync(30_000);

    // Then the request is aborted and the timeout is reported
    expect(load.mock.calls[0][0].aborted).toBe(true);
    expect(settle).toHaveBeenCalledWith({ state: "error", error: new Error("The request timed out.") });

    // When the aborted request returns
    pending.resolve("late");
    await pending.promise;

    // Then no second result is reported
    expect(settle).toHaveBeenCalledOnce();
  });
});

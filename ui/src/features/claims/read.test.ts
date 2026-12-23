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
  it("ignores an older response even when its loader resolves after cancellation", async () => {
    const older = deferredRead();
    const newer = deferredRead();
    const loadOlder = vi.fn((_signal: AbortSignal) => older.promise);
    const settle = vi.fn();

    const cancelOlder = startRead(loadOlder, settle);
    cancelOlder();
    startRead(() => newer.promise, settle);
    newer.resolve("current");
    await newer.promise;
    older.resolve("stale");
    await older.promise;

    expect(loadOlder.mock.calls[0][0].aborted).toBe(true);
    expect(settle.mock.calls).toEqual([[{ state: "ready", data: "current" }]]);
  });

  it("ignores a rejection after the inspection closes", async () => {
    const pending = deferredRead();
    const settle = vi.fn();
    const close = startRead(() => pending.promise, settle);
    close();
    pending.reject(new Error("obsolete"));
    await pending.promise.catch(() => undefined);
    expect(settle).not.toHaveBeenCalled();
  });

  it("surfaces read failures and permits a fresh request", async () => {
    const error = new Error("unavailable");
    const failed = Promise.reject(error);
    const settle = vi.fn();
    startRead(() => failed, settle);
    await failed.catch(() => undefined);
    expect(settle).toHaveBeenLastCalledWith({ state: "error", error });

    const retried = Promise.resolve("current");
    startRead(() => retried, settle);
    await retried;
    expect(settle).toHaveBeenLastCalledWith({ state: "ready", data: "current" });
  });

  it("aborts a timed-out request and reports only the timeout", async () => {
    vi.useFakeTimers();
    const pending = deferredRead();
    const load = vi.fn((_signal: AbortSignal) => pending.promise);
    const settle = vi.fn();
    startRead(load, settle);
    await vi.advanceTimersByTimeAsync(30_000);
    expect(load.mock.calls[0][0].aborted).toBe(true);
    expect(settle).toHaveBeenCalledWith({ state: "error", error: new Error("The request timed out.") });

    pending.resolve("late");
    await pending.promise;
    expect(settle).toHaveBeenCalledOnce();
  });
});

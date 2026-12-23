import { getSystemErrorMap } from "node:util";
import { createLogger } from "vite";
import { afterEach, describe, expect, it, vi } from "vitest";
import { redactProxyErrors } from "../../vite.config";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Vite API proxy error logging", () => {
  it("omits request data from paths, query strings, and error stacks", () => {
    const output = vi.spyOn(console, "error").mockImplementation(() => {});
    const logger = createLogger("error", { allowClearScreen: false });
    const connectionRefused = [...getSystemErrorMap()].find(([, [code]]) => code === "ECONNREFUSED");
    const error = Object.assign(new Error("sample stack detail"), { errno: connectionRefused?.[0] });
    redactProxyErrors(logger);

    logger.error(
      `\u001b[31mhttp proxy error: /api/v1/claims/sample-claim/document?policy_number=sample-policy\u001b[39m\n${error.stack}`,
      { error },
    );

    expect(output).toHaveBeenCalledExactlyOnceWith("API proxy request failed (ECONNREFUSED)");
    expect(logger.hasErrorLogged(error)).toBe(true);
  });

  it("logs a generic proxy failure when the error has no system code", () => {
    const output = vi.spyOn(console, "error").mockImplementation(() => {});
    const logger = createLogger("error", { allowClearScreen: false });
    redactProxyErrors(logger);

    logger.error("http proxy error: /api/v1/claims?external_claim_id=sample-claim", {
      error: new Error("sample claim details"),
    });

    expect(output).toHaveBeenCalledExactlyOnceWith("API proxy request failed");
  });

  it("keeps other Vite errors and the configured log level", () => {
    const output = vi.spyOn(console, "error").mockImplementation(() => {});
    const logger = createLogger("error", { allowClearScreen: false });
    redactProxyErrors(logger);
    logger.error("Failed to load dashboard module");

    const silentLogger = createLogger("silent", { allowClearScreen: false });
    redactProxyErrors(silentLogger);
    silentLogger.error("http proxy error: /api/v1/claims?external_claim_id=sample-claim");

    expect(output).toHaveBeenCalledExactlyOnceWith("Failed to load dashboard module");
  });
});

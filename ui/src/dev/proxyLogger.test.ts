import { getSystemErrorMap } from "node:util";
import { createLogger } from "vite";
import { afterEach, describe, expect, it, vi } from "vitest";
import { redactProxyErrors } from "../../vite.config";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Vite API proxy error logging", () => {
  it("redacts request data from a proxy error and retains its system code", () => {
    // Given an error logger with proxy redaction enabled
    const output = vi.spyOn(console, "error").mockImplementation(() => {});
    const logger = createLogger("error", { allowClearScreen: false });
    const connectionRefused = [...getSystemErrorMap()].find(([, [code]]) => code === "ECONNREFUSED");
    const error = Object.assign(new Error("sample stack detail"), { errno: connectionRefused?.[0] });
    redactProxyErrors(logger);

    // When a proxy connection error includes request data
    logger.error(
      `\u001b[31mhttp proxy error: /api/v1/claims/sample-claim/document?policy_number=sample-policy\u001b[39m\n${error.stack}`,
      { error },
    );

    // Then only the system code is logged and the error is tracked
    expect(output).toHaveBeenCalledExactlyOnceWith("API proxy request failed (ECONNREFUSED)");
    expect(logger.hasErrorLogged(error)).toBe(true);
  });

  it("logs a generic proxy failure when the error has no system code", () => {
    // Given an error logger with proxy redaction enabled
    const output = vi.spyOn(console, "error").mockImplementation(() => {});
    const logger = createLogger("error", { allowClearScreen: false });
    redactProxyErrors(logger);

    // When a proxy error has no system code
    logger.error("http proxy error: /api/v1/claims?external_claim_id=sample-claim", {
      error: new Error("sample claim details"),
    });

    // Then only the generic message is logged
    expect(output).toHaveBeenCalledExactlyOnceWith("API proxy request failed");
  });

  it("preserves ordinary Vite errors and respects silent logging", () => {
    // Given error and silent loggers with proxy redaction enabled
    const output = vi.spyOn(console, "error").mockImplementation(() => {});
    const logger = createLogger("error", { allowClearScreen: false });
    redactProxyErrors(logger);
    const silentLogger = createLogger("silent", { allowClearScreen: false });
    redactProxyErrors(silentLogger);

    // When the loggers receive module and proxy errors
    logger.error("Failed to load dashboard module");
    silentLogger.error("http proxy error: /api/v1/claims?external_claim_id=sample-claim");

    // Then only the module error is logged
    expect(output).toHaveBeenCalledExactlyOnceWith("Failed to load dashboard module");
  });
});

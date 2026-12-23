import { getSystemErrorMap, stripVTControlCharacters } from "node:util";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv, type Logger } from "vite";

export function redactProxyErrors(logger: Logger): void {
  const logError = logger.error.bind(logger);

  logger.error = (message, options) => {
    // Vite includes the raw request URL and may color the prefix.
    if (!stripVTControlCharacters(message).startsWith("http proxy error:")) {
      logError(message, options);
      return;
    }

    const errno = (options?.error as NodeJS.ErrnoException | undefined)?.errno;
    const code = errno === undefined ? undefined : getSystemErrorMap().get(errno)?.[0];
    logError(code ? `API proxy request failed (${code})` : "API proxy request failed", options);
  };
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  return {
    plugins: [
      react(),
      {
        name: "redact-api-proxy-errors",
        configureServer(server) {
          redactProxyErrors(server.config.logger);
        },
      },
    ],
    server: {
      proxy: {
        "/api": env.API_PROXY_TARGET || "http://127.0.0.1:8000",
      },
    },
  };
});

/**
 * NexusBI Runtime Web Gateway
 *
 * Bridges the Next.js standalone production server and the local FastAPI/DuckDB backend.
 * Supports:
 *   - Desktop loopback mode (127.0.0.1 on dynamic free ports)
 *   - Windows Server LAN mode (0.0.0.0 on configured primary port e.g. 3000 + optional port 80)
 */

import http from "node:http";
import path from "node:path";
import { spawn } from "node:child_process";

const UI_PORT = parseInt(process.env.PORT || "18000", 10);
const SECONDARY_PORT = parseInt(process.env.SECONDARY_PORT || "0", 10);
const NEXT_PORT = parseInt(process.env.NEXT_INTERNAL_PORT || "18001", 10);
const HOSTNAME = process.env.HOSTNAME || "127.0.0.1";
const BACKEND_URL = new URL(process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:18080");
const STANDALONE_DIR = path.resolve(process.env.STANDALONE_DIR || process.cwd());
const GATEWAY_CONTROL_TOKEN = process.env.GATEWAY_CONTROL_TOKEN || "";
const SERVER_JS = path.join(STANDALONE_DIR, "server.js");

const nextChild = spawn(process.execPath, [SERVER_JS], {
  cwd: STANDALONE_DIR,
  env: {
    ...process.env,
    NODE_ENV: "production",
    HOSTNAME: "127.0.0.1",
    PORT: String(NEXT_PORT),
  },
  stdio: ["ignore", "pipe", "pipe"],
  windowsHide: true,
});

nextChild.stdout.on("data", (chunk) => process.stdout.write(`[next] ${chunk}`));
nextChild.stderr.on("data", (chunk) => process.stderr.write(`[next] ${chunk}`));

let shuttingDown = false;
let activeSecondaryPort = 0;

nextChild.on("exit", (code, signal) => {
  if (!shuttingDown) {
    console.error(`[gateway] Next.js standalone exited unexpectedly (code=${code}, signal=${signal})`);
    process.exit(code || 1);
  }
});

function normalizeClientIp(remoteAddr) {
  const raw = String(remoteAddr || "").trim();
  if (!raw) return "127.0.0.1";
  if (raw.startsWith("::ffff:")) {
    return raw.slice(7);
  }
  return raw;
}

function proxyRequest(req, res, targetHost, targetPort) {
  const headers = { ...req.headers };
  const clientIp = normalizeClientIp(req.socket?.remoteAddress);
  headers["x-forwarded-for"] = clientIp;
  headers["x-real-ip"] = clientIp;
  headers["x-forwarded-host"] = req.headers.host || `${HOSTNAME}:${UI_PORT}`;
  headers["x-forwarded-proto"] = "http";
  headers["host"] = `${targetHost}:${targetPort}`;

  const proxyReq = http.request(
    {
      hostname: targetHost,
      port: targetPort,
      path: req.url,
      method: req.method,
      headers,
    },
    (proxyRes) => {
      res.writeHead(proxyRes.statusCode || 502, proxyRes.headers);
      proxyRes.pipe(res, { end: true });
    }
  );
  proxyReq.setTimeout(600_000);

  proxyReq.on("error", (err) => {
    if (!res.headersSent) {
      res.writeHead(502, { "Content-Type": "application/json; charset=utf-8" });
      res.end(JSON.stringify({ detail: `Upstream service unavailable: ${err.message}` }));
    } else {
      res.end();
    }
  });

  req.pipe(proxyReq, { end: true });
}

function handleRequest(req, res) {
  const urlPath = req.url || "/";
  if (urlPath === "/__gateway/health") {
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(
      JSON.stringify({
        status: "ok",
        listen_host: HOSTNAME,
        ui_port: UI_PORT,
        secondary_port: activeSecondaryPort,
        next_port: NEXT_PORT,
      })
    );
    return;
  }

  if (urlPath === "/__gateway/shutdown" && req.method === "POST") {
    const provided = String(req.headers["x-gateway-token"] || "");
    if (!GATEWAY_CONTROL_TOKEN || provided !== GATEWAY_CONTROL_TOKEN) {
      res.writeHead(403, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ detail: "Forbidden" }));
      return;
    }
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ status: "shutting_down" }));
    setTimeout(shutdown, 80);
    return;
  }

  if (urlPath.startsWith("/api/") || urlPath === "/api" || urlPath === "/health") {
    proxyRequest(req, res, BACKEND_URL.hostname, parseInt(BACKEND_URL.port || "80", 10));
    return;
  }

  proxyRequest(req, res, "127.0.0.1", NEXT_PORT);
}

const server = http.createServer(handleRequest);
server.requestTimeout = 600_000;
server.headersTimeout = 60_000;

let secondaryServer = null;

server.on("error", (err) => {
  console.error(`[gateway] Fatal error binding primary port ${HOSTNAME}:${UI_PORT}: ${err.message}`);
  process.exit(1);
});

server.listen(UI_PORT, HOSTNAME, () => {
  console.log(
    `[gateway] NexusBI Web Gateway listening on http://${HOSTNAME}:${UI_PORT} (next=${NEXT_PORT}, backend=${BACKEND_URL.origin})`
  );

  if (SECONDARY_PORT > 0 && SECONDARY_PORT !== UI_PORT) {
    secondaryServer = http.createServer(handleRequest);
    secondaryServer.requestTimeout = 600_000;
    secondaryServer.headersTimeout = 60_000;
    secondaryServer.on("error", (err) => {
      console.warn(
        `[gateway] Optional secondary port ${HOSTNAME}:${SECONDARY_PORT} unavailable (${err.code || err.message}); primary port ${UI_PORT} remains active.`
      );
      activeSecondaryPort = 0;
      secondaryServer = null;
    });
    secondaryServer.listen(SECONDARY_PORT, HOSTNAME, () => {
      activeSecondaryPort = SECONDARY_PORT;
      console.log(
        `[gateway] Secondary listener active on http://${HOSTNAME}:${SECONDARY_PORT}`
      );
    });
  }
});

function shutdown() {
  if (shuttingDown) return;
  shuttingDown = true;
  let pending = 1 + (secondaryServer ? 1 : 0);
  const finishOne = () => {
    pending -= 1;
    if (pending <= 0) {
      try {
        nextChild.kill("SIGTERM");
      } catch {
        // ignore
      }
      process.exit(0);
    }
  };
  try {
    server.close(finishOne);
  } catch {
    finishOne();
  }
  if (secondaryServer) {
    try {
      secondaryServer.close(finishOne);
    } catch {
      finishOne();
    }
  }
  setTimeout(() => {
    try {
      nextChild.kill("SIGKILL");
    } catch {
      // ignore
    }
    process.exit(0);
  }, 4000).unref();
}

process.on("SIGINT", shutdown);
process.on("SIGTERM", shutdown);

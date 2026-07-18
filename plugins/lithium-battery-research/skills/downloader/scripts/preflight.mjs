#!/usr/bin/env node

import { spawnSync } from "node:child_process";
import { healthCheck } from "./lib/cdp-utils.mjs";

function pythonVersion() {
  const result = spawnSync("python3", ["--version"], { encoding: "utf8" });
  return result.status === 0 ? (result.stdout || result.stderr).trim() : "";
}

async function main() {
  const proxyIndex = process.argv.indexOf("--proxy");
  const proxy = proxyIndex >= 0 ? process.argv[proxyIndex + 1] : "http://127.0.0.1:3456";
  const manualGate = process.argv.includes("--experimental-cdp");
  const nodeMajor = Number(process.versions.node.split(".")[0]);
  let proxyReady = false;
  let proxyError = "";
  if (manualGate) {
    try {
      await healthCheck(proxy, 3000);
      proxyReady = true;
    } catch (error) {
      proxyError = String(error.message || error).split("\n")[0];
    }
  }
  const result = {
    node: { ok: nodeMajor >= 22, version: process.version },
    python: { ok: Boolean(pythonVersion()), version: pythonVersion() },
    external_cdp_backend: {
      experimental: true,
      authoritative_source_confirmed: false,
      fixed_commit: null,
      license: null,
      installation_instructions: null,
      manual_gate_confirmed: manualGate,
      proxy_ready: proxyReady,
      proxy,
      error: proxyError || null,
    },
  };
  console.log(JSON.stringify(result, null, 2));
  if (!result.node.ok || !result.python.ok || !manualGate || !proxyReady) {
    process.exitCode = 2;
  }
}

main().catch((error) => {
  console.error(error.stack || String(error));
  process.exit(2);
});

#!/usr/bin/env node

import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { healthCheck } from "./lib/cdp-utils.mjs";

export function webAccessCandidates(env = process.env, home = os.homedir()) {
  const roots = [
    env.WEB_ACCESS_MAIN,
    env.CODEX_HOME ? path.join(env.CODEX_HOME, "skills", "web-access-main") : "",
    path.join(home, ".codex", "skills", "web-access-main"),
    path.join(home, ".agents", "skills", "web-access-main"),
    path.join(home, ".claude", "skills", "web-access-main"),
  ].filter(Boolean);
  return [...new Set(roots)].map((root) => path.join(root, "scripts", "check-deps.mjs"));
}

export function findWebAccessMain(options = {}) {
  return webAccessCandidates(options.env, options.home).find((candidate) => fs.existsSync(candidate)) || "";
}

function pythonVersion() {
  const result = spawnSync("python3", ["--version"], { encoding: "utf8" });
  return result.status === 0 ? (result.stdout || result.stderr).trim() : "";
}

async function main() {
  const proxyIndex = process.argv.indexOf("--proxy");
  const proxy = proxyIndex >= 0 ? process.argv[proxyIndex + 1] : "http://127.0.0.1:3456";
  const nodeMajor = Number(process.versions.node.split(".")[0]);
  const checkDeps = findWebAccessMain();
  let proxyReady = false;
  let proxyError = "";
  try {
    await healthCheck(proxy, 3000);
    proxyReady = true;
  } catch (error) {
    proxyError = String(error.message || error).split("\n")[0];
  }
  const result = {
    node: { ok: nodeMajor >= 22, version: process.version },
    python: { ok: Boolean(pythonVersion()), version: pythonVersion() },
    web_access_main: {
      ok: Boolean(checkDeps),
      check_deps: checkDeps || null,
      message: checkDeps
        ? "external dependency found"
        : "web-access-main is not bundled; provide it from its confirmed source and set WEB_ACCESS_MAIN",
    },
    cdp_proxy: { ok: proxyReady, url: proxy, error: proxyError || null },
  };
  console.log(JSON.stringify(result, null, 2));
  if (!result.node.ok || !result.python.ok || !result.web_access_main.ok || !result.cdp_proxy.ok) {
    process.exitCode = 2;
  }
}

if (import.meta.url === `file://${process.argv[1]}`) {
  main().catch((error) => {
    console.error(error.stack || String(error));
    process.exit(2);
  });
}

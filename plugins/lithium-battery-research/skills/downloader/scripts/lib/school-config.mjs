import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export const DEFAULT_DISCOVERY_URL = "https://www.webofscience.com/wos/woscc/basic-search";

export function configPathFromEnv(env = process.env) {
  const dir = env.LIT_DL_CONFIG_DIR || path.join(os.homedir(), ".config", "lit-dl");
  return path.join(dir, "access.json");
}

export function loadAccessConfig(env = process.env) {
  const file = configPathFromEnv(env);
  if (!fs.existsSync(file)) return null;
  try {
    const config = JSON.parse(fs.readFileSync(file, "utf8"));
    if (!config?.access?.resource_entry_url) return null;
    return config;
  } catch {
    return null;
  }
}

export function discoveryUrlFromConfig(config) {
  return config?.discovery?.web_of_science_url || DEFAULT_DISCOVERY_URL;
}

export function accessSummary(config) {
  return config ? "user-supplied access entry configured" : "no access entry configured";
}

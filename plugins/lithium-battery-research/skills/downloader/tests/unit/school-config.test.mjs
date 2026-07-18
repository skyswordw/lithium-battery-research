import { test, describe } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {
  accessSummary,
  configPathFromEnv,
  loadAccessConfig,
  discoveryUrlFromConfig,
  DEFAULT_DISCOVERY_URL,
} from "../../scripts/lib/school-config.mjs";

describe("user-supplied access config loader", () => {
  test("uses access.json under LIT_DL_CONFIG_DIR", () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "lit-dl-"));
    assert.equal(configPathFromEnv({ LIT_DL_CONFIG_DIR: dir }), path.join(dir, "access.json"));
  });

  test("returns null for missing or preset-shaped config", () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "lit-dl-"));
    assert.equal(loadAccessConfig({ LIT_DL_CONFIG_DIR: dir }), null);
    fs.writeFileSync(path.join(dir, "access.json"), JSON.stringify({ school: { name: "Example" } }));
    assert.equal(loadAccessConfig({ LIT_DL_CONFIG_DIR: dir }), null);
  });

  test("loads only a runtime user-supplied entry", () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "lit-dl-"));
    const config = {
      version: 1,
      access: { resource_entry_url: "https://library.example/resources" },
      discovery: { web_of_science_url: "https://search.example/wos" },
      notes: "",
    };
    fs.writeFileSync(path.join(dir, "access.json"), JSON.stringify(config));
    const loaded = loadAccessConfig({ LIT_DL_CONFIG_DIR: dir });
    assert.equal(loaded.access.resource_entry_url, config.access.resource_entry_url);
    assert.equal(discoveryUrlFromConfig(loaded), "https://search.example/wos");
    assert.equal(accessSummary(loaded), "user-supplied access entry configured");
  });

  test("falls back to the neutral public discovery URL", () => {
    assert.equal(discoveryUrlFromConfig(null), DEFAULT_DISCOVERY_URL);
    assert.equal(discoveryUrlFromConfig({}), DEFAULT_DISCOVERY_URL);
  });
});

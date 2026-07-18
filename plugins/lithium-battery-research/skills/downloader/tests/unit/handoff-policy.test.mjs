import assert from "node:assert/strict";
import { once } from "node:events";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import fs from "node:fs";
import { spawn } from "node:child_process";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  STRICT_PUBLISHER_DECISION_TIMEOUT_MS,
  createDecisionDeadline,
  handoffStatusForHttpStatus,
  remainingDecisionMs,
  shouldKeepTabOpen,
  strictPublisherFor,
} from "../../scripts/lib/handoff-policy.mjs";
import { STATUS } from "../../scripts/lib/status-codes.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const BATCH_SCRIPT = path.resolve(HERE, "../../scripts/batch_download.mjs");

test("strict publisher routes are centralized", () => {
  assert.equal(strictPublisherFor({ doi: "10.1109/TTE.2020.3028475" }), "ieee");
  assert.equal(strictPublisherFor({ doi: "10.1016/j.apenergy.2018.08.070" }), "sciencedirect");
  assert.equal(
    strictPublisherFor({ url: "https://www.sciencedirect.com/science/article/pii/S1" }),
    "sciencedirect"
  );
  assert.equal(
    strictPublisherFor({ url: "https://linkinghub.elsevier.com/retrieve/pii/S1" }),
    "elsevier-linkinghub"
  );
  assert.equal(strictPublisherFor({ doi: "10.1000/example", url: "https://example.org" }), "");
});

test("strict publisher decision budget is 15 seconds", () => {
  const deadline = createDecisionDeadline({ startedAt: 1000 });
  assert.equal(STRICT_PUBLISHER_DECISION_TIMEOUT_MS, 15000);
  assert.equal(remainingDecisionMs(deadline, 6000), 10000);
  assert.equal(remainingDecisionMs(deadline, 16000), 0);
  assert.equal(remainingDecisionMs(deadline, 17000), 0);
});

test("202 and 403 use existing upstream handoff statuses", () => {
  assert.equal(handoffStatusForHttpStatus(202), STATUS.AVAILABLE_NOT_DOWNLOADED);
  assert.equal(handoffStatusForHttpStatus(403), STATUS.PUBLISHER_BLOCKED_WAITING_USER);
  assert.equal(handoffStatusForHttpStatus(200), "");
});

test("strict manual handoff keeps the browser tab open", () => {
  assert.equal(
    shouldKeepTabOpen(
      { status: STATUS.AVAILABLE_NOT_DOWNLOADED, url: "https://ieeexplore.ieee.org/document/9211407" },
      { doi: "10.1109/TTE.2020.3028475" }
    ),
    true
  );
  assert.equal(
    shouldKeepTabOpen({ status: STATUS.NO_AUTHORIZED_PDF_FOUND }, { doi: "10.1000/example" }),
    false
  );
});

test("all challenges skip automatic interaction, preserve tabs, and continue the batch", async (t) => {
  const calls = { new: 0, info: 0, eval: 0, close: 0 };
  const targets = new Map();
  const server = http.createServer(async (request, response) => {
    const url = new URL(request.url, "http://127.0.0.1");
    response.setHeader("content-type", "application/json");
    if (url.pathname === "/targets") {
      response.end("[]");
      return;
    }
    if (url.pathname === "/new") {
      let body = "";
      request.setEncoding("utf8");
      request.on("data", (chunk) => { body += chunk; });
      await once(request, "end");
      calls.new += 1;
      const targetId = `target-${calls.new}`;
      const ieee = /10\.1109/i.test(body);
      const generic = /10\.1000/i.test(body);
      targets.set(targetId, {
        targetId,
        ready: "complete",
        url: ieee
          ? "https://ieeexplore.ieee.org/document/9211407"
          : generic
            ? "https://publisher.example/article/1"
            : "https://www.sciencedirect.com/science/article/pii/S1",
        title: generic ? "Cloudflare human verification" : "Are you a robot?",
      });
      response.end(JSON.stringify({ targetId }));
      return;
    }
    if (url.pathname === "/info") {
      calls.info += 1;
      response.end(JSON.stringify(targets.get(url.searchParams.get("target"))));
      return;
    }
    if (url.pathname === "/eval") {
      calls.eval += 1;
      response.end(JSON.stringify({ value: "{}" }));
      return;
    }
    if (url.pathname === "/close") {
      calls.close += 1;
      response.end("{}");
      return;
    }
    response.statusCode = 404;
    response.end("{}");
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => server.close());

  const address = server.address();
  const output = fs.mkdtempSync(path.join(os.tmpdir(), "downloader-handoff-"));
  t.after(() => fs.rmSync(output, { recursive: true, force: true }));
  const child = spawn(
    process.execPath,
    [
      BATCH_SCRIPT,
      "--dois",
      "10.1109/TTE.2020.3028475,10.1016/j.apenergy.2018.08.070,10.1000/generic",
      "--out",
      output,
      "--proxy",
      `http://127.0.0.1:${address.port}`,
      "--experimental-cdp",
    ],
    { stdio: ["ignore", "pipe", "pipe"] }
  );
  let stdout = "";
  let stderr = "";
  child.stdout.setEncoding("utf8");
  child.stderr.setEncoding("utf8");
  child.stdout.on("data", (chunk) => { stdout += chunk; });
  child.stderr.on("data", (chunk) => { stderr += chunk; });
  const [code] = await once(child, "close");

  assert.equal(code, 0, stderr);
  const payload = JSON.parse(stdout);
  assert.deepEqual(
    payload.results.map((item) => item.status),
    [
      STATUS.PUBLISHER_VERIFICATION_WAITING_USER,
      STATUS.SCIENCEDIRECT_ROBOT_CHECK,
      STATUS.PUBLISHER_VERIFICATION_WAITING_USER,
    ]
  );
  assert.equal(calls.new, 3);
  assert.equal(calls.eval, 0, "no challenge may invoke automatic browser interaction");
  assert.equal(calls.close, 0, "handoff tabs must remain open for the researcher");
  assert.match(stderr, /browser tab left open for manual PDF download/);
});

test("automatic challenge solver is not distributed or imported", () => {
  const antiBot = path.resolve(HERE, "../../scripts/lib/anti-bot.mjs");
  const batchSource = fs.readFileSync(BATCH_SCRIPT, "utf8");
  const cnkiSource = fs.readFileSync(path.resolve(HERE, "../../scripts/lib/cnki.mjs"), "utf8");
  const pdfSource = fs.readFileSync(path.resolve(HERE, "../../scripts/lib/pdf-utils.mjs"), "utf8");
  assert.equal(fs.existsSync(antiBot), false);
  assert.doesNotMatch(batchSource, /anti-bot|handleVerification|VERIFICATION_AUTO/);
  assert.doesNotMatch(cnkiSource, /anti-bot|handleVerification|VERIFICATION_AUTO|auto-attemptable/);
  assert.doesNotMatch(pdfSource, /sjtu/i);
  assert.match(cnkiSource, /keepTabOpen = true/);
});

test("batch runtime requires the explicit experimental CDP gate", async () => {
  const child = spawn(
    process.execPath,
    [BATCH_SCRIPT, "--dois", "10.1000/example", "--out", os.tmpdir()],
    { stdio: ["ignore", "pipe", "pipe"] }
  );
  let stderr = "";
  child.stderr.setEncoding("utf8");
  child.stderr.on("data", (chunk) => { stderr += chunk; });
  const [code] = await once(child, "close");
  assert.notEqual(code, 0);
  assert.match(stderr, /experimental CDP backend is disabled/);
});

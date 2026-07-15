import { STATUS, isUserHandoff } from "./status-codes.mjs";

export const STRICT_PUBLISHER_DECISION_TIMEOUT_MS = 15000;

const STRICT_HOSTS = Object.freeze([
  { id: "ieee", pattern: /(^|\.)ieeexplore\.ieee\.org$/i },
  { id: "sciencedirect", pattern: /(^|\.)sciencedirect\.com$/i },
  { id: "elsevier-linkinghub", pattern: /(^|\.)linkinghub\.elsevier\.com$/i },
]);

function hostname(url) {
  try {
    return new URL(url).hostname;
  } catch (_) {
    return "";
  }
}

export function strictPublisherFor({ doi = "", url = "" } = {}) {
  if (/^10\.1109\//i.test(String(doi).trim())) return "ieee";
  if (/^10\.1016\//i.test(String(doi).trim())) return "sciencedirect";
  const host = hostname(url);
  return STRICT_HOSTS.find((entry) => entry.pattern.test(host))?.id || "";
}

export function createDecisionDeadline({
  startedAt = Date.now(),
  timeoutMs = STRICT_PUBLISHER_DECISION_TIMEOUT_MS,
} = {}) {
  return Object.freeze({ startedAt, expiresAt: startedAt + timeoutMs, timeoutMs });
}

export function remainingDecisionMs(deadline, now = Date.now()) {
  return Math.max(0, (deadline?.expiresAt || 0) - now);
}

export function handoffStatusForHttpStatus(status) {
  const code = Number(status);
  if (code === 403) return STATUS.PUBLISHER_BLOCKED_WAITING_USER;
  if (code === 202) return STATUS.AVAILABLE_NOT_DOWNLOADED;
  return "";
}

export function strictPublisherHandoff({
  doi = "",
  url = "",
  publisher = "",
  status = STATUS.AVAILABLE_NOT_DOWNLOADED,
  reason = "strict publisher requires manual download",
} = {}) {
  return {
    doi,
    status,
    url,
    reason,
    publisher: publisher || strictPublisherFor({ doi, url }) || "strict-publisher",
    manual_action: "download the PDF in the open Chrome tab, then attach it or pass its path to Reader --pdf",
  };
}

export function shouldKeepTabOpen(result, { doi = "", url = "" } = {}) {
  if (!result) return false;
  if (isUserHandoff(result.status)) return true;
  if (result.status === STATUS.PUBLISHER_BLOCKED_WAITING_USER) return true;
  return (
    result.status === STATUS.AVAILABLE_NOT_DOWNLOADED &&
    Boolean(strictPublisherFor({ doi, url: result.url || url }))
  );
}

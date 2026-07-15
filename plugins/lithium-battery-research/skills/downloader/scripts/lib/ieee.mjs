export function normalizeIeeeDoi(value = "") {
  return String(value)
    .trim()
    .replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, "")
    .replace(/^doi:\s*/i, "")
    .replace(/[.,;)]*$/, "")
    .toLowerCase();
}

export function isIeeeDoi(value = "") {
  return /^10\.1109\//i.test(normalizeIeeeDoi(value));
}

export function ieeeDocumentUrl(articleId = "") {
  const value = String(articleId).trim();
  return /^\d{5,12}$/.test(value) ? `https://ieeexplore.ieee.org/document/${value}` : "";
}

export function ieeeRouteForDoi(doi, articleId = "") {
  const normalized = normalizeIeeeDoi(doi);
  if (!isIeeeDoi(normalized)) return null;
  return {
    doi: normalized,
    articleId: /^\d{5,12}$/.test(String(articleId)) ? String(articleId) : "",
    targetUrl: ieeeDocumentUrl(articleId) || `https://doi.org/${normalized}`,
  };
}

export function discoverIeeePdfCandidates({
  doi,
  pageUrl = "",
  citationDoi = "",
  citationPdfUrl = "",
  links = [],
} = {}) {
  const expected = normalizeIeeeDoi(doi);
  const declared = normalizeIeeeDoi(citationDoi);
  if (!isIeeeDoi(expected) || (declared && declared !== expected)) return [];
  const base = pageUrl || `https://doi.org/${expected}`;
  const candidates = [citationPdfUrl, ...links];
  const result = [];
  for (const raw of candidates) {
    if (!raw) continue;
    let parsed;
    try {
      parsed = new URL(raw, base);
    } catch (_) {
      continue;
    }
    if (parsed.protocol !== "https:" || parsed.hostname !== "ieeexplore.ieee.org") continue;
    if (!/(?:pdf|stamp|\/document\/\d+\/media)/i.test(parsed.pathname)) continue;
    const url = parsed.toString();
    if (!result.includes(url)) result.push(url);
  }
  return result;
}

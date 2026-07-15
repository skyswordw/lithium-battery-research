import { describe, test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  discoverIeeePdfCandidates,
  ieeeDocumentUrl,
  ieeeRouteForDoi,
  isIeeeDoi,
} from "../../scripts/lib/ieee.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const fixture = JSON.parse(
  fs.readFileSync(path.join(here, "..", "fixtures", "ieee-9211407.json"), "utf8")
);

describe("IEEE route", () => {
  test("recognizes 10.1109 DOI and builds the fixture article target", () => {
    assert.equal(isIeeeDoi(fixture.doi), true);
    assert.equal(isIeeeDoi("10.1016/example"), false);
    assert.equal(ieeeDocumentUrl(fixture.article_id), fixture.target_url);
    assert.deepEqual(ieeeRouteForDoi(fixture.doi, fixture.article_id), {
      doi: fixture.doi.toLowerCase(),
      articleId: fixture.article_id,
      targetUrl: fixture.target_url,
    });
  });

  test("discovers only same-page IEEE PDF candidates", () => {
    assert.deepEqual(
      discoverIeeePdfCandidates({
        doi: fixture.doi,
        pageUrl: fixture.target_url,
        citationDoi: fixture.citation_doi,
        citationPdfUrl: fixture.citation_pdf_url,
        links: [...fixture.links, "https://example.org/unrelated.pdf"],
      }),
      fixture.expected_candidates
    );
  });

  test("rejects a citation DOI mismatch", () => {
    assert.deepEqual(
      discoverIeeePdfCandidates({
        doi: fixture.doi,
        pageUrl: fixture.target_url,
        citationDoi: "10.1109/DIFFERENT",
        citationPdfUrl: fixture.citation_pdf_url,
      }),
      []
    );
  });
});

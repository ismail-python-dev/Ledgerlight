import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, getInvoice, pageImageUrl, patchInvoice, search } from "@/lib/api";

const fetchMock = vi.fn();
beforeEach(() => { fetchMock.mockReset(); vi.stubGlobal("fetch", fetchMock); });
afterEach(() => vi.unstubAllGlobals());

describe("api client", () => {
  it("throws ApiError with backend detail", async () => {
    fetchMock.mockResolvedValue(new Response('{"detail":"invalid values: x"}', { status: 422 }));
    await expect(patchInvoice(3, { fields: { total: "x" }, corrected_by: "qa" })).rejects.toMatchObject(
      { status: 422, detail: "invalid values: x" });
  });
  it("passes the proxy's unreachable message through", async () => {
    fetchMock.mockResolvedValue(new Response('{"detail":"The processing service is not reachable."}', { status: 502 }));
    const err = await getInvoice(1).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.detail).toMatch(/not reachable/);
  });
  it("network failure is a plain sentence", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(getInvoice(1)).rejects.toMatchObject({ status: 0 });
  });
  it("search builds query without empty params", async () => {
    fetchMock.mockResolvedValue(new Response("[]", { status: 200 }));
    await search({ q: "acme widgets", mode: "keyword", supplier: "", needs_review: true });
    expect(fetchMock.mock.calls[0][0]).toBe("/api/proxy/search?q=acme+widgets&mode=keyword&needs_review=true");
  });
  it("page image url", () => {
    expect(pageImageUrl(4, 2, 200)).toBe("/api/proxy/documents/4/pages/2/image?width=200");
  });
});

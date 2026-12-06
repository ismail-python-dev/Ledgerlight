import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GET, PATCH, POST } from "@/app/api/proxy/[...path]/route";

const ctx = (path: string[]) => ({ params: Promise.resolve({ path }) });
const fetchMock = vi.fn();

beforeEach(() => {
  process.env.API_KEY = "server-secret";
  process.env.BACKEND_URL = "http://api:8000";
  fetchMock.mockReset();
  fetchMock.mockResolvedValue(new Response('{"ok":true}', { status: 200, headers: { "content-type": "application/json" } }));
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

describe("api proxy", () => {
  it("forwards to backend with server key", async () => {
    const res = await GET(new Request("http://localhost:3000/api/proxy/documents/5"), ctx(["documents", "5"]));
    expect(res.status).toBe(200);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe("http://api:8000/api/documents/5");
    expect(new Headers(init.headers).get("x-api-key")).toBe("server-secret");
  });

  it("ignores client-supplied api key", async () => {
    const req = new Request("http://localhost:3000/api/proxy/stats", { headers: { "x-api-key": "attacker" } });
    await GET(req, ctx(["stats"]));
    expect(new Headers(fetchMock.mock.calls[0][1].headers).get("x-api-key")).toBe("server-secret");
  });

  it("rejects disallowed path", async () => {
    for (const path of [["health"], ["..", "x"], ["documents", "..", "..", "metrics"], []]) {
      const res = await GET(new Request("http://localhost:3000/api/proxy/x"), ctx(path));
      expect(res.status).toBe(404);
    }
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("keeps query string", async () => {
    await GET(new Request("http://localhost:3000/api/proxy/search?q=a%20b&mode=keyword"), ctx(["search"]));
    expect(String(fetchMock.mock.calls[0][0])).toBe("http://api:8000/api/search?q=a%20b&mode=keyword");
  });

  it("streams post body and content type", async () => {
    const req = new Request("http://localhost:3000/api/proxy/documents", {
      method: "POST", body: "--b\r\npart\r\n--b--", headers: { "content-type": "multipart/form-data; boundary=b" },
    });
    await POST(req, ctx(["documents"]));
    const init = fetchMock.mock.calls[0][1];
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("content-type")).toBe("multipart/form-data; boundary=b");
    expect(init.body).toBeTruthy();
    expect(init.duplex).toBe("half");
  });

  it("patch forwards json", async () => {
    const req = new Request("http://localhost:3000/api/proxy/invoices/3", {
      method: "PATCH", body: '{"fields":{}}', headers: { "content-type": "application/json" } });
    await PATCH(req, ctx(["invoices", "3"]));
    expect(fetchMock.mock.calls[0][1].method).toBe("PATCH");
  });

  it("backend down returns 502 plain message", async () => {
    fetchMock.mockRejectedValue(new TypeError("fetch failed"));
    const res = await GET(new Request("http://localhost:3000/api/proxy/stats"), ctx(["stats"]));
    expect(res.status).toBe(502);
    expect((await res.json()).detail).toMatch(/not reachable/);
  });

  it("passes retry-after and disposition headers through", async () => {
    fetchMock.mockResolvedValue(new Response("{}", { status: 429, headers: { "retry-after": "7",
      "content-disposition": 'attachment; filename="a.pdf"', "set-cookie": "x=1" } }));
    const res = await GET(new Request("http://localhost:3000/api/proxy/stats"), ctx(["stats"]));
    expect(res.status).toBe(429);
    expect(res.headers.get("retry-after")).toBe("7");
    expect(res.headers.get("content-disposition")).toContain("a.pdf");
    expect(res.headers.get("set-cookie")).toBeNull();
  });
});

import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, browse, bugReport, getState, open, search } from "../src/api/client";

function answer(body: unknown, init: ResponseInit = {}) {
  const fetch = vi.fn(async (_url: string, _init?: RequestInit) => new Response(JSON.stringify(body), init));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("client", () => {
  it("throws the server's message and status", async () => {
    answer({ error: "Not authorized: open the address" }, { status: 401 });
    const failure = await getState().catch((e: unknown) => e);
    expect(failure).toBeInstanceOf(ApiError);
    expect(failure).toMatchObject({ status: 401, message: "Not authorized: open the address" });
  });

  it("falls back to the status text of an answer that is not JSON", async () => {
    vi.stubGlobal("fetch", async () => new Response("<html>", { status: 500, statusText: "Internal Server Error" }));
    await expect(getState()).rejects.toMatchObject({ status: 500, message: "Internal Server Error" });
  });

  it("sends JSON bodies and only the parameters given", async () => {
    const fetch = answer({});
    await open("/p");
    expect(fetch).toHaveBeenLastCalledWith("/api/open",
      { method: "POST", headers: { "Content-Type": "application/json" }, body: '{"path":"/p"}' });
    await browse(null, false);
    expect(fetch).toHaveBeenLastCalledWith("/api/browse", undefined);
    await search("a b", "/r");
    expect(fetch).toHaveBeenLastCalledWith("/api/search?q=a+b&root=%2Fr", undefined);
  });

  it("takes the name of the bug report from the answer", async () => {
    answer("zip", { headers: { "Content-Disposition": 'attachment; filename="report.zip"' } });
    expect((await bugReport(false)).filename).toBe("report.zip");
  });
});

import { describe, expect, it } from "vitest";
import { nextToSend, queueReducer, toPersisted, type QItem } from "@/lib/uploadQueue";

const file = (name: string, size = 10) => new File(["x".repeat(size)], name, { type: "application/pdf" });
const add = (items: QItem[], files: File[]) => queueReducer(items, { type: "add", files });

describe("upload queue", () => {
  it("add queues files as waiting", () => {
    const q = add([], [file("a.pdf"), file("b.pdf")]);
    expect(q.map((i) => [i.name, i.state, i.progress])).toEqual([["a.pdf", "waiting", 0], ["b.pdf", "waiting", 0]]);
    expect(new Set(q.map((i) => i.key)).size).toBe(2);
  });

  it("nextToSend respects max 3 concurrent", () => {
    let q = add([], ["1", "2", "3", "4", "5"].map((n) => file(`${n}.pdf`)));
    q = queueReducer(q, { type: "sending", key: q[0].key });
    expect(nextToSend(q, 0).map((i) => i.name)).toEqual(["2.pdf", "3.pdf"]);
  });

  it("rate limited item retried after retryAt", () => {
    let q = add([], [file("a.pdf")]);
    q = queueReducer(q, { type: "rateLimited", key: q[0].key, retryAt: 5_000 });
    expect(q[0].state).toBe("rate_limited");
    expect(nextToSend(q, 4_999)).toEqual([]);
    expect(nextToSend(q, 5_000).map((i) => i.name)).toEqual(["a.pdf"]);
  });

  it("progress is clamped and sent stores docId and duplicateOf", () => {
    let q = add([], [file("a.pdf")]);
    q = queueReducer(q, { type: "progress", key: q[0].key, p: 1.7 });
    expect(q[0].progress).toBe(1);
    q = queueReducer(q, { type: "sent", key: q[0].key,
      result: { id: 7, filename: "a.pdf", status: "completed", error: null, duplicate_of: 7 } });
    expect(q[0]).toMatchObject({ state: "sent", docId: 7, duplicateOf: 7 });
  });

  it("per-file rejection from the api is kept as rejected with its message", () => {
    let q = add([], [file("notes.docx")]);
    q = queueReducer(q, { type: "sent", key: q[0].key,
      result: { id: null, filename: "notes.docx", status: "rejected", error: "unsupported file type: .docx", duplicate_of: null } });
    expect(q[0]).toMatchObject({ state: "rejected", error: "unsupported file type: .docx" });
  });

  it("rejected keeps message", () => {
    let q = add([], [file("big.pdf")]);
    q = queueReducer(q, { type: "rejected", key: q[0].key, message: "file larger than 200 MB" });
    expect(q[0]).toMatchObject({ state: "rejected", error: "file larger than 200 MB" });
  });

  it("restore drops File objects but keeps docIds; unfinished uploads become errors", () => {
    let q = add([], [file("a.pdf"), file("b.pdf")]);
    q = queueReducer(q, { type: "sent", key: q[0].key,
      result: { id: 3, filename: "a.pdf", status: "queued", error: null, duplicate_of: null } });
    const restored = queueReducer([], { type: "restore", items: JSON.parse(JSON.stringify(toPersisted(q))) });
    expect(restored[0]).toMatchObject({ name: "a.pdf", docId: 3, state: "sent" });
    expect(restored[0].file).toBeUndefined();
    expect(restored[1]).toMatchObject({ name: "b.pdf", state: "error" });
    expect(restored[1].error).toMatch(/interrupted/i);
  });
});

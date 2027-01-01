import { afterEach, expect, test } from "bun:test";
import { createHmac } from "node:crypto";
import worker from "./worker.js";

const SECRET = "s";
const env = { LINEAR_WEBHOOK_SECRET: SECRET, MACHINES: JSON.stringify({ a: "https://a", b: "https://b" }) };
const report = { action: "create", type: "Issue", data: { id: "1", identifier: "REV-1", labels: [{ name: "Agent report" }] } };
const realFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = realFetch; });

async function send(event, { up = ["https://a", "https://b"], secret = SECRET, e = env } = {}) {
  const told = [];
  globalThis.fetch = async (url, init) => {
    if (!up.includes(url)) throw new Error("down");
    told.push([url, new TextDecoder().decode(init.body)]);
    return new Response("ok");
  };
  const body = typeof event === "string" ? event : JSON.stringify(event);
  const sig = createHmac("sha256", secret).update(body).digest("hex");
  const res = await worker.fetch(new Request("https://r", { method: "POST", body, headers: { "linear-signature": sig } }), e);
  return { status: res.status, told, body };
}

test("a new agent report reaches every machine unchanged", async () => {
  const { status, told, body } = await send(report);
  expect(status).toBe(200);
  expect(told).toEqual([["https://a", body], ["https://b", body]]);
});
test("one machine down still counts; all down asks Linear to retry", async () => {
  expect((await send(report, { up: ["https://b"] })).status).toBe(200);
  expect((await send(report, { up: [] })).status).toBe(502);
});
test("edits, other labels and other types start nothing", async () => {
  for (const e of [{ ...report, action: "update" }, { ...report, type: "Comment" }, { ...report, data: { labels: [{ name: "Bug" }] } }, { ...report, data: {} }, null])
    expect(await send(e)).toMatchObject({ status: 200, told: [] });
});
test("a wrong or missing secret is refused", async () => {
  expect(await send(report, { secret: "other" })).toMatchObject({ status: 401, told: [] });
  expect(await send(report, { e: { ...env, LINEAR_WEBHOOK_SECRET: undefined } })).toMatchObject({ status: 401, told: [] });
  const bare = await worker.fetch(new Request("https://r", { method: "POST", body: "{}" }), env);
  expect(bare.status).toBe(401);
});
test("signed junk is a 400, not a crash", async () => {
  expect((await send("{nope")).status).toBe(400);
});

// One Linear webhook in, every agent machine told. The machines race to claim the ticket, and a busy one
// waits longer before it tries, so the idle machine gets the work and one that is off costs nothing.
const hex = (s) => Uint8Array.from(s.match(/../g) ?? [], (b) => parseInt(b, 16));

async function signedByLinear(raw, signature, secret) {
  if (!secret || !/^[0-9a-f]{64}$/i.test(signature ?? "")) return false;
  const key = await crypto.subtle.importKey(
    "raw", new TextEncoder().encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["verify"],
  );
  return crypto.subtle.verify("HMAC", key, hex(signature), raw);
}

const isNewAgentReport = (e) =>
  e?.action === "create" && e.type === "Issue" &&
  Array.isArray(e.data?.labels) && e.data.labels.some((l) => l?.name === "Agent report");

export default {
  async fetch(request, env) {
    if (request.method !== "POST") return new Response("method not allowed", { status: 405 });
    const raw = await request.arrayBuffer();
    if (!(await signedByLinear(raw, request.headers.get("linear-signature"), env.LINEAR_WEBHOOK_SECRET)))
      return new Response("bad signature", { status: 401 });

    let event;
    try {
      event = JSON.parse(new TextDecoder().decode(raw));
    } catch {
      return new Response("bad json", { status: 400 });
    }
    if (!isNewAgentReport(event)) return new Response("ignored");

    const machines = Object.entries(JSON.parse(env.MACHINES));
    const told = await Promise.all(machines.map(async ([name, url]) => {
      try {
        const res = await fetch(url, {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: raw,
          signal: AbortSignal.timeout(4000),
        });
        if (!res.ok) console.error(`${name}: HTTP ${res.status}`);
        return res.ok;
      } catch (err) {
        console.error(`${name}: ${err.name}`);
        return false;
      }
    }));
    // Linear retries on an error, so only ask for that when nobody heard it.
    return told.some(Boolean) ? new Response("ok") : new Response("no machine reachable", { status: 502 });
  },
};

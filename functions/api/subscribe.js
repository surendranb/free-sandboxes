import { classifyClient, buildEventPoint, capturePostHog, EVENTS_BINDING } from "../[[path]].js";

// Canonical newsletter conversion event (Telemetry Standard v1 — docs/telemetry.md).
// Non-blocking and failure-proof: a missing binding or sink never breaks the response.
function logSubscribe(context, source) {
  try {
    const env = (context && context.env) || {};
    const req = context && context.request;
    if (!req) return;
    const ua = req.headers.get("user-agent") || "";
    const cls = classifyClient(ua);
    const cf = req.cf || {};
    const point = buildEventPoint({
      event: "subscribe",
      surface: "api",
      path: "/api/subscribe",
      method: "POST",
      fileType: "api",
      ua,
      clientClass: cls.client_class,
      clientFamily: cls.client_family,
      accept: req.headers.get("accept") || "",
      country: cf.country || req.headers.get("cf-ipcountry") || "",
      asnOrg: cf.asOrganization || "",
      colo: cf.colo || "",
      contentType: "application/json; charset=utf-8",
      detail: String(source || "web_form").slice(0, 128),
      status: 200,
      asn: cf.asn || 0,
    });
    const dataset = env[EVENTS_BINDING];
    if (dataset && typeof dataset.writeDataPoint === "function") dataset.writeDataPoint(point);
    const task = capturePostHog(env, "subscribe", `${req.headers.get("cf-connecting-ip") || ""}|${ua}`, {
      surface: "api",
      path: "/api/subscribe",
      status: "success",
      source: String(source || "web_form"),
      client_class: cls.client_class,
      client_family: cls.client_family,
    });
    if (typeof context.waitUntil === "function") context.waitUntil(task);
  } catch (e) {
    // telemetry must never break subscription
  }
}

// Cloudflare Pages Function: /api/subscribe
// Stores newsletter subscribers directly into Cloudflare KV (SUBSCRIBERS_KV)
// Protected by Cloudflare Turnstile bot verification and IP rate limiting.

const EMAIL_REGEX = /^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+$/;

export async function onRequestOptions() {
  return new Response(null, {
    status: 204,
    headers: {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
      "Access-Control-Max-Age": "86400",
    },
  });
}

export async function onRequestPost(context) {
  const req = context.request;
  const env = context.env;
  const corsHeaders = {
    "Content-Type": "application/json; charset=utf-8",
    "Access-Control-Allow-Origin": "*",
  };

  let payload;
  try {
    payload = await req.json();
  } catch (e) {
    return new Response(JSON.stringify({ success: false, error: "Invalid JSON body" }), { status: 400, headers: corsHeaders });
  }

  const honeypot = payload && (payload.b_name || payload.b_comment || payload.honeypot);
  if (honeypot) {
    return new Response(JSON.stringify({ success: true, message: "Successfully subscribed to The Free Sandboxes Dispatch." }), { status: 200, headers: corsHeaders });
  }

  const email = (payload && payload.email ? String(payload.email) : "").trim().toLowerCase();
  if (!email || !EMAIL_REGEX.test(email) || email.length > 254) {
    return new Response(JSON.stringify({ success: false, error: "Please enter a valid email address." }), { status: 400, headers: corsHeaders });
  }

  const clientIp = req.headers.get("cf-connecting-ip") || "unknown";
  const country = req.headers.get("cf-ipcountry") || "unknown";
  const ipHash = await hashIp(clientIp);

  const secretKey = env && env.TURNSTILE_SECRET_KEY;
  if (secretKey) {
    const turnstileToken = payload && (payload.turnstileToken || payload["cf-turnstile-response"]);
    if (!turnstileToken) {
      return new Response(JSON.stringify({ success: false, error: "Please complete the security check." }), { status: 400, headers: corsHeaders });
    }
    try {
      const form = new URLSearchParams();
      form.append("secret", secretKey);
      form.append("response", turnstileToken);
      if (clientIp !== "unknown") form.append("remoteip", clientIp);
      const verifyRes = await fetch("https://challenges.cloudflare.com/turnstile/v0/siteverify", {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: form,
      });
      const outcome = await verifyRes.json();
      if (!outcome || !outcome.success) {
        return new Response(JSON.stringify({ success: false, error: "Security verification failed." }), { status: 403, headers: corsHeaders });
      }
    } catch (err) {
      return new Response(JSON.stringify({ success: false, error: "Verification temporarily unavailable." }), { status: 502, headers: corsHeaders });
    }
  }

  if (env && env.SUBSCRIBERS_KV && ipHash !== "unknown") {
    try {
      const rlKey = `rl:${ipHash}`;
      const countStr = await env.SUBSCRIBERS_KV.get(rlKey);
      const count = countStr ? parseInt(countStr, 10) : 0;
      if (count >= 5) {
        return new Response(JSON.stringify({ success: false, error: "Too many attempts. Try again later." }), { status: 429, headers: corsHeaders });
      }
      await env.SUBSCRIBERS_KV.put(rlKey, String(count + 1), { expirationTtl: 3600 });
    } catch (rlErr) {}
  }

  const record = {
    email,
    status: "active",
    created_at: new Date().toISOString(),
    country,
    source: payload.source || "web_form",
    ip_hash: ipHash,
    turnstile_verified: Boolean(secretKey),
  };

  try {
    if (env && env.SUBSCRIBERS_KV) {
      await env.SUBSCRIBERS_KV.put(`sub:${email}`, JSON.stringify(record));
    }
    logSubscribe(context, (payload && payload.source) || "web_form");
    return new Response(JSON.stringify({ success: true, message: "Successfully subscribed to The Free Sandboxes Dispatch." }), { status: 200, headers: corsHeaders });
  } catch (err) {
    return new Response(JSON.stringify({ success: false, error: "Failed to save subscription." }), { status: 500, headers: corsHeaders });
  }
}

async function hashIp(ip) {
  try {
    const encoder = new TextEncoder();
    const data = encoder.encode(ip + "freesandboxes-salt");
    const hashBuffer = await crypto.subtle.digest("SHA-256", data);
    return Array.from(new Uint8Array(hashBuffer)).map((b) => b.toString(16).padStart(2, "0")).join("").slice(0, 16);
  } catch (e) {
    return "unknown";
  }
}

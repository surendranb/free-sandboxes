// Content negotiation & raw edge telemetry for freesandboxes.com (Telemetry Standard v1 — docs/telemetry.md).
import { emitRequestEvent } from "./_telemetry.js";
import { classifyClient } from "./_classifier.js";

const TELEMETRY_SITE = "free-sandboxes";
const EVENTS_BINDING = "FS_EVENTS";

const CORS_HEADERS = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET, POST, OPTIONS, HEAD",
  "access-control-allow-headers": "*",
};

const STATIC_ASSET = /\.(svg|png|jpg|jpeg|gif|webp|ico|css|js|map|woff|woff2|ttf|webmanifest)$/i;

function buildAssetHeaders(assetRes, baseHeaders = {}) {
  const headers = new Headers(baseHeaders);
  for (const h of ["x-data-version", "x-last-verified"]) {
    const val = assetRes && assetRes.headers ? assetRes.headers.get(h) : null;
    if (val) headers.set(h, val);
  }
  return headers;
}

const FALLBACK_EXEC_GUIDANCE = {
  error: {
    message: "FreeSandboxes.com is an open verified catalog and directory of $0 cloud sandboxes, not a sandbox execution proxy. Fetch https://freesandboxes.com/v1/sandboxes and connect directly to a verified provider SDK/endpoint.",
    type: "catalog_only_directory",
    code: "method_not_allowed",
    param: null,
  },
};

function fileTypeFor(pathname) {
  if (pathname === "/llms.txt" || pathname === "/llms-full.txt") return "llms";
  if (pathname === "/index.md" || /^\/(?:providers\/[^/]+|free-[^/]+|newsletter)\/index\.md$/.test(pathname)) return "markdown";
  if (pathname.startsWith("/data/") && pathname.endsWith(".json")) return "json";
  if (pathname === "/skill.md" || pathname === "/skill" || pathname === "/skills" || pathname.startsWith("/skills/")) return "skill";
  if (pathname === "/feed.xml" || pathname === "/changelog.json") return "feed";
  if (pathname === "/v1/sandboxes" || pathname === "/sandboxes") return "api";
  if (pathname.startsWith("/api/")) return "api";
  return null;
}

async function sendGaHit(context, pathname, eventName, fileType) {
  try {
    const tid = context.env && context.env.GA_MEASUREMENT_ID;
    if (!tid) return;
    const req = context.request;
    const ua = req.headers.get("user-agent") || "unknown";
    const referer = req.headers.get("referer") || "";
    const accept = req.headers.get("accept") || "*/*";
    const country = req.headers.get("cf-ipcountry") || "unknown";
    const asnOrg = (req.cf && req.cf.asOrganization) ? req.cf.asOrganization : "unknown";
    const derived = classifyClient(ua);
    const ip = req.headers.get("cf-connecting-ip") || "anonymous";
    let hash = 0;
    const str = ip + ua;
    for (let i = 0; i < str.length; i++) {
      hash = ((hash << 5) - hash) + str.charCodeAt(i);
      hash |= 0;
    }
    const params = new URLSearchParams({
      v: "2",
      tid: tid,
      cid: String(Math.abs(hash) || 1),
      en: eventName,
      uip: ip,
      ua: ua,
      "ep.path": pathname,
      "ep.file_type": fileType,
      "ep.agent_name": derived.harness,
      "ep.client_type": derived.client_class === "browser" ? "browser" : derived.client_class === "bot" ? "crawler" : "agent_or_script",
      "ep.client_class": derived.client_class,
      "ep.audience": derived.audience,
      "ep.harness": derived.harness,
      "ep.user_agent": ua.slice(0, 100),
      "ep.asn_org": asnOrg.slice(0, 100),
      "ep.country_code": country,
      "ep.accept_type": accept.slice(0, 100),
      dl: req.url,
      dr: referer,
    });
    await fetch("https://www.google-analytics.com/g/collect?" + params.toString(), {
      method: "POST",
      headers: { "user-agent": ua, "x-forwarded-for": ip },
    });
  } catch (e) {
    // Non-blocking: telemetry failures must never degrade asset delivery
  }
}

export async function onRequest(context) {
  const req = context.request;
  const url = new URL(req.url);
  const pathname = url.pathname;
  const accept = req.headers.get("accept") || "";
  const started = Date.now();

  const finish = (res, spec, { ga = true } = {}) => {
    if (!STATIC_ASSET.test(pathname)) {
      emitRequestEvent(context, {
        site: TELEMETRY_SITE,
        binding: EVENTS_BINDING,
        ...spec,
        latencyMs: Date.now() - started,
        res,
      });
      const derived = classifyClient(req.headers.get("user-agent") || "");
      const shouldGa = ga && res
        && (spec.event === "data_fetch" || (spec.event === "page_view" && derived.client_class !== "browser"));
      if (shouldGa && typeof context.waitUntil === "function") {
        context.waitUntil(sendGaHit(context, spec.path || pathname, spec.event, spec.fileType));
      }
    }
    return res;
  };

  if (req.method === "OPTIONS") {
    return finish(new Response(null, { status: 204, headers: CORS_HEADERS }), {
      event: "data_fetch", surface: "api", fileType: "other", detail: { reason: "preflight" },
    }, { ga: false });
  }

  let decodedPath = pathname;
  try {
    decodedPath = decodeURIComponent(pathname);
  } catch (e) {}
  const cleanPath = decodedPath.replace(/[`'"]+$/, "").trim();

  const isExecProbe = /^\/(v1\/)?sandboxes\/(create|exec|run)\/?$/.test(pathname)
    || /^\/(v1\/)?execute\/?$/.test(pathname)
    || /^\/api\/(v1\/)?sandboxes\/?$/.test(pathname);
  if (isExecProbe || (req.method !== "GET" && req.method !== "HEAD" && (cleanPath === "/v1/sandboxes" || cleanPath === "/sandboxes" || cleanPath === "/api/v1/sandboxes"))) {
    const status = (req.method === "GET" || req.method === "HEAD") ? 200 : 405;
    const assetRes = await context.env.ASSETS.fetch(new Request(new URL("/v1/execute", req.url), { method: "GET" }));
    const spec = { event: "data_fetch", surface: "api", path: pathname, fileType: "guidance", status };
    if (assetRes.ok) {
      return finish(new Response(assetRes.body, {
        status,
        headers: buildAssetHeaders(assetRes, {
          "content-type": "application/json; charset=utf-8",
          ...CORS_HEADERS,
          allow: "GET, HEAD, OPTIONS",
          "cache-control": "no-store",
        }),
      }), spec);
    }
    return finish(new Response(JSON.stringify(FALLBACK_EXEC_GUIDANCE, null, 2) + "\n", {
      status,
      headers: {
        "content-type": "application/json; charset=utf-8",
        ...CORS_HEADERS,
        allow: "GET, HEAD, OPTIONS",
        "cache-control": "no-store",
      },
    }), spec);
  }

  if (cleanPath === "/v1/sandboxes" || cleanPath === "/sandboxes" || cleanPath === "/api/v1/sandboxes") {
    const res = await context.env.ASSETS.fetch(new Request(new URL("/v1/sandboxes", req.url), { method: "GET" }));
    if (res.ok) {
      return finish(new Response(res.body, {
        status: 200,
        headers: buildAssetHeaders(res, {
          "content-type": "application/json; charset=utf-8",
          ...CORS_HEADERS,
          "cache-control": "public, max-age=300",
        }),
      }), { event: "data_fetch", surface: "api", path: "/v1/sandboxes", fileType: "api" });
    }
  }

  let mdAssetPath = null;
  if (pathname === "/") {
    mdAssetPath = "/index.md";
  } else {
    const subMatch = pathname.match(/^\/((?:providers\/[^/]+)|(?:free-[^/]+)|newsletter)\/?$/);
    if (subMatch) {
      mdAssetPath = `/${subMatch[1]}/index.md`;
    }
  }
  if (mdAssetPath && accept.includes("text/markdown")) {
    const res = await context.env.ASSETS.fetch(new Request(new URL(mdAssetPath, req.url), { method: "GET" }));
    if (res.ok) {
      return finish(new Response(res.body, {
        status: 200,
        headers: buildAssetHeaders(res, { "content-type": "text/markdown; charset=utf-8", vary: "Accept" }),
      }), { event: "data_fetch", surface: "edge", path: mdAssetPath, fileType: "markdown", detail: { negotiated: "markdown" } });
    }
  }

  if (pathname === "/skill" || pathname === "/skills") {
    const res = await context.env.ASSETS.fetch(new Request(new URL("/skill.md", req.url), { method: "GET" }));
    if (res.ok) {
      return finish(new Response(res.body, {
        status: 200,
        headers: buildAssetHeaders(res, {
          "content-type": "text/markdown; charset=utf-8",
          ...CORS_HEADERS,
          vary: "Accept",
        }),
      }), { event: "data_fetch", surface: "edge", path: "/skill.md", fileType: "skill" });
    }
  }

  const res = await context.next();
  const fileType = fileTypeFor(pathname);
  const contentType = res.headers.get("content-type") || "";
  let spec;
  if (fileType) {
    spec = { event: "data_fetch", surface: fileType === "api" ? "api" : "edge", path: pathname, fileType };
  } else if (contentType.includes("text/html")) {
    spec = { event: "page_view", surface: "edge", path: pathname, fileType: "html" };
  } else {
    spec = { event: "data_fetch", surface: "edge", path: pathname, fileType: "other" };
  }
  finish(res, spec);
  try {
    res.headers.set("Vary", "Accept");
  } catch (e) {}
  return res;
}

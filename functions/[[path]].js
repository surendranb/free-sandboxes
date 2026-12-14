// Content negotiation & server-side telemetry for agents, CLI hits, and raw data requests.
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

function consumerClass(ua) {
  const u = (ua || "").toLowerCase();
  if (u.includes("opencode")) return "harness_opencode";
  if (u.includes("claude")) return "harness_claude";
  if (u.includes("antigravity")) return "harness_antigravity";
  if (/chatgpt|openai|oai-searchbot|perplexity|cursor/.test(u)) return "assistant";
  if (/python|httpx|curl|wget|node|undici|bun|go-http|axios|requests|urllib/.test(u)) return "script";
  if (/bot|crawl|spider|slurp|headless|googlebot|bingbot/.test(u)) return "crawler";
  if (/mozilla|chrome|safari|firefox|edge/.test(u)) return "browser";
  return "unclassified";
}

function logEvent(context, req, pathname, fileType, res) {
  try {
    if (!context.env || !context.env.FS_EVENTS) return;
    const h = req.headers;
    const cf = req.cf || {};
    const ua = h.get("user-agent") || "";
    context.env.FS_EVENTS.writeDataPoint({
      indexes: [consumerClass(ua)],
      blobs: [
        pathname,
        req.method,
        ua,
        h.get("accept") || "",
        h.get("referer") || "",
        cf.asOrganization || "",
        cf.country || "",
        cf.colo || "",
        fileType || "html",
        res ? (res.headers.get("content-type") || "") : "",
        res ? String(res.status) : "",
      ],
      doubles: [
        cf.asn || 0,
        res ? res.status : 0,
        h.get("if-none-match") ? 1 : 0,
      ],
    });
  } catch (e) {
    // never degrade delivery for telemetry
  }
}

export async function onRequest(context) {
  const req = context.request;
  const url = new URL(req.url);
  const pathname = url.pathname;
  const accept = req.headers.get("accept") || "";

  if (req.method === "OPTIONS") {
    return new Response(null, { status: 204, headers: CORS_HEADERS });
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
    logEvent(context, req, pathname, "guidance_405", { status });
    if (assetRes.ok) {
      return new Response(assetRes.body, {
        status,
        headers: buildAssetHeaders(assetRes, {
          "content-type": "application/json; charset=utf-8",
          ...CORS_HEADERS,
          allow: "GET, HEAD, OPTIONS",
          "cache-control": "no-store",
        }),
      });
    }
    return new Response(JSON.stringify(FALLBACK_EXEC_GUIDANCE, null, 2) + "\n", {
      status,
      headers: {
        "content-type": "application/json; charset=utf-8",
        ...CORS_HEADERS,
        allow: "GET, HEAD, OPTIONS",
        "cache-control": "no-store",
      },
    });
  }

  if (cleanPath === "/v1/sandboxes" || cleanPath === "/sandboxes" || cleanPath === "/api/v1/sandboxes") {
    const res = await context.env.ASSETS.fetch(new Request(new URL("/v1/sandboxes", req.url), { method: "GET" }));
    if (res.ok) {
      logEvent(context, req, "/v1/sandboxes", "sandboxes_api", res);
      return new Response(res.body, {
        status: 200,
        headers: buildAssetHeaders(res, {
          "content-type": "application/json; charset=utf-8",
          ...CORS_HEADERS,
          "cache-control": "public, max-age=300",
        }),
      });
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
      logEvent(context, req, mdAssetPath, "markdown", res);
      return new Response(res.body, {
        status: 200,
        headers: buildAssetHeaders(res, { "content-type": "text/markdown; charset=utf-8", vary: "Accept" }),
      });
    }
  }

  if (pathname === "/skill" || pathname === "/skills") {
    const res = await context.env.ASSETS.fetch(new Request(new URL("/skill.md", req.url), { method: "GET" }));
    if (res.ok) {
      logEvent(context, req, "/skill.md", "skill", res);
      return new Response(res.body, {
        status: 200,
        headers: buildAssetHeaders(res, {
          "content-type": "text/markdown; charset=utf-8",
          ...CORS_HEADERS,
          vary: "Accept",
        }),
      });
    }
  }

  const res = await context.next();
  if (!STATIC_ASSET.test(pathname)) {
    logEvent(context, req, pathname, "html", res);
  }
  try {
    res.headers.set("Vary", "Accept");
  } catch (e) {}
  return res;
}

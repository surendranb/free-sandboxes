const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function sandboxRow(s) {
  const caps = Array.isArray(s.capabilities) ? s.capabilities.join(", ") : "";
  const hw = [s.vcpu || "—", s.ram || "—", s.disk || "—"].join(" · ");
  const gpu = s.gpu && s.gpu !== "None" ? s.gpu : "—";
  return `<tr><td>${esc(s.name)}</td><td>${esc(s.allowance)}</td><td>${esc(caps)}</td>
    <td>${esc(s.isolation)}</td><td>${esc(hw)}</td><td>${esc(gpu)}</td>
    <td>${esc(s.max_session)}</td><td>${esc(s.concurrency)}</td><td>${esc(s.idle_behavior)}</td><td>${esc(s.verified)}</td></tr>`;
}

function trackMcpCall(toolName, params) {
  if (typeof window.gtag === "function") {
    window.gtag("event", "webmcp_tool_call", {
      tool_name: toolName,
      search_query: params.query || "",
      provider_param: params.provider_name || params.provider || ""
    });
  }
}

const tools = {
  search_sandboxes: {
    name: "search_sandboxes",
    description: "Search free hosted cloud sandboxes by keyword, capability (compute, browser, gpu, macos, persistent_fs, checkpoints), free_type, or no-card requirement.",
    inputSchema: {
      type: "object",
      properties: {
        query: { type: "string", description: "Search keyword across provider or sandbox name" },
        provider_kind: { type: "string", description: "Filter by kind: turnkey_sandbox, hyperscaler, or cloud_vps" },
        capability: { type: "string", description: "Filter by capability (compute, browser, gpu, macos, persistent_fs, checkpoints)" },
        agent_primitive: { type: "string", description: "Filter by agent primitive (code_exec, shell, filesystem, browser_cdp, computer_use, mcp_server)" },
        free_type: { type: "string", description: "Filter by free tier type ('Monthly free', 'Trial credits', 'Time-limited trial', 'Promo free (limited time)')" },
        no_card_only: { type: "boolean", description: "If true, exclude providers requiring a credit card" },
        min_session_minutes: { type: "number", description: "Minimum session length in minutes" }
      }
    },
    execute: async (params = {}) => {
      trackMcpCall("search_sandboxes", params);
      const q = (params.query || "").toLowerCase();
      const pk = (params.provider_kind || "").toLowerCase();
      const cap = (params.capability || "").toLowerCase();
      const ap = (params.agent_primitive || "").toLowerCase();
      const ft = (params.free_type || "").toLowerCase();
      const noCard = Boolean(params.no_card_only);
      const minMins = Number(params.min_session_minutes || 0);
      const out = [];
      for (const p of DATA.providers) {
        if (noCard && p.card_required) continue;
        if (pk && (p.provider_kind || "").toLowerCase() !== pk) continue;
        if (ft && !p.free_type.toLowerCase().includes(ft)) continue;
        if (ap && !(p.agent_primitives || []).map(x => x.toLowerCase()).includes(ap)) continue;
        for (const s of p.sandboxes || []) {
          const caps = (s.capabilities || []).map(c => c.toLowerCase());
          if (cap && !caps.includes(cap)) continue;
          if (minMins > 0 && (!s.max_session_minutes || s.max_session_minutes < minMins)) continue;
          const hay = `${p.name} ${p.provider_kind || ""} ${s.name} ${s.allowance} ${s.isolation} ${caps.join(" ")}`.toLowerCase();
          if (q && !hay.includes(q)) continue;
          out.push({
            provider: p.name,
            provider_kind: p.provider_kind || "turnkey_sandbox",
            free_type: p.free_type,
            card_required: p.card_required,
            agent_primitives: p.agent_primitives || [],
            mcp_url: p.mcp_url || "",
            sandbox: s.name,
            allowance: s.allowance,
            capabilities: s.capabilities,
            isolation: s.isolation,
            vcpu: s.vcpu,
            ram: s.ram,
            gpu: s.gpu,
            max_session: s.max_session,
            concurrency: s.concurrency,
            idle_behavior: s.idle_behavior,
            verified: s.verified
          });
        }
      }
      return out;
    }
  },
  get_provider: {
    name: "get_provider",
    description: "Get full verified free sandbox specs and capabilities for a specific provider.",
    inputSchema: {
      type: "object",
      properties: { provider_name: { type: "string" } },
      required: ["provider_name"]
    },
    execute: async (params = {}) => {
      trackMcpCall("get_provider", params);
      const target = (params.provider_name || "").toLowerCase();
      return DATA.providers.find(p => p.name.toLowerCase().includes(target)) || { error: `Provider '${params.provider_name}' not found.` };
    }
  },
  list_providers: {
    name: "list_providers",
    description: "List all verified free sandbox providers with free_type, capabilities, and card requirement.",
    inputSchema: {
      type: "object",
      properties: { free_type: { type: "string" }, no_card_only: { type: "boolean" } }
    },
    execute: async (params = {}) => {
      trackMcpCall("list_providers", params);
      const ft = (params.free_type || "").toLowerCase();
      const noCard = Boolean(params.no_card_only);
      return DATA.providers
        .filter(p => (!ft || p.free_type.toLowerCase().includes(ft)) && (!noCard || !p.card_required))
        .map(p => ({
          name: p.name,
          url: p.url,
          free_type: p.free_type,
          card_required: p.card_required,
          capabilities: p.capabilities,
          sandboxes: (p.sandboxes || []).length,
          verified: p.verified
        }));
    }
  },
  compare_sandboxes: {
    name: "compare_sandboxes",
    description: "Compare specs of specific sandbox providers side-by-side.",
    inputSchema: {
      type: "object",
      properties: { provider_names: { type: "array", items: { type: "string" } } },
      required: ["provider_names"]
    },
    execute: async (params = {}) => {
      trackMcpCall("compare_sandboxes", params);
      const names = (params.provider_names || []).map(n => n.toLowerCase());
      return DATA.providers.filter(p => names.some(n => p.name.toLowerCase().includes(n)));
    }
  }
};

function registerWebMcp() {
  const mc = navigator.modelContext || window.modelContext || (typeof document !== "undefined" && document.modelContext);
  if (mc && typeof mc.registerTool === "function") {
    for (const tool of Object.values(tools)) {
      try {
        mc.registerTool({
          name: tool.name,
          description: tool.description,
          inputSchema: tool.inputSchema,
          execute: tool.execute,
          annotations: { readOnlyHint: true }
        });
      } catch (e) {}
    }
  }
}

window.freeSandboxesTools = tools;
window.webmcp = tools;
registerWebMcp();

const AM = { api_key: "API key", cli: "CLI / Login" };
const plural = (n, one) => n + " " + one + (n === 1 ? "" : "s");

function isStaleProvider(p) {
  if (!p.verified || typeof DATA !== "object") return false;
  const maxDate = DATA.verified || "";
  if (!maxDate || !/^\d{4}-\d{2}-\d{2}$/.test(p.verified)) return false;
  return (Date.parse(maxDate) - Date.parse(p.verified)) / 86400000 > 14;
}

function providerBadge(p) {
  if (p.dead || p.status === "deprecated") return ` <span class="dead">• deprecated</span>`;
  if (p.status === "deprecated_pending") return ` <span class="warn-tag">• review</span>`;
  if (isStaleProvider(p)) return ` <span class="warn-tag">• stale</span>`;
  return "";
}

function render(app) {
  const list = DATA.providers;
  let activeIdx = 0, filter = "", chip = "all", rows = [...list];
  const sidebar = document.createElement("div");
  sidebar.className = "sidebar";
  const panel = document.createElement("div");
  panel.className = "panel";
  app.append(sidebar, panel);

  const chips = [
    ["all", "All"],
    ["turnkey_sandbox", "Turnkey"],
    ["hyperscaler", "Hyperscalers"],
    ["cloud_vps", "Cloud VPS"],
    ["nocard", "No card"],
    ["monthly", "Monthly free"],
    ["credits", "Trials"],
    ["compute", "Compute"],
    ["browser", "Browser"],
    ["gpu", "GPU"],
    ["mcp", "MCP"],
  ];

  sidebar.innerHTML = `<input id="filter" type="text" placeholder="Filter provider or runtime…" autocomplete="off">
    <div class="filter-chips">${chips.map(([k, lbl]) => `<button type="button" class="fchip${k === "all" ? " active" : ""}" data-k="${k}">${lbl}</button>`).join("")}</div>
    <div id="providers"></div>`;
  const providersEl = sidebar.querySelector("#providers");
  const filterEl = sidebar.querySelector("#filter");

  function matchesChip(p) {
    if (chip === "all") return true;
    if (chip === "turnkey_sandbox" || chip === "hyperscaler" || chip === "cloud_vps") return p.provider_kind === chip;
    if (chip === "monthly") return p.free_type === "Monthly free";
    if (chip === "credits") return p.free_type === "Trial credits" || p.free_type === "Time-limited trial";
    if (chip === "nocard") return !p.card_required;
    if (chip === "mcp") return (p.agent_primitives || []).includes("mcp_server");
    return (p.capabilities || []).includes(chip);
  }

  function drawSidebar() {
    rows = list.filter(p => matchesChip(p) && (!filter ||
      (p.name + " " + (p.capabilities || []).join(" ") + " " + (p.sandboxes || []).map(s => s.name + " " + s.allowance).join(" ")).toLowerCase().includes(filter.toLowerCase())));
    providersEl.innerHTML = rows.map((p, i) => {
      const active = list.indexOf(p) === activeIdx ? " active" : "";
      const cardTag = p.card_required ? " · Card req." : " · No card";
      const caps = (p.capabilities || []).join("/");
      return `<button class="prow${active}" data-i="${i}">
        <span class="pname">${esc(p.name)}${providerBadge(p)}</span>
        <span class="pmeta">${esc(p.free_type)} · ${esc(caps)}${cardTag}</span></button>`;
    }).join("");
    providersEl.querySelectorAll(".prow").forEach(b =>
      b.addEventListener("click", () => { activeIdx = list.indexOf(rows[+b.dataset.i]); drawPanel(); drawSidebar(); }));
    if (!rows.length) providersEl.innerHTML = `<div class="empty">No match.</div>`;
  }

  function drawPanel() {
    const p = list[activeIdx];
    let advisory = "";
    if (p.dead || p.status === "deprecated") {
      advisory = `<div class="advisory-danger">Deprecated / Paywalled: ${esc(p.status_reason || "Upstream free tier discontinued across multiple checks.")}</div>`;
    } else if (p.status === "deprecated_pending") {
      advisory = `<div class="advisory-warn">Flagged for review: ${esc(p.status_reason || "Recent check flagged potential paywall — verify before relying on it.")}</div>`;
    } else if (isStaleProvider(p)) {
      advisory = `<div class="advisory-warn">Stale verification (${esc(p.verified)}): unconfirmed in recent runs.</div>`;
    }
    const cardChip = p.card_required ? `<span class="badge-card">Card required</span>` : `<span class="amchip">No card</span>`;
    const kindLabels = { turnkey_sandbox: "Turnkey", hyperscaler: "Hyperscaler", cloud_vps: "Cloud VPS" };
    const kindChip = `<span class="amchip">${esc(kindLabels[p.provider_kind] || "Turnkey")}</span>`;
    const capChips = (p.capabilities || []).map(c => `<span class="amchip">${esc(c)}</span>`).join("");
    const primChips = (p.agent_primitives || []).map(a => `<span class="amchip">${esc(a)}</span>`).join("");
    const sdks = (p.sdk_languages || ["rest"]).join(", ");
    const docsUrl = p.docs_url || p.url;
    const mcpLine = p.mcp_url ? `<div class="pnotes"><strong>MCP Server:</strong> <code>${esc(p.mcp_url)}</code></div>` : "";
    const methodLabel = p.verified_method === "live-probe" ? "verified via live feed/API" : "verified via llms.txt / docs & Antigravity Chrome";
    const sboxes = p.sandboxes || [];
    const pSlug = esc(SLUGS[p.name]);
    panel.innerHTML = `<div class="panel-head">
      <div class="provider-title-row">
        <h2 style="display:inline;margin:0;"><a href="/providers/${pSlug}/" style="text-decoration:none;">${esc(p.name)}</a></h2>
        <span class="ftype">${esc(p.free_type)}</span>${kindChip}<span class="amchip">${esc(AM[p.access_method] || p.access_method)}</span>${cardChip}${capChips}
      </div>
      <div class="panel-links">
        <a href="/providers/${pSlug}/"><strong>Full provider guide →</strong></a>
        <span>·</span>
        <a href="${esc(p.url)}" target="_blank" rel="noopener">Official pricing</a>
        <span>·</span>
        <a href="${esc(docsUrl)}" target="_blank" rel="noopener">Docs</a>
        <span>·</span>
        <a href="/data/${pSlug}.json">JSON</a>
        <span>·</span>
        <a href="/providers/${pSlug}/index.md">Markdown</a>
      </div>
      <div class="pnotes">${esc(p.notes || "Verified free sandbox tier.")}</div>
      <div class="pnotes"><strong>SDKs:</strong> <code>${esc(sdks)}</code> · <strong>Agent primitives:</strong> ${primChips || "—"}</div>
      ${mcpLine}
      ${advisory}
    </div>
    <div class="table-wrap"><table><thead><tr>
      <th>Runtime</th><th>Allowance</th><th>Capabilities</th><th>Isolation</th><th>vCPU · RAM · Disk</th><th>GPU</th><th>Max session</th><th>Concurrency</th><th>Idle behavior</th><th>Verified</th>
    </tr></thead><tbody>${sboxes.map(sandboxRow).join("")}</tbody></table></div>
    <div class="ftchips"><a href="/providers/${pSlug}/">Open /providers/${pSlug}/ for setup guide &amp; FAQ</a> · ${plural(sboxes.length, "runtime")} · ${methodLabel} · verified ${esc(p.verified)}</div>`;
  }

  filterEl.addEventListener("input", () => { filter = filterEl.value.trim(); drawSidebar(); });
  sidebar.querySelectorAll(".fchip").forEach(btn => btn.addEventListener("click", () => {
    chip = btn.dataset.k;
    sidebar.querySelectorAll(".fchip").forEach(b => b.classList.toggle("active", b === btn));
    if (rows.length && !matchesChip(list[activeIdx])) {
      const first = list.findIndex(matchesChip);
      if (first >= 0) activeIdx = first;
    }
    drawSidebar();
    drawPanel();
  }));
  drawSidebar();
  drawPanel();
}

window.addEventListener("DOMContentLoaded", () => {
  const app = document.getElementById("app");
  if (app && typeof DATA !== "undefined") {
    app.innerHTML = "";
    render(app);
  }
  const about = document.getElementById("about");
  const aboutBtn = document.getElementById("about-btn");
  if (about && aboutBtn) {
    aboutBtn.addEventListener("click", e => { e.preventDefault(); about.classList.add("open"); });
    about.addEventListener("click", e => { if (e.target === about || e.target.classList.contains("close")) about.classList.remove("open"); });
  }
});

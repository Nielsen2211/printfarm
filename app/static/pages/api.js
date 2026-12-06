// Settings → API: keys for other programs (webshop, spreadsheet, script) and copy-paste examples for /api/v1.
import "../lang/da/api.js";
import { registerPage } from "../router.js";
import { $, $$, act, api, confirmModal, esc, icon, pageHead, toast } from "../ui.js";
import { closeModal, openModal } from "../modal.js";
import { LOCALE, t } from "../i18n.js";

const SCOPE = { read: t("Read only"), write: t("Read and change") };
const when = (ts) => ts ? new Date(ts * 1000).toLocaleString(LOCALE, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : t("Never");

async function copy(text) {
  try { await navigator.clipboard.writeText(text); toast(t("Copied"), "ok"); }
  catch { toast(t("Select the text and copy it by hand"), "err"); }
}

// The examples use this PrintFarm's own address, so they work when pasted.
function examples(base, key) {
  const k = key || "pf_YOUR_KEY";
  return {
    curl: {
      label: "curl",
      text: t("In a terminal (Mac, Linux, or Windows PowerShell with curl.exe)."),
      code: `# ${t("Status of all printers")}
curl -H "Authorization: Bearer ${k}" ${base}/api/v1/printers

# ${t("Upload a file and queue 3 copies")}
curl -H "Authorization: Bearer ${k}" -F file=@hook.3mf -F copies=3 ${base}/api/v1/files

# ${t("Queue 5 more copies of file 12")}
curl -H "Authorization: Bearer ${k}" -H "Content-Type: application/json" \\
     -d '{"file_id": 12, "copies": 5, "reference": "order-1001"}' ${base}/api/v1/queue`,
    },
    python: {
      label: "Python",
      text: t("Needs the requests package: pip install requests"),
      code: `import requests

BASE = "${base}/api/v1"
HEADERS = {"Authorization": "Bearer ${k}"}

for p in requests.get(f"{BASE}/printers", headers=HEADERS).json():
    print(p["name"], p["status"], p["progress"])

# ${t("A webshop order (business module): products by SKU, sent to the queue if not in stock")}
order = {"number": "1001", "channel": "Webshop", "customer": "Anna Jensen",
         "lines": [{"sku": "HOOK-4", "qty": 2}], "produce": True}
r = requests.post(f"{BASE}/orders", json=order, headers=HEADERS)
print(r.status_code, r.json()["state"])`,
    },
    js: {
      label: "JavaScript",
      text: t("For Node.js 18+ or a server-side script. Never put a key in a public web page."),
      code: `const BASE = "${base}/api/v1";
const headers = { Authorization: "Bearer ${k}", "Content-Type": "application/json" };

const printers = await (await fetch(\`\${BASE}/printers\`, { headers })).json();
console.log(printers.filter((p) => p.needs).map((p) => \`\${p.name}: \${p.needs}\`));

await fetch(\`\${BASE}/queue\`, { method: "POST", headers,
  body: JSON.stringify({ file_id: 12, copies: 2, priority: 1 }) });`,
    },
    excel: {
      label: "Excel",
      text: t("Data → Get Data → From Web → Advanced. Paste the address, and add the header below. Choose Refresh to update."),
      code: `URL:     ${base}/api/v1/printers?format=csv
Header:  Authorization
Value:   Bearer ${k}

${t("Other tables:")}
${base}/api/v1/jobs?format=csv
${base}/api/v1/queue?format=csv
${base}/api/v1/orders?format=csv`,
    },
  };
}

const ENDPOINTS = [
  ["GET", "/api/v1", "Check the key; a short summary of the farm"],
  ["GET", "/api/v1/printers", "All printers with live status, job, progress and time left"],
  ["POST", "/api/v1/printers/{id}/pause", "Also resume, cancel and clear-plate"],
  ["GET", "/api/v1/jobs", "Print history (?since=, ?printer_id=)"],
  ["GET", "/api/v1/files", "Print files in the library"],
  ["POST", "/api/v1/files", "Upload a print file, optionally queue copies"],
  ["GET", "/api/v1/queue", "The print queue (?status=active|done|all)"],
  ["POST", "/api/v1/queue", "Add a job to the queue"],
  ["DELETE", "/api/v1/queue/{id}", "Remove a job from the queue"],
  ["GET", "/api/v1/products", "Products and stock (business module)"],
  ["GET", "/api/v1/orders", "Orders (business module)"],
  ["POST", "/api/v1/orders", "Create an order; the same number twice makes no duplicate"],
];

registerPage({
  id: "api", title: "API", icon: "grid", nav: false, order: 92,
  match: /^api$/,
  render(main) {
    let alive = true, tab = "curl", fresh = null;
    const base = location.origin;
    const draw = async () => {
      const keys = await act(() => api("/api/apikeys"));
      if (!alive || !keys) return;
      const ex = examples(base, fresh?.key);
      main.innerHTML = pageHead(t("API for other programs"),
        t("Let a webshop, a spreadsheet or your own script read printer status and add print jobs and orders."),
        `<a class="btn ghost" href="#/settings">${icon("back")}${t("Settings")}</a>`) +
        `<div class="stack api-page" style="max-width:900px">
        ${fresh ? `<section class="card pad-lg"><div class="alert ok">${icon("check")}<span>${t("Your new key. Copy it now: it is only shown this once.")}</span></div>
          <div class="url-row" style="margin-top:.8rem"><code class="api-key">${esc(fresh.key)}</code>
          <button class="btn sm primary" data-copy="${esc(fresh.key)}">${icon("copy")}${t("Copy")}</button></div>
          <p class="hint">${t("The examples below now use this key.")}</p></section>` : ""}
        <section class="panel">
          <div class="section-head" style="padding:1.1rem 1.4rem .4rem"><h2>${t("API keys")}</h2><span class="spacer"></span>
            <button class="btn sm primary" id="newkey">${icon("plus")}${t("New key")}</button></div>
          ${keys.length ? `<div class="table-wrap"><table><thead><tr><th>${t("Name")}</th><th>${t("Key")}</th><th>${t("Can")}</th>
            <th>${t("Last used")}</th><th></th></tr></thead><tbody>${keys.map((k) => `<tr>
            <td><strong>${esc(k.name)}</strong></td><td><code>${esc(k.prefix)}…</code></td>
            <td><span class="tag ${k.scope === "write" ? "accent" : ""}">${SCOPE[k.scope] || esc(k.scope)}</span></td>
            <td class="muted">${when(k.last_used_at)}${k.last_ip ? ` · ${esc(k.last_ip)}` : ""}</td>
            <td style="text-align:right"><button class="btn sm danger-ghost" data-del="${k.id}" data-name="${esc(k.name)}">${icon("trash")}${t("Delete")}</button></td></tr>`).join("")}
            </tbody></table></div>`
          : `<p class="muted" style="padding:0 1.4rem 1.2rem;margin:0">${t("No keys yet. Make one for each program, so you can stop one without the others.")}</p>`}
        </section>
        <section class="card pad-lg">
          <h2>${t("Try it")}</h2>
          <p class="muted" style="margin:.3rem 0 .8rem">${t("Copy an example. Send the key in the Authorization header with every call.")}</p>
          <div class="segmented" role="tablist">${Object.entries(ex).map(([id, e]) =>
            `<button data-tab="${id}" aria-pressed="${id === tab}">${esc(e.label)}</button>`).join("")}</div>
          <p class="hint" style="margin:.8rem 0 .4rem">${esc(ex[tab].text)}</p>
          <div class="api-code"><pre>${esc(ex[tab].code)}</pre>
            <button class="btn sm" data-copy-code>${icon("copy")}${t("Copy")}</button></div>
        </section>
        <section class="panel">
          <div class="section-head" style="padding:1.1rem 1.4rem .4rem"><h2>${t("What it can do")}</h2><span class="spacer"></span>
            <a class="btn sm ghost" href="/api/v1/openapi.json" target="_blank" rel="noopener">${icon("download")}OpenAPI</a></div>
          <div class="table-wrap"><table class="api-endpoints"><tbody>${ENDPOINTS.map(([m, p, d]) => `<tr>
            <td><span class="tag ${m === "GET" ? "" : "accent"}">${m}</span></td><td><code>${esc(p)}</code></td><td>${esc(t(d))}</td></tr>`).join("")}
          </tbody></table></div>
          <p class="hint" style="padding:0 1.4rem 1.2rem;margin:.6rem 0 0">${t("Lists can be read as a spreadsheet with ?format=csv. Answers are JSON, times in seconds.")}</p>
        </section>
        <section class="card pad-lg">
          <h2>${t("Keep it safe")}</h2>
          <ul class="api-tips">
            <li>${t("A key works like a password. Keep it in the program that uses it, never in a public web page.")}</li>
            <li>${t("Pick Read only for spreadsheets and dashboards. Only programs that add jobs or orders need Read and change.")}</li>
            <li>${t("The program must reach this computer: run it at home, or connect it with Tailscale. Do not open a port on your router.")}</li>
            <li>${t("Turn on HTTPS under Access, so keys are not sent in plain text on your network.")}</li>
          </ul>
        </section></div>`;
      bind();
    };

    const bind = () => {
      $("#newkey", main).onclick = () => {
        openModal(`<h2>${t("New API key")}</h2><div class="form">
          <div class="field"><label for="k-name">${t("Name")}</label><input id="k-name" maxlength="60" placeholder="${esc(t("e.g. Webshop"))}"></div>
          <div class="field"><label>${t("What may it do?")}</label><div class="choices two-choices">
            <button class="choice" data-scope="read" aria-pressed="true"><span class="check">${icon("check")}</span><span class="choice-icon">${icon("eye")}</span>
              <strong>${SCOPE.read}</strong><p>${t("See printers, the queue, history and orders.")}</p></button>
            <button class="choice" data-scope="write" aria-pressed="false"><span class="check">${icon("check")}</span><span class="choice-icon">${icon("edit")}</span>
              <strong>${SCOPE.write}</strong><p>${t("Also add files, jobs and orders, and pause or stop printers.")}</p></button>
          </div></div></div>
          <div class="btn-row end"><button class="btn ghost" data-close>${t("Cancel")}</button><button class="btn primary" id="k-ok">${t("Make key")}</button></div>`);
        let scope = "read";
        $$("[data-scope]").forEach((b) => b.onclick = () => {
          scope = b.dataset.scope;
          $$("[data-scope]").forEach((x) => x.setAttribute("aria-pressed", x === b));
        });
        $("[data-close]").onclick = closeModal;
        $("#k-name").focus();
        $("#k-ok").onclick = () => act(async () => {
          fresh = await api("/api/apikeys", { method: "POST", body: { name: $("#k-name").value.trim(), scope } });
          closeModal(); await draw();
        }, t("Key made"));
      };
      $$("[data-del]", main).forEach((b) => b.onclick = async () => {
        if (!(await confirmModal(t("Delete the key {name}?", { name: b.dataset.name }),
          t("Programs that use it stop working right away."), t("Delete"), true))) return;
        if (await act(() => api(`/api/apikeys/${b.dataset.del}`, { method: "DELETE" }), t("Key deleted"))) {
          if (fresh && String(fresh.id) === b.dataset.del) fresh = null;
          draw();
        }
      });
      $$("[data-tab]", main).forEach((b) => b.onclick = () => { tab = b.dataset.tab; draw(); });
      $$("[data-copy]", main).forEach((b) => b.onclick = () => copy(b.dataset.copy));
      $("[data-copy-code]", main).onclick = () => copy(examples(base, fresh?.key)[tab].code);
    };

    main.innerHTML = pageHead(t("API for other programs")) + `<div class="spinner"></div>`;
    draw();
    return () => { alive = false; fresh = null; };
  },
});

// More people with their own login (Settings → Access → People) and the "My login" page for them.
// The owner adds someone with a username, a password and a role; the server decides what each role may do
// (app/auth/roles.py). With nobody added, the People card is one short line, and nothing else changes.
import "./lang/da/auth.js";
import { $, $$, act, api, confirmModal, esc, icon, pageHead } from "./ui.js";
import { LOCALE, t } from "./i18n.js";
import { moduleOn } from "./store.js";
import { closeModal, openModal } from "./modal.js";
import { registerPage } from "./router.js";
import { registerDashboardSection } from "./extensions.js";
import { me } from "./role.js";

export const ROLES = {
  owner: { icon: "shield", label: () => t("Owner"), text: () => t("Can do everything, also add people and change settings.") },
  operator: { icon: "printer", label: () => t("Operator"), text: () => t("Can start and stop prints, clear plates, and use the queue, files and spools.") },
  viewer: { icon: "eye", label: () => t("View only"), text: () => t("Can see the printers, cameras and the queue, but not change anything.") },
};

const when = (ts) => ts ? new Date(ts * 1000).toLocaleDateString(LOCALE, { day: "numeric", month: "short" }) : "";

/** The People card on the Access page. `auth` is the login status; `redraw` draws the page again. */
export function peopleSection(auth, data) {
  const users = data?.users || [];
  const rows = users.length ? `<div class="devices">
      <div class="device-row"><span class="ti">${icon("shield")}</span>
        <div class="txt"><strong>${esc(data.owner || "")}</strong>${auth.is_main_owner ? ` <span class="tag accent">${t("You")}</span>` : ""}
          <span>${ROLES.owner.label()}</span></div></div>
      ${users.map((u) => `<div class="device-row"><span class="ti">${icon(ROLES[u.role]?.icon || "users")}</span>
        <div class="txt"><strong>${esc(u.username)}</strong>${!auth.is_main_owner && u.username === auth.username ? ` <span class="tag accent">${t("You")}</span>` : ""}
          <span>${ROLES[u.role]?.label() || esc(u.role)}${u.last_login ? ` · ${t("last logged in {when}", { when: when(u.last_login) })}` : ` · ${t("not logged in yet")}`}</span></div>
        <button class="btn sm ghost" data-person="${u.id}">${icon("edit")}${t("Change")}</button></div>`).join("")}</div>`
    : `<p class="muted people-none">${t("Only you can log in. Give a colleague or family member their own login, and choose what they may do.")}</p>`;
  return `<section class="panel people">
    <div class="section-head devices-head"><h2>${t("People")}</h2><span class="spacer"></span>
      <button class="btn sm" id="addperson">${icon("plus")}${t("Add a person")}</button></div>
    ${rows}</section>`;
}

const roleField = (current) => `<div class="field"><label>${t("What may they do?")}</label><div class="role-opts" role="radiogroup">
  ${Object.entries(ROLES).map(([k, r]) => `<label class="role-opt"><input type="radio" name="role" value="${k}" ${k === current ? "checked" : ""}>
    <span class="role-ico">${icon(r.icon)}</span><span><strong>${r.label()}</strong><small>${r.text()}</small></span></label>`).join("")}</div></div>`;

const pickedRole = () => $("input[name=role]:checked")?.value || "viewer";

/** Wire up the People card. */
export function bindPeople(main, auth, data, redraw, askUsername) {
  const add = $("#addperson", main);
  if (add) add.onclick = () => {
    if (!auth.username) {
      // the owner logs in with the password alone: a username is needed to tell people apart
      askUsername(t("Give yourself a username first, so Spoolmill can tell you apart."));
      return;
    }
    openModal(`<h2>${t("Add a person")}</h2><form class="form" onsubmit="return false">
        <div class="field"><label for="p-user">${t("Username")}</label>
          <input id="p-user" maxlength="40" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="${t("E.g. their first name")}"></div>
        <div class="field"><label for="p-pw">${t("Password")}</label><input id="p-pw" type="text" autocomplete="off" spellcheck="false" minlength="${auth.min_length}">
          <span class="hint">${t("At least {n} characters. Give it to them; they can change it themselves.", { n: auth.min_length })}</span></div>
        ${roleField("operator")}</form>
      ${moduleOn("inhouse") ? `<p class="hint">${t("Colleagues who only request parts don't need this: they sign up on the request page.")}</p>` : ""}
      <div class="btn-row end"><button class="btn ghost" data-close>${t("Cancel")}</button><button class="btn primary" id="p-ok">${t("Add")}</button></div>`);
    $("[data-close]").onclick = closeModal;
    setTimeout(() => $("#p-user")?.focus(), 30);
    $("#p-ok").onclick = () => act(async () => {
      await api("/api/auth/users", { method: "POST", body: { username: $("#p-user").value, password: $("#p-pw").value, role: pickedRole() } });
      closeModal(); await redraw();
    }, t("Added. They can log in now."));
  };
  $$("[data-person]", main).forEach((b) => b.onclick = () => {
    const u = data.users.find((x) => x.id === +b.dataset.person);
    if (!u) return;
    const self = !auth.is_main_owner && u.username === auth.username;
    openModal(`<h2>${esc(u.username)}</h2><form class="form" onsubmit="return false">
        ${self ? `<p class="muted">${t("You can't change your own role.")}</p>` : roleField(u.role)}
        <details class="more"><summary>${t("Forgot the password? Give them a new one")}</summary>
          <div class="field"><label for="p-pw">${t("New password")}</label><input id="p-pw" type="text" autocomplete="off" spellcheck="false"></div></details></form>
      <div class="btn-row end">${self ? "" : `<button class="btn danger-ghost" id="p-del" style="margin-right:auto">${icon("trash")}${t("Remove")}</button>`}
        <button class="btn ghost" data-close>${t("Cancel")}</button><button class="btn primary" id="p-ok">${t("Save")}</button></div>`);
    $("[data-close]").onclick = closeModal;
    $("#p-ok").onclick = () => act(async () => {
      const body = {};
      if (!self) body.role = pickedRole();
      const pw = $("#p-pw").value;
      if (pw) body.password = pw;
      await api(`/api/auth/users/${u.id}`, { method: "PUT", body });
      closeModal(); await redraw();
    }, t("Saved"));
    if ($("#p-del")) $("#p-del").onclick = async () => {
      closeModal();
      if (!(await confirmModal(t("Remove {name}?", { name: u.username }), t("They are logged out at once and can no longer log in."), t("Remove"), true))) return;
      if (await act(() => api(`/api/auth/users/${u.id}`, { method: "DELETE" }), t("Removed"))) redraw();
    };
  });
}

// ---------------------------------------------------------------- for people the owner added
registerDashboardSection({
  id: "viewonly", order: -20,
  render(el) {
    if (me.role !== "viewer") return;
    el.innerHTML = `<p class="viewonly-note">${icon("eye")}${t("You can look, but not change anything.")}</p>`;
  },
});

registerPage({
  id: "account", title: "My login", icon: "users", order: 90, when: () => me.role !== "owner",
  match: /^account$/,
  render(main) {
    let alive = true;
    const draw = async () => {
      const [st, sessions] = await Promise.all([api("/api/auth/status"), api("/api/auth/sessions").catch(() => [])]);
      if (!alive) return;
      const role = ROLES[st.role] || ROLES.viewer;
      main.innerHTML = pageHead(t("My login")) + `<div class="stack" style="max-width:760px">
        <section class="card pad-lg"><div class="row" style="flex-wrap:wrap;gap:1rem">
          <span class="big-ico ok">${icon(role.icon)}</span>
          <div style="flex:1;min-width:220px"><h2>${t("You log in as {name}", { name: esc(st.username || "") })}</h2>
            <p class="muted" style="margin:.3rem 0 0"><b>${role.label()}</b>. ${role.text()}</p>
            <p class="hint" style="margin:.4rem 0 0">${t("Only the owner can change what you may do.")}</p></div>
          <div class="btn-row"><button class="btn view-ok" id="chpw">${icon("edit")}${t("Change password")}</button>
            <button class="btn ghost view-ok" id="lo">${icon("logout")}${t("Log out")}</button></div></div></section>
        <section class="panel"><div class="section-head devices-head"><h2>${t("Logged-in devices")}</h2></div>
          <div class="devices">${sessions.map((s) => `<div class="device-row">
            <span class="ti">${icon(/iPhone|Android|iPad/.test(s.device) ? "phone" : "monitor")}</span>
            <div class="txt"><strong>${esc(s.device)}</strong>${s.current ? ` <span class="tag accent">${t("This device")}</span>` : ""}
              <span>${esc(s.ip || "")}</span></div>
            ${s.current ? "" : `<button class="btn sm ghost view-ok" data-rev="${s.id}">${t("Log out")}</button>`}</div>`).join("")}</div></section></div>`;
      const { logout, passwordFields } = await import("./auth.js");
      $("#lo", main).onclick = logout;
      $("#chpw", main).onclick = () => {
        openModal(`<h2>${t("Change password")}</h2><div class="form" id="m-pw"></div>
          <p class="hint">${t("Your other devices are logged out and must log in with the new password.")}</p>
          <div class="btn-row end"><button class="btn ghost" data-close>${t("Cancel")}</button><button class="btn primary" id="m-ok">${t("Save password")}</button></div>`);
        const f = passwordFields($("#m-pw"), { current: true });
        $("[data-close]").onclick = closeModal;
        $("#m-ok").onclick = () => act(async () => {
          const pw = f.check();
          await api("/api/auth/password", { method: "POST", body: { new: pw, current: f.current() } });
          closeModal(); await draw();
        }, t("Password changed"));
      };
      $$("[data-rev]", main).forEach((b) => b.onclick = async () => {
        if (await act(() => api(`/api/auth/sessions/${b.dataset.rev}`, { method: "DELETE" }), t("Device logged out"))) draw();
      });
    };
    main.innerHTML = pageHead(t("My login")) + `<div class="spinner"></div>`;
    draw();
    return () => { alive = false; };
  },
});

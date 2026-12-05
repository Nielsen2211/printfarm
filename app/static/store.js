// Live app state shared by all pages: printers, settings and modules.
//   import { store, subscribe, onMessage } from "../store.js";
//   subscribe(() => ...)            called after any printer/settings change
//   onMessage("queue.update", fn)   receive your own broadcast messages from the server
import { api } from "./ui.js";

export const store = {
  printers: new Map(),   // id -> printer view (see PrinterManager.printer_view)
  settings: {},          // see app/settings.py DEFAULTS; modules.<id>: bool
  modules: [],           // [{id, name, description, enabled, ready, icon}]
  connected: false,
};

const subs = new Set();
const handlers = new Map();
export const subscribe = (fn) => (subs.add(fn), () => subs.delete(fn));
export const onMessage = (type, fn) => {
  if (!handlers.has(type)) handlers.set(type, new Set());
  handlers.get(type).add(fn);
  return () => handlers.get(type).delete(fn);
};
export function notify() { subs.forEach((fn) => { try { fn(); } catch (e) { console.error(e); } }); }

export const printersList = () => [...store.printers.values()];
export const moduleOn = (id) => !!store.settings[`modules.${id}`];
export const profile = () => store.settings.profile || "hobby";
export const placements = () => [...new Set(printersList().map((p) => p.group).filter(Boolean))].sort();

export async function loadAll() {
  const [printers, settings, modules] = await Promise.all([api("/api/printers"), api("/api/settings"), api("/api/modules")]);
  store.printers = new Map(printers.map((p) => [p.id, p]));
  store.settings = settings;
  store.modules = modules;
}

export async function reloadSettings() {
  const [settings, modules] = await Promise.all([api("/api/settings"), api("/api/modules")]);
  store.settings = settings;
  store.modules = modules;
  notify();
}

export function connectLive(onStatus) {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onopen = () => { store.connected = true; onStatus?.(true); };
  ws.onclose = (ev) => {
    store.connected = false; onStatus?.(false);
    if (ev.code === 4401) { window.dispatchEvent(new Event("pf:login-required")); return; }  // logged out
    setTimeout(() => connectLive(onStatus), 2000);
  };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === "snapshot") store.printers = new Map(msg.printers.map((p) => [p.id, p]));
    else if (msg.type === "update") {
      msg.printers.forEach((p) => store.printers.set(p.id, p));
      (msg.removed || []).forEach((id) => store.printers.delete(id));
    } else if (msg.type === "settings") {
      store.settings = msg.settings;
      api("/api/modules").then((m) => { store.modules = m; notify(); }).catch(() => {});
    }
    handlers.get(msg.type)?.forEach((fn) => fn(msg));
    if (["snapshot", "update", "settings"].includes(msg.type)) notify();
  };
}

// Web Push in the browser: lets this phone or computer get PrintFarm's messages straight from the PrintFarm app,
// with no extra app or account. Used by the Notifications page, the setup guide and the colleague request page.
// The service worker (/sw.js) shows the messages. Needs an https address (or localhost); on iPhone and iPad the
// page must first be added to the home screen (iOS 16.4 or newer).
import { t } from "./i18n.js";

const ua = navigator.userAgent;
export const isIOS = /iPhone|iPad|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const standalone = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;

// "ok" | "insecure" (http address) | "ios-home" (add to home screen first) | "unsupported" | "denied"
export function pushState() {
  if (!window.isSecureContext) return "insecure";
  if (isIOS && !standalone()) return "ios-home";
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) return "unsupported";
  if (Notification.permission === "denied") return "denied";
  return "ok";
}

// One short sentence on what to do when pushState() is not "ok".
export function pushHelp(state) {
  return {
    insecure: t("Messages need PrintFarm's secure address (starting with https://). Open PrintFarm on the phone through your Tailscale address or public link, and turn them on there."),
    "ios-home": t("On iPhone: tap Share, then <b>Add to Home Screen</b>. Open PrintFarm from the home screen and turn messages on there."),
    unsupported: t("This browser can't show messages from web apps. Use Safari on iPhone, or Chrome, Edge or Firefox."),
    denied: t("Messages are blocked for this site in the browser. Allow notifications for it in the browser's settings and try again."),
  }[state] || "";
}

// A name for this device, e.g. "iPhone" or "Android", shown in the list of recipients.
export function deviceName() {
  if (/iPhone/.test(ua)) return "iPhone";
  if (isIOS) return "iPad";
  if (/Android/.test(ua)) return t("Android phone");
  return t("This computer");
}

async function registration() {
  const reg = await navigator.serviceWorker.getRegistration("/") || await navigator.serviceWorker.register("/sw.js");
  await navigator.serviceWorker.ready;
  return reg;
}

function keyBytes(b64) {
  const s = atob(b64.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (b64.length % 4)) % 4));
  return Uint8Array.from(s, (c) => c.charCodeAt(0));
}

// Ask for permission (must run from a tap) and subscribe. Returns {endpoint, p256dh, auth} or throws an Error
// with a text for the user.
export async function subscribePush(publicKey) {
  const state = pushState();
  if (state !== "ok") throw new Error(pushHelp(state).replace(/<[^>]+>/g, ""));
  const perm = await Notification.requestPermission();
  if (perm !== "granted") throw new Error(t("You didn't allow messages. Press the button again and choose Allow."));
  const reg = await registration();
  let sub = await reg.pushManager.getSubscription();
  const key = keyBytes(publicKey);
  if (sub) {
    // made with another PrintFarm key (e.g. after moving to a new computer): start over
    const old = sub.options?.applicationServerKey && new Uint8Array(sub.options.applicationServerKey);
    if (old && (old.length !== key.length || old.some((b, i) => b !== key[i]))) { await sub.unsubscribe(); sub = null; }
  }
  sub = sub || await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
  const j = sub.toJSON();
  return { endpoint: j.endpoint, p256dh: j.keys.p256dh, auth: j.keys.auth };
}

// The push address of this browser, if it is subscribed (to tell "this device" apart in a list).
export async function currentEndpoint() {
  if (pushState() !== "ok" || Notification.permission !== "granted") return null;
  const reg = await navigator.serviceWorker.getRegistration("/");
  return (await reg?.pushManager.getSubscription())?.endpoint || null;
}

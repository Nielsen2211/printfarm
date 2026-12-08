// The one currency every price in the app is shown in (setting "currency", an ISO code; see app/currency.py).
// Picked in the setup guide (guessed from the browser's region) and under Settings.
import { t, LOCALE } from "./i18n.js";
import { esc } from "./ui.js";

// code -> [symbol, symbol before the amount]. Same list as app/currency.py.
export const CURRENCIES = {
  DKK: ["kr", false], SEK: ["kr", false], NOK: ["kr", false], ISK: ["kr", false], EUR: ["€", false], GBP: ["£", true],
  USD: ["$", true], CAD: ["CA$", true], AUD: ["A$", true], NZD: ["NZ$", true], CHF: ["CHF", false], PLN: ["zł", false],
  CZK: ["Kč", false], HUF: ["Ft", false], RON: ["lei", false], BGN: ["лв", false], TRY: ["₺", true], UAH: ["₴", false],
  JPY: ["¥", true], CNY: ["¥", true], KRW: ["₩", true], INR: ["₹", true], BRL: ["R$", true], MXN: ["MX$", true],
  ZAR: ["R", true], SGD: ["S$", true], HKD: ["HK$", true], ILS: ["₪", true],
};
const BEFORE = new Set(Object.values(CURRENCIES).filter(([, b]) => b).map(([s]) => s));

/** "12,50 kr", "€" after too ("12,50 €"), "$12.50" before. num is an already formatted number. */
export const withSymbol = (num, sym) => !sym ? num : BEFORE.has(sym)
  ? (num.startsWith("-") ? `-${sym}${num.slice(1)}` : `${sym}${num}`) : `${num} ${sym}`;

const EURO = "AT BE CY DE EE ES FI FR GR HR IE IT LT LU LV MT NL PT SI SK";
const REGION = {
  DK: "DKK", GL: "DKK", FO: "DKK", SE: "SEK", NO: "NOK", IS: "ISK", GB: "GBP", US: "USD", CA: "CAD", AU: "AUD", NZ: "NZD",
  CH: "CHF", LI: "CHF", PL: "PLN", CZ: "CZK", HU: "HUF", RO: "RON", BG: "BGN", TR: "TRY", UA: "UAH", JP: "JPY", CN: "CNY",
  KR: "KRW", IN: "INR", BR: "BRL", MX: "MXN", ZA: "ZAR", SG: "SGD", HK: "HKD", IL: "ILS",
  ...Object.fromEntries(EURO.split(" ").map((c) => [c, "EUR"])),
};
// when the browser language has no region ("en", "da"): the time zone says where you are
const ZONE = { Copenhagen: "DK", Stockholm: "SE", Oslo: "NO", Reykjavik: "IS", London: "GB", Dublin: "IE", Zurich: "CH",
  Warsaw: "PL", Prague: "CZ", Budapest: "HU", Bucharest: "RO", Sofia: "BG", Istanbul: "TR", Kyiv: "UA", Kiev: "UA",
  Tokyo: "JP", Shanghai: "CN", Seoul: "KR", Kolkata: "IN", Calcutta: "IN", Sao_Paulo: "BR", Mexico_City: "MX",
  Johannesburg: "ZA", Singapore: "SG", Hong_Kong: "HK", Jerusalem: "IL", Auckland: "NZ", Faroe: "FO" };

/** A sensible currency for a new install: the browser's region, else its time zone, else the app language. */
export function guessCurrency(nav = navigator, zone = Intl.DateTimeFormat().resolvedOptions().timeZone || "", appLang = "en") {
  for (const l of [...(nav.languages || []), nav.language].filter(Boolean)) {
    const region = l.split(/[-_]/)[1]?.toUpperCase();
    if (region && REGION[region]) return REGION[region];
  }
  const [area, city = ""] = zone.split("/");
  const byZone = REGION[ZONE[city]];
  if (byZone) return byZone;
  if (area === "Europe") return "EUR";
  if (area === "America") return "USD";
  if (area === "Australia") return "AUD";
  return appLang === "da" ? "DKK" : "EUR";
}

function currencyName(code) {
  try {
    const n = new Intl.DisplayNames([LOCALE], { type: "currency" }).of(code);
    return n[0].toUpperCase() + n.slice(1);  // "dansk krone" -> "Dansk krone"
  } catch { return code; }
}

/** "Danish krone (kr) · DKK" */
export function currencyLabel(c) {
  const sym = CURRENCIES[c]?.[0];
  const name = currencyName(c);
  return `${name}${sym && sym !== name ? ` (${sym})` : ""}${name === c ? "" : ` · ${c}`}`;
}

/** <select> of currencies, "Danish krone (kr)". The value is the code. */
export function currencySelect(id, value) {
  const codes = Object.keys(CURRENCIES);
  if (value && !codes.includes(value)) codes.unshift(value);  // an old free-text currency stays pickable
  const sorted = codes.sort((a, b) => currencyName(a).localeCompare(currencyName(b), LOCALE));
  return `<select id="${id}" name="${id}" aria-label="${t("Currency")}">${sorted.map((c) => `<option value="${esc(c)}" ${c === value ? "selected" : ""}>${esc(currencyLabel(c))}</option>`).join("")}</select>`;
}

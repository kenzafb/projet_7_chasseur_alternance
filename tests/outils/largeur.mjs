// tests/outils/largeur.mjs (D286) : chaque page, à chaque largeur, dans Chrome sans tête,
// piloté par son protocole de débogage (Node 22 : WebSocket et fetch intégrés, aucune dépendance).
// Entrée (argv[2], JSON) : {chrome, base, cookie: {name, value}, pages, largeurs}.
// Sortie (stdout, JSON) : [{page, largeur, scroll, client, depassent: [...]}].
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const cfg = JSON.parse(process.argv[2]);
const profil = mkdtempSync(join(tmpdir(), "largeur-"));
const chrome = spawn(cfg.chrome, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-gpu", "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
const fin = code => { try { chrome.kill("SIGKILL"); } catch {} try { rmSync(profil, { recursive: true, force: true }); } catch {} process.exit(code); };
setTimeout(() => { console.error("délai dépassé"); fin(2); }, 90000);

const wsUrl = await new Promise((ok, ko) => {
  let tampon = "";
  chrome.stderr.on("data", d => { tampon += d; const m = tampon.match(/DevTools listening on (ws:\S+)/); if (m) ok(m[1]); });
  chrome.on("exit", () => ko(new Error("Chrome s'est arrêté")));
});
const ws = new WebSocket(wsUrl);
await new Promise(ok => ws.addEventListener("open", ok, { once: true }));
let n = 0; const attente = new Map(); const evenements = [];
ws.addEventListener("message", m => {
  const d = JSON.parse(m.data);
  if (d.id && attente.has(d.id)) { attente.get(d.id)(d); attente.delete(d.id); } else evenements.push(d);
});
const envoyer = (method, params = {}, sessionId) => new Promise(ok => {
  const id = ++n; attente.set(id, ok); ws.send(JSON.stringify({ id, method, params, sessionId }));
});
const pause = ms => new Promise(r => setTimeout(r, ms));

const { result: { targetId } } = await envoyer("Target.createTarget", { url: "about:blank" });
const { result: { sessionId } } = await envoyer("Target.attachToTarget", { targetId, flatten: true });
const s = (m, p) => envoyer(m, p, sessionId);
await s("Page.enable"); await s("Network.enable");
await s("Network.setCookie", { name: cfg.cookie.name, value: cfg.cookie.value, url: cfg.base });

const MESURE = `(() => {
  const w = document.documentElement.clientWidth;
  const depassent = [...document.querySelectorAll("body *")].filter(e => {
    if (!e.offsetParent) return false;
    if (e.getBoundingClientRect().right <= w + 1) return false;
    for (let a = e.parentElement; a; a = a.parentElement) if (/(auto|scroll|hidden)/.test(getComputedStyle(a).overflowX)) return false;
    return true;
  }).slice(0, 5).map(e => e.tagName.toLowerCase() + "." + [...e.classList].join("."));
  return JSON.stringify({ scroll: document.documentElement.scrollWidth, client: w, depassent });
})()`;
const sortie = [];
for (const largeur of cfg.largeurs) {
  await s("Emulation.setDeviceMetricsOverride", { width: largeur, height: 800, deviceScaleFactor: 1, mobile: true });
  for (const page of cfg.pages) {
    await s("Page.navigate", { url: `${cfg.base}/stage#${page}` });
    await pause(1800);
    const r = await s("Runtime.evaluate", { expression: MESURE, returnByValue: true });
    sortie.push({ page, largeur, ...JSON.parse(r.result.result.value) });
  }
}
console.log(JSON.stringify(sortie));
fin(0);

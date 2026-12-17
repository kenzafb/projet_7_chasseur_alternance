/* ============================================================================
   notifications.js — notifications push sur cet appareil (automatisation)
   Activation par un toucher (exigé par iOS, dans l'application installée
   sur l'écran d'accueil), liste des appareils, essai, types coupés.
   ============================================================================ */

import { api, esc } from "./api.js";

const $ = sel => document.querySelector(sel);
const CLE_LOCALE = "chasseur_abonnement_id";   // id de l'abonnement de cet appareil

const installee = () => window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
const iOS = () => /iPhone|iPad|iPod/.test(navigator.userAgent)
  || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const pris = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

function message(texte, ok) {
  const el = $("[data-notifs-message]");
  if (!el) return;
  el.textContent = texte || "";
  el.classList.toggle("is-ok", ok === true);
  el.classList.toggle("is-ko", ok === false);
}

function aide(texte) {
  const el = $("[data-notifs-aide]");
  if (!el) return;
  el.textContent = texte || "";
  el.hidden = !texte;
}

/* Clé publique VAPID (base64url) en octets, pour PushManager.subscribe */
function octets(base64url) {
  const b64 = base64url.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - base64url.length % 4) % 4);
  return Uint8Array.from(atob(b64), c => c.charCodeAt(0));
}

const dateCourte = iso => iso ? new Date(iso).toLocaleDateString("fr-FR", { day: "numeric", month: "short" }) : "";

let etat = null;

async function afficher() {
  const carte = $("[data-notifs]");
  if (!carte) return;
  try {
    etat = await api.notifications();
  } catch (err) {
    message(err.message, false);
    return;
  }
  const activer = $("[data-notifs-activer]");
  if (etat.indisponible) {
    aide(etat.indisponible);
    activer.disabled = true;
  } else if (!pris()) {
    aide(iOS() && !installee()
      ? "Sur iPhone, les notifications passent par l'application installée : bouton Partager, « Sur l'écran "
        + "d'accueil », puis ouvre le Chasseur depuis son icône et reviens ici."
      : "Ce navigateur ne reçoit pas de notifications.");
    activer.disabled = true;
  } else if (Notification.permission === "denied") {
    aide("Notifications refusées pour le Chasseur : autorise-les dans les réglages de l'appareil, puis reviens ici.");
  } else {
    aide("");
    activer.disabled = false;
  }
  const ici = localStorage.getItem(CLE_LOCALE);
  $("[data-notifs-appareils]").innerHTML = etat.appareils.map(a => `
    <li class="invitations-liste__ligne">
      <span>${esc(a.appareil || "Appareil")}${String(a.id) === ici ? " (cet appareil)" : ""}, ajouté le ${esc(dateCourte(a.cree_le))}
        ${a.utilise_le ? `, dernière notification le ${esc(dateCourte(a.utilise_le))}` : ""}</span>
      <button class="btn btn--ghost" type="button" data-notifs-retirer="${esc(a.id)}">Retirer</button>
    </li>`).join("") || "<li>Aucun appareil abonné.</li>";
  const types = $("[data-notifs-types]");
  types.querySelectorAll("label").forEach(l => l.remove());
  types.insertAdjacentHTML("beforeend", etat.types.map(t => `
    <label class="case"><input type="checkbox" data-notifs-type="${esc(t.cle)}"${t.actif ? " checked" : ""}>
      <span>${esc(t.libelle)}</span></label>`).join(""));
}

async function activer() {
  // Premier appel du toucher : la demande d'autorisation (iOS l'exige)
  const permission = await Notification.requestPermission();
  if (permission !== "granted") {
    message("Notifications non autorisées sur cet appareil.", false);
    return;
  }
  const enregistrement = await navigator.serviceWorker.register("/sw.js");
  await navigator.serviceWorker.ready;
  const abonnement = await enregistrement.pushManager.getSubscription()
    || await enregistrement.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: octets(etat.cle_publique) });
  const r = await api.abonnerAppareil({ ...abonnement.toJSON(), installee: installee() });
  localStorage.setItem(CLE_LOCALE, String(r.id));
  message(`Notifications activées : ${r.appareil}.`, true);
}

async function retirer(id) {
  await api.retirerAppareil(id);
  if (String(id) === localStorage.getItem(CLE_LOCALE)) {
    localStorage.removeItem(CLE_LOCALE);
    const enregistrement = pris() && await navigator.serviceWorker.getRegistration("/");
    const abonnement = enregistrement && await enregistrement.pushManager.getSubscription();
    if (abonnement) await abonnement.unsubscribe();
  }
  message("Appareil retiré.", true);
}

async function essai() {
  const r = await api.notificationEssai();
  const morceaux = [`${r.envoyees} notification(s) envoyée(s)`];
  if (r.retires) morceaux.push(`${r.retires} appareil(s) expiré(s) retiré(s)`);
  if (r.echecs.length) morceaux.push(`échecs : ${r.echecs.join(" ; ")}`);
  message(morceaux.join(", ") + ".", !r.echecs.length && r.envoyees > 0);
}

function brancher() {
  const carte = $("[data-notifs]");
  if (!carte) return;
  carte.addEventListener("click", async e => {
    const bouton = e.target.closest("[data-notifs-activer], [data-notifs-essai], [data-notifs-retirer]");
    if (!bouton) return;
    bouton.disabled = true;
    message("");
    try {
      if (bouton.matches("[data-notifs-activer]")) await activer();
      else if (bouton.matches("[data-notifs-essai]")) await essai();
      else await retirer(bouton.dataset.notifsRetirer);
      await afficher();
    } catch (err) {
      message(err.message, false);
    } finally {
      bouton.disabled = false;
    }
  });
  carte.addEventListener("change", async e => {
    const caseType = e.target.closest("[data-notifs-type]");
    if (!caseType) return;
    try {
      await api.typesNotifications({ [caseType.dataset.notifsType]: caseType.checked });
      message("Enregistré.", true);
    } catch (err) {
      caseType.checked = !caseType.checked;
      message(err.message, false);
    }
  });
}
brancher();

export const Notifications = { afficher };

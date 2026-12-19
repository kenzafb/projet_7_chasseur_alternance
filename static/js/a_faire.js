/* ═══════════════════════════════════════════════════════════════════════════
   static/js/a_faire.js
   Onglet « À faire » du suivi (D280, D282) : toutes les actions ouvertes,
   groupées par geste, sans groupe vide. Toucher la ligne ouvre le détail ;
   le bouton à droite va droit au but : « Site » (lien en https seulement,
   domaine affiché) ou « Gmail ». La personne agit dans Gmail ; le relevé
   constate et ferme l'action. Rien à confirmer ici.
   ═══════════════════════════════════════════════════════════════════════════ */
import { dateLisible, esc } from "./api.js";

export const IOS = /iPhone|iPad|iPod/.test(navigator.userAgent)
  || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

/* Gestes, dans l'ordre des groupes ; « rattacher » : candidature faite ailleurs (D269) */
export const GESTES = [
  ["repondre", "Répondre"], ["ecrire", "Écrire à une autre adresse"], ["postuler", "Postuler sur le site"],
  ["verifier", "Vérifier"], ["rattacher", "Rattacher une candidature faite ailleurs"]];

/* Lien venu d'un mail reçu : non fiable. Seulement https, sans identifiants
   ni espaces ; {href, domaine} ou null. */
export function lienHttps(valeur) {
  const texte = String(valeur ?? "").trim();
  if (!/^https:\/\/[^\s<>"'`]+$/i.test(texte)) return null;
  try {
    const u = new URL(texte);
    if (u.protocol !== "https:" || u.username || u.password || !u.hostname) return null;
    return { href: u.href, domaine: u.hostname.replace(/^www\./, "") };
  } catch (_) { return null; }
}

/* Boutons « Ouvrir dans Gmail » et « Appli Gmail » (iPhone), gardés tous les deux tant que rien n'est choisi */
export function boutonsGmail(gmail, { principal = true } = {}) {
  if (!gmail?.web) return "";
  const appli = IOS && gmail.appli ? ` <a class="btn" href="${esc(gmail.appli)}">Appli Gmail</a>` : "";
  return `<a class="btn${principal ? " btn--primary" : ""}" href="${esc(gmail.web)}" target="_blank"
    rel="noopener noreferrer">Ouvrir dans Gmail<span class="visuellement-cache"> (nouvel onglet)</span></a>${appli}`;
}

/* Bouton « Site » d'un lien sûr (nouvel onglet, sans référent) */
export function boutonSite(lien, texte = "Site", classe = "btn btn--sm btn--primary") {
  return `<a class="${classe}" href="${esc(lien.href)}" target="_blank" rel="noopener noreferrer nofollow"
    referrerpolicy="no-referrer">${esc(texte)}<span class="visuellement-cache"> ${esc(lien.domaine)} (nouvel onglet)</span></a>`;
}

const geste = a => a.type in { repondre: 1, ecrire: 1, postuler: 1, verifier: 1 } ? a.type : "verifier";

function ligneAction(a) {
  const site = a.type === "postuler" ? lienHttps(a.valeur) : null;
  const sous = site ? `sur ${site.domaine}` : a.type === "ecrire" && a.valeur ? `à ${a.valeur}`
    : `reçu ${dateLisible(a.recu_le)}`;
  const bouton = site ? boutonSite(site)
    : a.gmail?.web ? `<a class="btn btn--sm" href="${esc(a.gmail.web)}" target="_blank" rel="noopener noreferrer">Gmail<span
        class="visuellement-cache"> : ouvrir le mail de ${esc(a.entreprise || "l'entreprise")}</span></a>` : "";
  return `<li class="suivi-action">
    <button type="button" class="suivi-ligne" data-ouvrir="action:${esc(a.id)}">
      <span class="suivi-ligne__txt"><span class="suivi-ligne__titre">${esc(a.entreprise || "Expéditeur inconnu")}</span>
        <span class="suivi-ligne__sous">${esc(sous)}</span></span></button>
    ${bouton}</li>`;
}

function ligneExterne(p) {
  return `<li class="suivi-action">
    <button type="button" class="suivi-ligne" data-ouvrir="externe:${esc(p.id)}">
      <span class="suivi-ligne__txt"><span class="suivi-ligne__titre">${esc(p.entreprise || p.nom_expediteur || p.expediteur)}</span>
        <span class="suivi-ligne__sous">${esc(p.origine_texte)} · ${esc(dateLisible(p.recu_le))}</span></span></button></li>`;
}

export const AFaire = {
  /* Onglet rendu ; actions : /api/actions, externes : propositions D269 */
  rendre(actions, externes) {
    const zone = document.querySelector("[data-a-faire-groupes]");
    if (!zone) return;
    const groupes = GESTES.map(([cle, titre]) => {
      const lignes = cle === "rattacher" ? externes.map(ligneExterne)
        : actions.filter(a => geste(a) === cle).map(ligneAction);
      return lignes.length ? `<section class="suivi-groupe" aria-label="${esc(titre)}">
        <h3 class="suivi-groupe__titre">${esc(titre)} <span class="suivi-groupe__nombre">${lignes.length}</span></h3>
        <ul class="suivi-lignes">${lignes.join("")}</ul></section>` : "";
    });
    zone.innerHTML = groupes.join("");
    document.querySelector("[data-a-faire-vide]").hidden = actions.length + externes.length > 0;
  },
};

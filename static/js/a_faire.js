/* ═══════════════════════════════════════════════════════════════════════════
   static/js/a_faire.js
   Onglet « À faire » du suivi (D280, D282) : toutes les actions ouvertes,
   groupées par geste, sans groupe vide. Toucher la ligne ouvre le détail ;
   le bouton à droite va droit au but : « Site » (lien en https seulement,
   domaine affiché) ou « Gmail » (sur iPhone, « Voir » : le détail, D287).
   La personne agit dans Gmail ; le relevé constate et ferme l'action, ou
   « J'ai postulé » pour une action « postuler ».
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

/* Gmail (D287) : sur iPhone, un seul bouton qui ouvre l'appli sur sa boîte
   (viser une conversation échouait) ; sur ordinateur, la conversation elle-même */
export function boutonsGmail(gmail, { principal = true } = {}) {
  const classe = `btn${principal ? " btn--primary" : ""}`;
  if (IOS) return `<a class="${classe}" href="${esc(gmail?.appli || "googlegmail://")}">Ouvrir Gmail</a>`;
  if (!gmail?.web) return "";
  return `<a class="${classe}" href="${esc(gmail.web)}" target="_blank"
    rel="noopener noreferrer">Ouvrir dans Gmail<span class="visuellement-cache"> (nouvel onglet)</span></a>`;
}

/* Bouton « Site » d'un lien sûr (nouvel onglet, sans référent) */
export function boutonSite(lien, texte = "Site", classe = "btn btn--sm btn--primary") {
  return `<a class="${classe}" href="${esc(lien.href)}" target="_blank" rel="noopener noreferrer nofollow"
    referrerpolicy="no-referrer">${esc(texte)}<span class="visuellement-cache"> ${esc(lien.domaine)} (nouvel onglet)</span></a>`;
}

const geste = a => a.type in { repondre: 1, ecrire: 1, postuler: 1, verifier: 1 } ? a.type : "verifier";

/* Raison en quelques mots (Répondre, Vérifier), prise dans ce que le tri a
   déjà noté ; à défaut, le début de la phrase justifiée, coupé proprement */
const RAISONS_TRI = { "plusieurs candidatures possibles": "Plusieurs candidatures possibles",
  "mail sans texte lisible": "Mail sans texte lisible", "tri par l'IA non demandé": "Pas encore trié",
  "justification absente du mail : catégorie non vérifiable": "Catégorie incertaine" };
const RAISONS_CATEGORIE = { positive: "Entretien proposé", demande_infos: "Demande d'informations",
  redirection: "Redirection" };
export const estEntretien = a => a.type === "repondre" && a.categorie === "positive";

export function debut(texte, n = 44) {
  const t = String(texte || "").replace(/\s+/g, " ").replace(/^[«"“\s]+|[»"”\s]+$/g, "").trim();
  if (t.length <= n) return t.replace(/[.\s]+$/, "");
  const coupe = t.slice(0, n + 1);
  const espace = coupe.lastIndexOf(" ");
  return `${(espace > n / 2 ? coupe.slice(0, espace) : t.slice(0, n)).replace(/[\s,;:.!?'’-]+$/, "")}…`;
}

export function raison(a) {
  if (a.type === "verifier" && a.raison) {
    return RAISONS_TRI[a.raison] || debut(a.raison.split(":")[0].replace(/^./, x => x.toUpperCase()));
  }
  if (a.type === "repondre" && RAISONS_CATEGORIE[a.categorie]) return RAISONS_CATEGORIE[a.categorie];
  return debut(a.justification).replace(/^./, x => x.toUpperCase());
}

/* Dans chaque groupe, la plus récente d'abord ; une proposition d'entretien avant tout le reste */
const recentes = (x, y) => String(y.recu_le || "").localeCompare(String(x.recu_le || ""));
export const parPriorite = (x, y) => (estEntretien(y) - estEntretien(x)) || recentes(x, y);

function ligneAction(a) {
  const site = a.type === "postuler" ? lienHttps(a.valeur) : null;
  const pourquoi = a.type === "repondre" || a.type === "verifier" ? raison(a) : "";
  const sous = site ? `sur ${site.domaine}` : a.type === "ecrire" && a.valeur ? `à ${a.valeur}`
    : [pourquoi, `reçu ${dateLisible(a.recu_le)}`].filter(Boolean).join(", ");
  const bouton = site ? boutonSite(site)
    : IOS ? `<button type="button" class="btn btn--sm" data-ouvrir="action:${esc(a.id)}">Voir<span
        class="visuellement-cache"> le mail de ${esc(a.entreprise || "l'entreprise")}</span></button>`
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
      const lignes = cle === "rattacher" ? [...externes].sort(recentes).map(ligneExterne)
        : actions.filter(a => geste(a) === cle).sort(parPriorite).map(ligneAction);
      return lignes.length ? `<section class="suivi-groupe" aria-label="${esc(titre)}">
        <h3 class="suivi-groupe__titre">${esc(titre)} <span class="suivi-groupe__nombre">${lignes.length}</span></h3>
        <ul class="suivi-lignes">${lignes.join("")}</ul></section>` : "";
    });
    zone.innerHTML = groupes.join("");
    document.querySelector("[data-a-faire-vide]").hidden = actions.length + externes.length > 0;
  },
};

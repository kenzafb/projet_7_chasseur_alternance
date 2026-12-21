/* ============================================================================
   candidatures.js — suivi des candidatures en trois onglets (D282)
   « À faire » (a_faire.js), « Spontanées » et « Sur offre » : groupes par
   état (à toi de jouer, entretien, en attente, terminées repliées), un seul
   mot d'état par ligne, 20 lignes par groupe puis « Afficher la suite »,
   recherche par nom. Détail plein écran sur le téléphone (le retour garde
   l'onglet et la position), à droite sur ordinateur. Les actions se ferment
   dans Gmail, « postuler » aussi par « J'ai postulé » (D287) ; « Corriger l'étape à la main » reste dans
   « Plus de détails », pour un entretien ou une réponse reçus par téléphone.
   Une seule route pour les candidatures (/api/suivi, D107).
   ============================================================================ */
import { MODE, api, dateLisible, esc, leJour, lienSur, majCompteur } from "./api.js";
import { AFaire, boutonSite, boutonsGmail, lienHttps } from "./a_faire.js";
import { LigneBoite, ReponsesSuivi, STATUTS, candidatsARattacher, deLaCategorie, formulaireExterne, listeReponses,
  message, motReponse } from "./suivi_reponses.js";

const PAR_PAGE = 20;
const GROUPES = [["jouer", "À toi de jouer"], ["entretien", "Entretien"], ["attente", "En attente"], ["fini", "Terminées"]];
const MOTS_ACTION = { repondre: "Répondre", ecrire: "Écrire", postuler: "Postuler", verifier: "À vérifier" };
const MODES = { alternance: "alternance", stage: "stage", job: "job" };
// Tous les statuts, pour « Corriger l'étape à la main » (« envoye » : « Postulée » pour une offre)
const ETAPES = [["envoye", "Envoyée"], ["relancee", "Relancée"], ["a_repondre", "À répondre"], ["entretien", "Entretien"],
  ["reponse", "Réponse reçue, en attente de la suite"], ["acceptee", "Acceptée"], ["refus", "Refus"], ["bounce", "Adresse invalide"]];

let _cands = [], _actions = [], _reps = [], _externes = { propositions: [], existantes: [] };
let _onglet = null;            // a_faire, spontanee, offre
let _choisi = null;            // ligne ouverte : spontanee:12, offre:O1, action:5, externe:3
let _scroll = 0;               // position de la liste avant d'ouvrir un détail (téléphone)
let _recherche = "";
let _categorie = "";
const _suite = {};             // lignes affichées par groupe, par onglet
const _ouverts = new Set();    // groupes « Terminées » dépliés
let _ouvrir = null;            // fn(id) : lettre d'une offre
let _premier = true;

const etroit = () => matchMedia("(max-width: 900px)").matches;
const cle = c => `${c.type}:${c.id}`;
const sansAccents = t => String(t || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

const actionDe = c => c.type === "spontanee" ? _actions.find(a => String(a.entreprise_id) === String(c.id)) : null;
/* Clé de la ligne affichée pour un détail (une action rattachée s'ouvre sur sa candidature) */
function cleAffichee(k) {
  if (!k?.startsWith("action:")) return k;
  const a = _actions.find(x => String(x.id) === k.slice(7));
  const c = a && candDe(a);
  return c ? cle(c) : k;
}
const repsDe = c => c.type === "spontanee"
  ? _reps.filter(r => r.mode === MODE && String(r.entreprise_id) === String(c.id)) : [];
const candDe = a => a.entreprise_id ? _cands.find(c => c.type === "spontanee" && String(c.id) === String(a.entreprise_id)) : null;

/* Cas de relance (D283) : refus et « pas de stage » terminés ; redirigée vers leur site, action fermée : en attente */
const casDe = c => (c.type === "spontanee" && c.relance?.cas) || "";
const postuleSurLeSite = c => casDe(c) === "site" && !actionDe(c);

function groupe(c) {
  if (actionDe(c)) return "jouer";
  if (["refus", "pas_de_stage"].includes(casDe(c))) return "fini";
  if (postuleSurLeSite(c)) return "attente";
  if (c.statut === "a_repondre") return "jouer";
  if (c.statut === "entretien") return "entretien";
  if (["acceptee", "refus", "bounce"].includes(c.statut)) return "fini";
  return "attente";
}

/* Un seul mot d'état par ligne */
function mot(c) {
  const a = actionDe(c);
  if (a) return MOTS_ACTION[a.type] || "À vérifier";
  if (casDe(c) === "pas_de_stage") return "Pas de stage";
  if (casDe(c) === "refus") return "Refus";
  if (postuleSurLeSite(c)) return "Postulé sur leur site";
  if (c.statut === "a_repondre") return "Répondre";
  if (c.statut === "reponse") return "Suite attendue";     // réponse reçue, sans rien à faire : on attend leur suite
  if (c.statut === "envoye") {
    if (repsDe(c).some(r => r.categorie === "accuse")) return "Accusé reçu";
    return c.type === "offre" ? "Postulée" : "Envoyée";
  }
  return STATUTS[c.statut] || c.statut;
}

const titreDe = c => c.type === "offre" ? c.poste || "Offre sans intitulé" : c.entreprise || "Entreprise inconnue";
function sousTitre(c) {
  const quand = dateLisible(c.date);
  if (c.type === "offre") return [c.entreprise, quand && `postulé ${leJour(quand)}`].filter(Boolean).join(", ");
  const poste = c.poste && c.poste !== "Candidature spontanée" ? c.poste : "";
  return [poste, quand && `envoyée ${leJour(quand)}`].filter(Boolean).join(", ");
}

/* ─── Onglets ───────────────────────────────────────────────────────────── */
function nombreAFaire() { return _actions.length + _externes.propositions.length; }

function rendreOnglets() {
  document.querySelectorAll("[data-suivi-onglet]").forEach(b =>
    b.setAttribute("aria-pressed", String(b.dataset.suiviOnglet === _onglet)));
  document.querySelector('[data-suivi-nombre="a_faire"]').textContent = nombreAFaire();
  document.querySelector('[data-suivi-panneau="a_faire"]').hidden = _onglet !== "a_faire";
  document.querySelector('[data-suivi-panneau="liste"]').hidden = _onglet === "a_faire";
}

/* ─── Spontanées et Sur offre ───────────────────────────────────────────── */
function ligne(c) {
  const k = cle(c);
  return `<li><button type="button" class="suivi-ligne" data-ouvrir="${esc(k)}"${k === _choisi ? ' aria-current="true"' : ""}>
    <span class="suivi-ligne__txt"><span class="suivi-ligne__titre">${esc(titreDe(c))}</span>
      <span class="suivi-ligne__sous">${esc(sousTitre(c))}</span></span>
    <span class="suivi-ligne__etat${groupe(c) === "jouer" ? " is-a-toi" : ""}">${esc(mot(c))}</span></button></li>`;
}

function garder(c) {
  if (c.type !== _onglet) return false;
  if (_recherche && !sansAccents(`${c.entreprise} ${c.ancien_nom || ""} ${c.poste}`).includes(_recherche)) return false;   // D285 : l'ancien nom aussi
  if (!_categorie || c.type !== "spontanee") return true;
  const reps = repsDe(c);
  return _categorie === "sans_reponse" ? !reps.length : reps.some(r => deLaCategorie(r, _categorie));
}

/* « J'ai postulé ailleurs » (D269, D286) : entreprises pas encore contactées, chargées à l'ouverture */
let _nonContactees = new Map();
async function chargerNonContactees() {
  const d = await api.nonContactees();
  _nonContactees = new Map(d.entreprises.map(e => [e.ville ? `${e.nom} · ${e.ville}` : e.nom, e.id]));
  document.querySelector("[data-ailleurs-liste]").innerHTML =
    [..._nonContactees.keys()].map(n => `<option value="${esc(n)}"></option>`).join("");
  const date = document.querySelector("[data-ailleurs-date]");
  const jour = new Date().toLocaleDateString("sv-SE");
  date.max = jour; if (!date.value) date.value = jour;
}

function rendreListe() {
  document.querySelector("[data-ailleurs]").hidden = _onglet !== "spontanee";
  const tous = _cands.filter(c => c.type === _onglet);
  const n = tous.length;
  document.querySelector("[data-suivi-titre]").textContent = _onglet === "spontanee"
    ? `${n} entreprise${n > 1 ? "s" : ""} contactée${n > 1 ? "s" : ""}`
    : `${n} candidature${n > 1 ? "s" : ""} sur offre`;
  const champ = document.querySelector("[data-suivi-recherche]");
  champ.placeholder = _onglet === "spontanee" ? "Chercher une entreprise" : "Chercher un poste ou une entreprise";
  champ.closest(".search").hidden = n === 0;
  const liste = tous.filter(garder);
  const zone = document.querySelector('[data-list="candidatures"]');
  zone.innerHTML = GROUPES.map(([g, titre]) => {
    const lignes = liste.filter(c => groupe(c) === g);
    if (!lignes.length) return "";
    const k = `${_onglet}:${g}`;
    const montrees = lignes.slice(0, _suite[k] || PAR_PAGE);
    const reste = lignes.length - montrees.length;
    const corps = `<ul class="suivi-lignes">${montrees.map(ligne).join("")}</ul>
      ${reste > 0 ? `<button type="button" class="btn btn--sm suivi-suite" data-suite="${esc(k)}">Afficher la suite (${reste})</button>` : ""}`;
    const tete = `${esc(titre)} <span class="suivi-groupe__nombre">${lignes.length}</span>`;
    return g === "fini"
      ? `<details class="suivi-groupe" data-groupe="${esc(k)}"${_ouverts.has(k) || _recherche ? " open" : ""}>
          <summary class="suivi-groupe__titre">${tete}</summary>${corps}</details>`
      : `<section class="suivi-groupe"><h3 class="suivi-groupe__titre">${tete}</h3>${corps}</section>`;
  }).join("");
  const vide = document.querySelector("[data-suivi-vide]");
  vide.hidden = liste.length > 0;
  vide.textContent = n ? "Aucune candidature ne correspond."
    : _onglet === "spontanee" ? "Aucune entreprise contactée pour l'instant." : "Aucune candidature sur offre pour l'instant.";
}

/* ─── Détail ────────────────────────────────────────────────────────────── */
function agir(a) {
  const site = a.type === "postuler" ? lienHttps(a.valeur) : null;
  const phrase = { repondre: a.sans_brouillon ? "Pas de brouillon : réponds toi-même depuis Gmail."
      : "Réponds depuis Gmail : un brouillon t'attend dans la conversation.",
    ecrire: `Écris à ${a.valeur || "l'adresse donnée"} depuis Gmail : le brouillon est prêt.`,
    postuler: site ? `Postule sur ${site.domaine}.` : "Postule sur leur site : le lien est dans le mail.",
    verifier: "L'IA n'est pas sûre de ce que dit ce mail : lis-le." }[a.type] || "Lis le mail.";
  return `<div class="suivi-detail__agir">
    ${a.justification ? `<h3 class="suivi-detail__h">Ce qu'ils ont dit</h3><blockquote class="suivi-citation">${esc(a.justification)}</blockquote>` : ""}
    <p class="suivi-detail__phrase">${esc(phrase)}</p>
    <p class="suivi-detail__boutons">${site ? boutonSite(site, "Ouvrir le site", "btn btn--primary") : ""}
      ${boutonsGmail(a.gmail, { principal: !site })}</p>
    ${a.type === "postuler" ? `<p class="suivi-detail__boutons"><button type="button" class="btn" data-jai-postule="${esc(a.id)}">J'ai postulé</button></p>` : ""}
    <p class="suivi__aide">${a.type === "postuler"
      ? "L'action se ferme avec ce bouton, ou toute seule quand leur accusé de réception arrive."
      : "Une fois fait, l'action se ferme toute seule au prochain relevé de la boîte."}</p>
    ${mailRecu(a)}
  </div>`;
}

/* Le mail reçu (D287) : expéditeur, objet (à copier), date ; son texte gardé,
   replié, en texte brut échappé : ni image, ni contenu distant, liens non
   cliquables. Pas gardé en base : lu dans Gmail à l'ouverture (D288,
   lecture seule, jamais marqué lu ni enregistré), affiché par textContent */
async function lireDansGmail(details) {
  if (details.dataset.lu) return;
  details.dataset.lu = "1";
  const corps = details.querySelector(".replie__corps");
  try {
    const { texte } = await api.texteMail(details.dataset.lireGmail);
    const p = document.createElement("p");
    p.className = "suivi-mail__texte";
    p.textContent = texte;
    corps.replaceChildren(p);
  } catch (err) {
    delete details.dataset.lu;                      // nouvel essai à la prochaine ouverture
    const p = document.createElement("p");
    p.className = "suivi__aide";
    p.setAttribute("role", "alert");
    p.textContent = err.message;
    corps.replaceChildren(p);
  }
}

function mailRecu(a) {
  return `<div class="suivi-mail">
    <h3 class="suivi-detail__h">Le mail</h3>
    <dl class="suivi-mail__infos">
      ${a.expediteur ? `<div><dt>De</dt><dd>${esc(a.expediteur)}</dd></div>` : ""}
      ${a.objet ? `<div><dt>Objet</dt><dd>${esc(a.objet)} <button type="button" class="lien-bouton" data-copier-objet="${esc(a.objet)}">Copier l'objet</button></dd></div>` : ""}
      <div><dt>Reçu</dt><dd>${esc(dateLisible(a.recu_le, { heure: true }))}</dd></div>
    </dl>
    <p class="suivi__aide">Dans Gmail, ouvre le libellé Chasseur/À faire.</p>
    <details class="replie"${a.texte ? "" : ` data-lire-gmail="${esc(a.id)}"`}><summary>Lire le mail</summary>
      <div class="replie__corps">${a.texte ? `<p class="suivi-mail__texte">${esc(a.texte)}</p>`
        : `<p class="suivi__aide" role="status">Lecture dans Gmail…</p>`}</div>
    </details>
  </div>`;
}

/* Date de relance prévue (D283), dite dans le détail */
function relancePrevue(c) {
  const quand = leJour(dateLisible(c.relance.prevue_le));
  if (casDe(c) === "plus_tard") return `Ils ont dit de revenir vers eux plus tard : relance prévue ${quand}.`;
  if (casDe(c) === "etude") return `Candidature à l'étude chez eux : relance prévue ${quand}.`;
  return `Sans réponse d'ici là, relance prévue ${quand}.`;
}

function frise(c, reps) {
  const etapes = [];
  const envoi = c.type === "offre" ? "Postulée" : c.contact === "La Bonne Alternance" ? "Déposée sur La Bonne Alternance" : "Envoyée";
  if (c.date) etapes.push([envoi, dateLisible(c.date)]);
  [...reps].reverse().forEach(r => etapes.push([motReponse(r), dateLisible(r.recu_le)]));
  const dernier = etapes.length ? etapes[etapes.length - 1][0] : "";
  const maintenant = { relancee: "Relancée", entretien: "Entretien", acceptee: "Acceptée", refus: "Refus",
    bounce: "Adresse en échec", a_relancer: "Relance proposée dans l'envoi programmé" }[c.statut];
  if (maintenant && maintenant !== dernier) etapes.push([maintenant, ""]);
  return `<ol class="frise">${etapes.map(([t, q], i) => `<li class="frise__etape${i === etapes.length - 1 ? " is-derniere" : ""}">
    <span class="frise__quoi">${esc(t)}</span>${q ? ` <span class="frise__quand">${esc(q)}</span>` : ""}</li>`).join("")}</ol>`;
}

function plusDeDetails(c, reps) {
  const lien = lienSur(c.lien);
  const options = ETAPES.filter(([v]) => c.type === "spontanee" || !["bounce", "relancee"].includes(v))   // D283
    .map(([v, l]) => `<option value="${v}"${v === c.statut || (v === "envoye" && c.statut === "a_relancer") ? " selected" : ""}>${
      v === "envoye" && c.type === "offre" ? "Postulée" : l}</option>`).join("");
  const autres = (c.contacts_autres_modes || []).map(x =>
    `Aussi contactée en ${esc(MODES[x.mode] || x.mode)}${x.date ? ` ${esc(leJour(dateLisible(x.date)))}` : ""}.`).join(" ");
  return `<details class="suivi-detail__plus">
    <summary>Plus de détails</summary>
    <div class="suivi-detail__plus-corps">
      ${c.ancien_nom ? `<p>Ancien nom : ${esc(c.ancien_nom)}</p>` : ""}
      ${c.contact ? `<p>Contact : ${esc(c.contact)}</p>` : ""}
      ${autres ? `<p>${autres}</p>` : ""}
      <p class="suivi-detail__liens">
        ${lien ? `<a href="${esc(lien)}" target="_blank" rel="noopener noreferrer">${c.type === "offre" ? "Voir l'offre en ligne" : "Site de l'entreprise"}<span class="visuellement-cache"> (nouvel onglet)</span></a>` : ""}
        ${c.type === "offre" ? `<button type="button" class="lien-bouton" data-voir="${esc(c.id)}">${c.lettre ? "Voir ma lettre" : "Préparer ma lettre"}</button>` : ""}
      </p>
      ${reps.length ? `<h3 class="suivi-detail__h">${reps.length > 1 ? `${reps.length} mails reçus` : "Mail reçu"}</h3>${listeReponses(reps)}` : ""}
      <div class="suivi-detail__corriger">
        <h3 class="suivi-detail__h">Corriger l'étape à la main</h3>
        <p class="suivi__aide">Pour un entretien ou une réponse reçus par téléphone.</p>
        <label class="filtre"><span class="visuellement-cache">Étape</span>
          <select class="filtre-menu" data-cand-select>${options}</select></label>
        <button type="button" class="btn btn--sm" data-corriger>Corriger</button>
      </div>
      ${c.type === "offre" ? `<label class="filtre"><span>Date de candidature</span>
          <input type="date" class="filtre-menu" data-cand-date value="${esc(c.date)}" max="${new Date().toLocaleDateString("sv-SE")}"></label>
        <button type="button" class="lien-bouton" data-annuler="${esc(c.id)}">Je n'ai pas postulé (remettre dans Offres)</button>` : ""}
    </div></details>`;
}

function detailCandidature(c) {
  const reps = repsDe(c);
  const a = actionDe(c);
  const dit = !a && reps.find(r => r.type === "humaine" && r.justification);
  const qui = c.type === "offre" ? c.entreprise || "Entreprise non communiquée"
    : c.poste && c.poste !== "Candidature spontanée" ? c.poste : "Candidature spontanée";
  return `<p class="volet__qui">${esc(qui)}</p>
    <h2 class="volet__titre suivi-detail__titre" tabindex="-1" data-suivi-titre-detail>${esc(titreDe(c))}</h2>
    <p class="suivi-detail__etat">${esc(mot(c))}</p>
    ${a ? agir(a) : ""}
    ${c.statut === "a_relancer" && !a ? `<p class="suivi-detail__phrase">${casDe(c) === "silence"
      ? "Pas de réponse : sa relance est proposée" : "Sa relance est proposée"} dans la liste de l'envoi programmé.</p>` : ""}
    ${c.statut !== "a_relancer" && c.relance?.prevue_le ? `<p class="suivi__aide">${esc(relancePrevue(c))}</p>` : ""}
    ${dit ? `<h3 class="suivi-detail__h">Ce qu'ils ont dit</h3><blockquote class="suivi-citation">${esc(dit.justification)}</blockquote>` : ""}
    ${frise(c, reps)}
    ${plusDeDetails(c, reps)}`;
}

function detailAction(a) {
  return `<p class="volet__qui">Mail reçu ${esc(dateLisible(a.recu_le, { heure: true }))}</p>
    <h2 class="volet__titre suivi-detail__titre" tabindex="-1" data-suivi-titre-detail>${esc(a.entreprise || "Expéditeur inconnu")}</h2>
    ${agir(a)}
    ${candidatsARattacher(a.id, a.candidats)}`;
}

function detailExterne(p) {
  return `<p class="volet__qui">Candidature faite ailleurs</p>
    <h2 class="volet__titre suivi-detail__titre" tabindex="-1" data-suivi-titre-detail>${esc(p.entreprise || p.nom_expediteur || p.expediteur)}</h2>
    <p class="suivi__aide">Repérée dans ta boîte (accusé de réception ou libellé « Chasseur/À rattacher »). Vérifie, puis ajoute-la au suivi.</p>
    ${formulaireExterne(p, _externes.existantes)}`;
}

/* Ligne ouverte : une candidature, une action sans candidature, ou une candidature faite ailleurs */
function trouver(k) {
  if (!k) return null;
  const [genre, id] = [k.slice(0, k.indexOf(":")), k.slice(k.indexOf(":") + 1)];
  if (genre === "action") {
    const a = _actions.find(x => String(x.id) === id);
    const c = a && candDe(a);
    return c ? { html: detailCandidature(c), cle: cle(c) } : a ? { html: detailAction(a), cle: k } : null;
  }
  if (genre === "externe") {
    const p = _externes.propositions.find(x => String(x.id) === id);
    return p ? { html: detailExterne(p), cle: k } : null;
  }
  const c = _cands.find(x => cle(x) === k);
  return c ? { html: detailCandidature(c), cle: k } : null;
}

function rendreDetail({ focus = false } = {}) {
  const corps = document.querySelector("[data-suivi-detail-corps]");
  const t = trouver(_choisi);
  if (_choisi && !t) _choisi = null;
  if (t) _choisi = t.cle;
  const ouvert = Boolean(t);
  document.querySelector("[data-suivi-liste]").classList.toggle("is-cachee-mobile", ouvert);
  document.querySelector("[data-suivi-detail]").classList.toggle("is-ouvert-mobile", ouvert);
  document.querySelector("[data-suivi-retour]").hidden = !ouvert;
  document.getElementById("contenu")?.classList.toggle("detail-ouvert", ouvert);
  corps.innerHTML = t ? t.html : `<p class="volet__vide">Choisis une ligne pour voir le détail ici.</p>`;
  document.querySelectorAll(".suivi-ligne[data-ouvrir]").forEach(b => {
    if (b.dataset.ouvrir === _choisi) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
  });
  if (focus && t) corps.querySelector("[data-suivi-titre-detail]")?.focus({ preventScroll: true });
}

function ouvrir(k) {
  const deja = Boolean(_choisi);
  _choisi = k;
  if (etroit()) {
    if (!deja) {
      _scroll = window.scrollY;
      history.pushState({ suiviDetail: true }, "", location.hash);
    }
    window.scrollTo(0, 0);
  }
  rendreDetail({ focus: true });
}

function fermer() {
  const avant = _choisi;
  _choisi = null;
  rendreDetail();
  if (etroit()) {
    window.scrollTo(0, _scroll);
    const ligneEl = [...document.querySelectorAll(".suivi-ligne[data-ouvrir]")].find(b => b.dataset.ouvrir === avant
      || (avant && b.dataset.ouvrir.startsWith("action:") && trouver(b.dataset.ouvrir)?.cle === avant));
    ligneEl?.focus({ preventScroll: true });
  }
}

/* Ordinateur : si la ligne choisie n'est plus dans la liste affichée (autre
   onglet, recherche), le détail se vide */
function oublierSiCachee() {
  if (!_choisi || etroit()) return;
  const panneau = document.querySelector(`[data-suivi-panneau="${_onglet === "a_faire" ? "a_faire" : "liste"}"]`);
  const visibles = [...panneau.querySelectorAll("[data-ouvrir]")].map(b => cleAffichee(b.dataset.ouvrir));
  if (!visibles.includes(cleAffichee(_choisi))) _choisi = null;
}

/* ─── Rendu d'ensemble ─────────────────────────────────────────────────── */
function rendre() {
  rendreOnglets();
  if (_onglet === "a_faire") AFaire.rendre(_actions, _externes.propositions);
  else rendreListe();
  oublierSiCachee();
  rendreDetail();
}

function choisirOnglet(o) {
  _onglet = o;
  rendre();
}

export const Candidatures = {
  _branche: false,

  /* onglet : « a_faire » pour le lien des notifications (#a-faire) */
  async charger({ onglet = null, fermer: fermerDetail = false } = {}) {
    try {
      const [suivi, act, rep, ext] = await Promise.all([api.suivi(), api.actions(), api.reponses("", false), api.externes()]);
      _cands = suivi; _actions = act.actions; _reps = rep.reponses; _externes = ext;
    } catch (err) { message(err.message); return; }
    if (onglet) _onglet = onglet;
    else if (_premier || !_onglet) _onglet = nombreAFaire() ? "a_faire" : "spontanee";
    _premier = false;
    if (fermerDetail || (etroit() && !history.state?.suiviDetail)) _choisi = null;
    rendre();
    const n = nombreAFaire();
    majCompteur("candidatures", n, `${n} à faire`);
    ReponsesSuivi.brancher(o => this.charger(o));
    LigneBoite.rafraichir();
    if (this._branche) return;
    this._branche = true;
    initExport();
    const page = document.querySelector('[data-page-content="candidatures"]');

    document.querySelectorAll("[data-suivi-onglet]").forEach(b =>
      b.addEventListener("click", () => {
        if (etroit() && _choisi) history.back();      // détail ouvert : il se ferme d'abord
        choisirOnglet(b.dataset.suiviOnglet);
      }));
    document.querySelector("[data-suivi-recherche]").addEventListener("input", e => {
      _recherche = sansAccents(e.target.value.trim());
      rendreListe();
      if (_choisi && !etroit()) { oublierSiCachee(); rendreDetail(); }
    });
    document.querySelector("[data-suivi-categorie]")?.addEventListener("change", e => {
      _categorie = e.target.value;
      if (_onglet !== "spontanee") choisirOnglet("spontanee"); else rendre();
    });
    document.querySelector("[data-suivi-retour]").addEventListener("click", () => {
      if (history.state?.suiviDetail) history.back(); else fermer();
    });
    window.addEventListener("popstate", () => { if (_choisi && !history.state?.suiviDetail) fermer(); });
    page.addEventListener("toggle", e => {
      if (e.target.matches?.("[data-ailleurs]") && e.target.open) chargerNonContactees().catch(err => message(err.message));
      if (e.target.matches?.("[data-lire-gmail]") && e.target.open) lireDansGmail(e.target);
      const k = e.target.dataset?.groupe;
      if (k) { if (e.target.open) _ouverts.add(k); else _ouverts.delete(k); }
    }, true);

    page.addEventListener("click", async e => {
      const ouvrirEl = e.target.closest("[data-ouvrir]");
      if (ouvrirEl) { ouvrir(ouvrirEl.dataset.ouvrir); return; }
      const suite = e.target.closest("[data-suite]")?.dataset.suite;
      if (suite) { _suite[suite] = (_suite[suite] || PAR_PAGE) + PAR_PAGE; rendreListe(); return; }
      const sep = (_choisi || "").indexOf(":");
      const [type, id] = [(_choisi || "").slice(0, sep), (_choisi || "").slice(sep + 1)];
      if (e.target.closest("[data-corriger]")) {
        const statut = page.querySelector("[data-cand-select]").value;
        try {
          await api.suiviStatut(type, id, statut);
          message(`Étape corrigée : ${(ETAPES.find(([v]) => v === statut) || [])[1] || statut}.`);
        } catch (err) { message(err.message); }
        this.charger();
        return;
      }
      // « Je n'ai pas postulé » : l'offre revient dans la page Offres (D110)
      const annuler = e.target.closest("[data-annuler]")?.dataset.annuler;
      if (annuler) {
        try { await api.postuler(annuler, { annuler: true }); } catch (err) { message(err.message); return; }
        await this.charger({ fermer: true });
        message("L'offre est revenue dans la page Offres.");
        document.dispatchEvent(new Event("offres:maj"));
        return;
      }
      if (e.target.closest("[data-ailleurs-valider]")) {
        const nom = page.querySelector("[data-ailleurs-nom]");
        const ident = _nonContactees.get(nom.value.trim());
        if (!ident) { message("Choisis une entreprise dans la liste proposée."); nom.focus(); return; }
        try {
          await api.postule(ident, page.querySelector("[data-ailleurs-date]").value,
                            page.querySelector("[data-ailleurs-lien]").value.trim());
        } catch (err) { message(err.message); return; }
        nom.value = ""; page.querySelector("[data-ailleurs-lien]").value = "";
        await this.charger();
        chargerNonContactees().catch(() => {});
        message("C'est noté : l'entreprise est dans ton suivi.");
        document.dispatchEvent(new Event("spontanees:maj"));
        return;
      }
      // Objet du mail copié, pour le retrouver dans Gmail (D287)
      const objet = e.target.closest("[data-copier-objet]");
      if (objet) {
        try { await navigator.clipboard.writeText(objet.dataset.copierObjet); objet.textContent = "Objet copié"; }
        catch (_) { message("Copie impossible : sélectionne l'objet à la main."); }
        return;
      }
      // « J'ai postulé » (D287) : l'action se ferme ; « Annuler » reste proposé juste après
      const fait = e.target.closest("[data-jai-postule]");
      if (fait) {
        const ident = fait.dataset.jaiPostule;
        let r;
        try { r = await api.jaiPostule(ident); } catch (err) { message(err.message); return; }
        _actions = _actions.filter(x => String(x.id) !== ident);
        const n = nombreAFaire();
        majCompteur("candidatures", n, `${n} à faire`);
        if (_onglet === "a_faire") AFaire.rendre(_actions, _externes.propositions);
        fait.closest(".suivi-detail__agir").innerHTML = `<p class="suivi-detail__fait" role="status">${esc(r.message)}
          <button type="button" class="btn btn--sm" data-annuler-postule="${esc(ident)}">Annuler</button></p>`;
        return;
      }
      const defaire = e.target.closest("[data-annuler-postule]");
      if (defaire) {
        try { await api.annulerPostule(defaire.dataset.annulerPostule); } catch (err) { message(err.message); return; }
        await this.charger();
        message("Annulé : l'action est de nouveau à faire.");
        return;
      }
      const voir = e.target.closest("[data-voir]")?.dataset.voir;
      if (voir && _ouvrir) _ouvrir(voir);
    });
    page.addEventListener("change", async e => {
      // Date de candidature d'une offre, modifiable dans le détail
      if (e.target.matches("[data-cand-date]") && _choisi?.startsWith("offre:")) {
        try { await api.postuler(_choisi.slice(6), { date: e.target.value }); } catch (err) { message(err.message); }
        this.charger();
      }
    });
  },

  onOuvrir(fn) { _ouvrir = fn; },
};


/* Export du suivi (D253) : liens de téléchargement, mode de la page ou tous les modes */
function lienExport(format, tous) {
  const p = new URLSearchParams({ mode: MODE, format });
  if (tous) p.set("tous_modes", "true");
  return `/api/suivi/export?${p}`;
}

function initExport() {
  const tous = document.querySelector("[data-export-tous]");
  const maj = () => document.querySelectorAll("[data-export]").forEach(a => {
    a.href = lienExport(a.dataset.export, tous?.checked);
  });
  tous?.addEventListener("change", maj);
  maj();
}

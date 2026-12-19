/* ============================================================================
   spontanees.js — Entreprises à contacter (D148) : trois étapes (trouver,
   chercher les emails, envoyer), entreprises rangées par moyen de contact.
   « Lancer une recherche » (la campagne, sans envoi) et envoi de la
   sélection cochée dans « Prêtes » (D266)
   ============================================================================ */
import { MODE, api, dateLisible, leJour, limite, confirmerLancement, majCompteur, lienSur } from "./api.js";
import { dansLeTemps, parTrajet } from "./trajet.js";

let stats = null;
let compte = null;    // compte d'envoi (mode test affiché en bandeau)
let aValider = [];    // entreprises aux emails non validés par l'IA
let filtre = "pretes";
let source = "all";   // origine : all | coeur | transverse | lba | autre (D190)
let distanceMax = "all";   // Moins de N km (D220)
let triSp = "ordre";       // ordre de traitement | proches (D220) | trajet (D263) : l'affichage seulement
let trajetMax = "all";     // Moins de N min en transports (D263)
let garderSansDuree = true;
let reglageDistance = null;
const selection = new Set();   // entreprises cochées dans « Prêtes » (ids), ce qui part avec « Envoyer la sélection »
const aujourdhui = () => new Date().toLocaleDateString("sv-SE");   // AAAA-MM-JJ, jour local

/* Contacts de l'entreprise dans les autres modes : simple étiquette,
   l'envoi dans le mode courant n'est jamais bloqué */
const NOMS_MODES = { alternance: "alternance", job: "job", stage: "stage" };
const dateFr = jour => leJour(dateLisible(jour));     // dates lisibles (D282) : « le 14 déc. », « hier »
export function etiquettesAutresModes(e) {
  return (e.contacts_autres_modes || []).map(c => {
    const date = dateFr(c.date);
    const texte = `déjà contactée en ${NOMS_MODES[c.mode] || c.mode}${date ? ` ${date}` : ""}`;
    const titre = c.historique ? "Contact antérieur à la refonte (import de l'historique)" : texte;
    return ` <span class="chip chip--ambre" title="${esc(titre)}">${esc(texte)}</span>`;
  }).join("");
}

/* Comment chaque adresse a été validée (phase 7) */
const VALIDATION = {
  regle: ["validée par règle", "chip--vert"], ia: ["validée par l'IA", "chip--vert"],
  manuelle: ["validée à la main", "chip--vert"], confirmee: ["confirmée par une réponse", "chip--vert"], lba: ["fournie par LBA", "chip--lba"],
  inconnue: ["adresse validée", "chip--gris"], douteuse: ["à valider", "chip--gris"],
  ecartee_ia: ["écartée par l'IA", "chip--rouge"], rejetee: ["rejetée à la main", "chip--rouge"],
};
function etiquetteAdresse(a) {
  const [texte, classe] = VALIDATION[a.validation] || [a.validation, "chip--gris"];
  return `<span class="chip ${classe}" title="${esc(texte)}">${esc(texte)}</span>${a.meilleur ? ' <span class="chip chip--ft" title="Meilleur contact selon l\'IA">meilleur contact</span>' : ""}`;
}
function listeAdresses(adresses) {
  return adresses.map(a => `<p class="ent__detail">${esc(a.adresse)} ${etiquetteAdresse(a)}</p>`).join("");
}

/* Page de l'entreprise sur La Bonne Alternance (D129) : « Postuler » si LBA
   a un contact (formulaire sur la page), sinon simple lien d'information */
function boutonLba(e) {
  if (!e.lba?.url) return "";
  // « J'ai postulé » à côté du bouton (D130) : l'entreprise passe « Envoyée » à la date choisie
  return e.lba.formulaire
    ? `<div class="ent__actions"><a class="btn btn--sm" href="${esc(e.lba.url)}" target="_blank" rel="noopener">Postuler sur La Bonne Alternance<span class="visuellement-cache"> (nouvel onglet)</span></a>
       <label class="volet__date"><span>le</span><input type="date" data-lba-date value="${aujourdhui()}" max="${aujourdhui()}" aria-label="Date de candidature"></label>
       <button type="button" class="btn btn--sm" data-lba-postule="${e.id}">J'ai postulé</button></div>`
    : `<a class="ent__lien" href="${esc(e.lba.url)}" target="_blank" rel="noopener">Voir sur La Bonne Alternance<span class="visuellement-cache"> (nouvel onglet)</span></a>`;
}

/* « J'ai postulé » hors de l'application (D269) : site carrières, plateforme, sur place ;
   lien facultatif. L'entreprise passe « Envoyée » et entre dans le suivi, sans mail ni relance. */
function postuleAilleurs(e, onglet) {
  if (e.lba?.formulaire) return "";      // son propre « J'ai postulé » (D130)
  const lien = onglet === "carrieres" ? lienSur(e.carrieres) : "";
  return `<details class="ent__postule"><summary>J'ai postulé ailleurs</summary>
    <div class="ent__actions">
      <label class="volet__date"><span>le</span><input type="date" data-postule-date value="${aujourdhui()}" max="${aujourdhui()}" aria-label="Date de candidature"></label>
      <label class="volet__date"><span>lien (facultatif)</span><input type="url" data-postule-lien value="${esc(lien)}" placeholder="https://…" aria-label="Lien du site où tu as postulé"></label>
      <button type="button" class="btn btn--sm" data-postule="${e.id}">J'ai postulé</button>
    </div></details>`;
}

/* Onglet d'une entreprise à contacter : email validé, formulaire LBA, site carrières,
   adresse à valider (liste de son onglet : aValider), ou rien */
const ongletDe = e => e.email ? "pretes" : e.destinataire?.toutes_invalides ? "aucun" : e.lba?.formulaire ? "lba" : lienSur(e.carrieres) ? "carrieres"
  : (e.adresses || []).length ? "a_valider" : "aucun";
const AIDES = {
  pretes: "Leur email est trouvé : le Chasseur peut leur envoyer ta candidature (étape 3).",
  lba: "Pas d'email, mais un formulaire sur La Bonne Alternance. Postule là-bas, puis indique-le ici.",
  a_valider: "Ces adresses ne partent jamais seules, ni par l'envoi groupé ni par la campagne. Valide ou rejette chacune.",
  carrieres: "Grandes entreprises (500 salariés et plus) : elles recrutent par leur site carrières. Postule là-bas, ce n'est pas un échec.",
  aucun: "Pas d'email gardé : site non vérifié, ou formulaire de contact seulement (lien sur l'entreprise).",
  faites: "Elles sont aussi dans tes Candidatures, où tu suis leurs réponses.",
};
/* Pourquoi l'entreprise est là (D190) : origines calculées par le serveur */
const deLOrigine = e => source === "all" || !Array.isArray(e.origines)
  || e.origines.some(o => o.cle === source || (source === "autre" && ["secteur", "tous", "sirene"].includes(o.cle)));
const CLASSE_ORIGINE = { coeur: "chip--vert", transverse: "chip--gris", lba: "chip--lba" };
const etiquettesOrigine = e => (e.origines || []).map(o =>
  ` <span class="chip ${CLASSE_ORIGINE[o.cle] || "chip--gris"}">${esc(o.texte)}</span>`).join("");
const ETAPES_SUIVI = { envoye: "envoyée", a_relancer: "à relancer", relancee: "relancée", a_repondre: "à répondre", entretien: "entretien",
  reponse: "réponse reçue", acceptee: "acceptée", refus: "refusée", bounce: "adresse invalide" };
let contactees = [];   // candidatures spontanées envoyées (suivi)

const caseChoix = (id, nom) => `<input type="checkbox" class="ent__case" data-choisir="${id}"${selection.has(id) ? " checked" : ""}
  aria-label="Envoyer à ${esc(nom || "cette entreprise")}">`;

function ligne(e) {
  const onglet = ongletDe(e);
  const detail = onglet === "pretes"
    ? `Envoi à : ${esc(e.email)}${e.destinataire?.raison ? ` <span class="chip chip--gris" title="Pourquoi cette adresse">${esc(e.destinataire.raison)}</span>` : ""}${e.email_lba ? " (fourni par La Bonne Alternance)" : ""}`
    : onglet === "lba" ? "Formulaire de candidature sur La Bonne Alternance"
    : onglet === "carrieres" ? "Grande entreprise : candidature sur son site carrières"
    : e.formulaire ? "Pas d'email, mais un formulaire de contact sur son site"
    : e.site_non_verifie ? "Site non vérifié : ni son SIREN ni son nom trouvés sur un site, aucun email gardé"
    : "Ni email ni formulaire trouvés";
  // Formulaire de contact du site vérifié : moyen de candidature à la main (D161)
  const formulaire = onglet !== "pretes" && lienSur(e.formulaire)
    ? `<a class="ent__lien" href="${esc(lienSur(e.formulaire))}" target="_blank" rel="noopener">Ouvrir le formulaire de contact<span class="visuellement-cache"> (nouvel onglet)</span></a>` : "";
  const recherche = `${e.nom || ""} ${e.ville || ""} ${e.email || ""}`.toLowerCase();
  return `<li class="ent" data-search-text="${esc(recherche)}">
      ${onglet === "pretes" ? caseChoix(e.id, e.nom) : `<span class="ent__initiale" aria-hidden="true">${esc((e.nom || "?").trim()[0] || "?")}</span>`}
      <div class="ent__corps">
        <p class="ent__nom">${esc(e.nom || "Entreprise sans nom")}${e.nom_etablissement ? ` <span class="ent__etablissement">· ${esc(e.nom_etablissement)}</span>` : ""}${etiquettesAutresModes(e)}</p>
        <p class="ent__detail ent__origines">${etiquettesOrigine(e)}</p>
        <p class="ent__detail">${detail}${e.ville ? ` · ${esc(e.ville)}` : ""}${e.distance ? ` · ${esc(e.distance.texte)}` : ""}${e.trajet ? ` · <span title="En transports depuis chez toi, arrivée à 9 h un mardi">🚇 ${esc(e.trajet.texte)}</span>` : ""}</p>
        ${onglet === "pretes" ? choixDestinataire(e) : ""}
        ${onglet === "pretes" && (e.adresses || []).length > 1 ? `<details class="ent__adresses"><summary>Ses ${e.adresses.length} adresses</summary>${listeAdresses(e.adresses)}</details>`
          : onglet === "pretes" && (e.adresses || []).length ? `<p class="ent__detail">${etiquetteAdresse(e.adresses[0])}</p>` : ""}
        ${boutonLba(e)}
        ${onglet === "carrieres" ? `<div class="ent__actions"><a class="btn btn--sm" href="${esc(lienSur(e.carrieres))}" target="_blank" rel="noopener">Postuler sur leur site carrières<span class="visuellement-cache"> (nouvel onglet)</span></a></div>` : ""}
        ${formulaire}
        ${postuleAilleurs(e, onglet)}
      </div>
    </li>`;
}

/* « adresse (raison) » : bounce, adresse non destinée, domaine sans courrier (D252) */
const avecRaisons = (adresses, raisons) =>
  (adresses || []).map(a => esc(a) + ((raisons || {})[a] ? ` (${esc(raisons[a])})` : "")).join(", ");

/* Un seul destinataire par entreprise (D228) : l'adresse retenue, les autres
   en secours (après une adresse invalide seulement), un autre choix possible */
function choixDestinataire(e) {
  const d = e.destinataire || {};
  const possibles = (d.choix_possibles || []).filter(a => !(d.invalides || []).includes(a));
  const secours = (d.secours || []).length
    ? `<p class="ent__detail">Secours, seulement si l'adresse revient invalide : ${d.secours.map(esc).join(", ")}</p>` : "";
  const ecartees = (d.ecartees || []).length
    ? `<p class="ent__detail">Non visées : ${d.ecartees.map(x => `${esc(x.adresse)} (${esc(x.raison)})`).join(", ")}</p>` : "";
  // Adresse invalidée (bounce définitif D229, domaine sans courrier D252) : le secours est visé
  const invalides = (d.invalides || []).length
    ? `<p class="ent__detail">Invalide : ${avecRaisons(d.invalides, d.raisons_invalides)}</p>` : "";
  if (possibles.length < 2) return invalides + secours + ecartees;
  const options = [`<option value=""${d.manuel ? "" : " selected"}>Choix automatique</option>`,
    ...possibles.map(a => `<option value="${esc(a)}"${d.manuel && a === d.adresse ? " selected" : ""}>${esc(a)}</option>`)].join("");
  return `${invalides}${secours}${ecartees}<label class="ent__detail">Envoyer plutôt à
      <select data-destinataire="${e.id}" aria-label="Destinataire de ${esc(e.nom || "l'entreprise")}">${options}</select></label>`;
}

/* Revenue « adresse invalide » : le prochain envoi vise le secours (D228, D229) */
function ligneARenvoyer(r) {
  return `<li class="ent" data-search-text="${esc(`${r.nom || ""} ${r.adresse || ""}`.toLowerCase())}">
      ${caseChoix(r.id, r.nom)}
      <div class="ent__corps">
        <p class="ent__nom">${esc(r.nom || "Entreprise")} <span class="chip chip--gris">à renvoyer</span></p>
        <p class="ent__detail">Envoi à : ${esc(r.adresse)} <span class="chip chip--gris" title="Pourquoi cette adresse">${esc(r.raison)}</span></p>
        <p class="ent__detail">Invalide : ${avecRaisons(r.invalides, r.raisons_invalides)}</p>
      </div>
    </li>`;
}

/* Prête, mais pas parmi les prochaines détaillées (au-delà des 30 premières) : l'essentiel */
function lignePrete(p) {
  return `<li class="ent" data-search-text="${esc(`${p.nom || ""} ${p.ville || ""} ${p.adresses.join(" ")}`.toLowerCase())}">
      ${caseChoix(p.id, p.nom)}
      <div class="ent__corps">
        <p class="ent__nom">${esc(p.nom || "Entreprise")}</p>
        <p class="ent__detail">Envoi à : ${p.adresses.map(esc).join(", ")}${p.raison ? ` <span class="chip chip--gris" title="Pourquoi cette adresse">${esc(p.raison)}</span>` : ""}${p.ville ? ` · ${esc(p.ville)}` : ""}</p>
      </div>
    </li>`;
}

/* « Prêtes » : toutes celles que l'envoi viserait (stats.pretes, dans son ordre),
   détaillées quand elles sont parmi les prochaines */
function lignesPretes() {
  const detail = new Map((stats.prochaines || []).map(e => [e.id, e]));
  const renvois = new Map((stats.a_renvoyer || []).filter(r => r.adresse).map(r => [r.id, r]));
  return (stats.pretes || []).flatMap(p => {
    if (renvois.has(p.id)) return [ligneARenvoyer(renvois.get(p.id))];
    const e = detail.get(p.id);
    if (e) return deLOrigine(e) && pres(e) ? [{ e, html: null }] : [];
    return [lignePrete(p)];
  });
}

function rendreSelection() {
  const pretes = new Set((stats?.pretes || []).map(p => p.id));
  [...selection].forEach(id => { if (!pretes.has(id)) selection.delete(id); });   // envoyées ou plus prêtes
  const barre = document.querySelector("[data-selection]");
  if (barre) barre.hidden = filtre !== "pretes" || !pretes.size;
  const n = document.querySelector("[data-selection-nombre]");
  if (n) n.textContent = `${fmt(selection.size)} cochée${selection.size > 1 ? "s" : ""} sur ${fmt(pretes.size)}`;
  const bouton = document.querySelector('[data-sp-bouton="envoyer"]');
  if (bouton && !stats?.en_cours) {
    bouton.disabled = !selection.size;
    bouton.textContent = selection.size ? `Envoyer la sélection (${selection.size})` : "Envoyer la sélection";
  }
}

function ligneContactee(c) {
  const recherche = `${c.entreprise || ""} ${c.contact || ""}`.toLowerCase();
  return `<li class="ent" data-search-text="${esc(recherche)}">
      <span class="ent__initiale" aria-hidden="true">${esc((c.entreprise || "?").trim()[0] || "?")}</span>
      <div class="ent__corps">
        <p class="ent__nom">${esc(c.entreprise || "Entreprise")}${etiquettesAutresModes(c)}</p>
        <p class="ent__detail">${c.historique ? "Contactée avant la refonte" : `Contactée${c.date ? ` ${esc(dateFr(c.date))}` : ""}`}${
          c.contact ? ` · ${esc(c.contact)}` : ""} · ${esc(ETAPES_SUIVI[c.statut] || c.statut)}</p>
        <a class="ent__lien" href="#candidatures">Voir dans Candidatures</a>
      </div>
    </li>`;
}

function rendreTable() {
  const el = document.querySelector('[data-list="spontanees"]');
  if (!el || !stats) return;
  // Les prochaines entreprises (ordre de la recherche d'emails et de l'envoi) ;
  // une fois contactées, elles sont dans Candidatures (D110)
  const prochaines = stats.prochaines || [];
  const compte = { pretes: 0, lba: 0, carrieres: 0, aucun: 0 };
  prochaines.forEach(e => { compte[ongletDe(e)]++; });
  compte.pretes = (stats.pretes || []).length;
  compte.faites = contactees.length;
  compte.a_valider = enAttente().length;   // toutes, pas seulement les prochaines
  for (const [k, n] of Object.entries(compte)) {
    const nb = document.querySelector(`[data-sp-nombre="${k}"]`);
    if (nb) nb.textContent = fmt(n);
  }
  document.querySelectorAll('[data-filters="spontanees"] [data-filter]').forEach(b =>
    b.setAttribute("aria-pressed", String(b.dataset.filter === filtre)));
  const aide = document.querySelector("[data-sp-aide]");
  if (aide) aide.textContent = AIDES[filtre] || "";
  const bloc = document.querySelector("[data-a-valider]");
  if (bloc) bloc.hidden = filtre !== "a_valider" || !enAttente().length;
  const origine = document.querySelector("[data-sp-origine]");
  if (origine) origine.hidden = filtre === "a_valider";   // toutes origines : aucune adresse oubliée
  const items = filtre === "a_valider" ? lignesAValider()
    : filtre === "faites" ? contactees.filter(deLOrigine).map(ligneContactee)
    : filtre === "pretes" ? lignesPretes().map(x => typeof x === "string" ? x : ligne(x.e))
    : trierSp(prochaines.filter(e => ongletDe(e) === filtre && deLOrigine(e) && pres(e))).map(ligne);
  el.innerHTML = items.length ? items.join("") : '<li class="ent-liste__vide">Rien ici pour l\'instant.</li>';
  rendreSelection();
}

/* Ligne d'état de chaque étape, d'après les chiffres du mode */
function rendreKpis() {
  if (!stats) return;
  const set = (k, v) => { const e = document.querySelector(`[data-sp-etat="${k}"]`); if (e) e.textContent = v; };
  const n = (x, un, plusieurs) => `${fmt(x)} ${x > 1 ? plusieurs : un}`;
  const lba = stats.par_source?.lba?.entreprises;
  set("fetch", stats.raw ? `${n(stats.raw, "trouvée", "trouvées")}${lba ? `, dont ${fmt(lba)} par La Bonne Alternance` : ""}.`
    : "Aucune entreprise pour l'instant.");
  set("scraper", `${n(stats.avec_email, "email trouvé", "emails trouvés")}${stats.a_postuler_lba
    ? `, ${n(stats.a_postuler_lba, "entreprise joignable", "entreprises joignables")} par La Bonne Alternance` : ""}${
    stats.a_scraper ? `. ${n(stats.a_scraper, "entreprise", "entreprises")} à chercher.` : "."}`);
  set("envoyer", stats.a_envoyer ? `${n(stats.a_envoyer, "entreprise prête", "entreprises prêtes")} à recevoir ta candidature.`
    : "Aucune entreprise prête pour l'instant.");
  const btnTrouver = document.querySelector('[data-sp-bouton="fetch"]');
  if (btnTrouver) btnTrouver.textContent = stats.raw ? "En trouver d'autres" : "Trouver des entreprises";
  const raw = document.querySelector('[data-sp="raw"]');
  if (raw) raw.textContent = fmt(stats.raw);
  rendreParSource(stats.par_source || {});

  // Compteur du menu : entreprises prêtes à recevoir la candidature
  majCompteur("spontanees", stats.a_envoyer || 0, `${stats.a_envoyer || 0} prêtes à envoyer`);
  const ae = document.querySelector('[data-stat="avec_email"]');
  if (ae) ae.textContent = fmt(stats.avec_email);
  const en = document.querySelector('[data-stat="envoyes"]');
  if (en) en.textContent = fmt(stats.mail_envoye);
  const tx = stats.avec_email ? Math.round((stats.mail_envoye / stats.avec_email) * 100) : 0;
  const bar = document.querySelector('[data-stat="taux-bar"]');
  if (bar) bar.style.width = `${tx}%`;
  const lbl = document.querySelector('[data-stat="taux"]');
  if (lbl) lbl.textContent = `${tx} % de taux d'envoi`;
}

/* Surligne l'étape active du pipeline + affiche l'état et le message */
function rendrePipe() {
  const pipe = document.querySelector("[data-pipe]");
  // Reset
  document.querySelectorAll("[data-step]").forEach(s => {
    s.classList.remove("is-active");
    const msg = s.querySelector("[data-step-msg]");
    if (msg) msg.textContent = "";
  });
  if (pipe) pipe.classList.remove("is-running");

  if (stats?.en_cours && stats.etape) {
    if (pipe) pipe.classList.add("is-running");
    const s = document.querySelector(`[data-step="${stats.etape}"]`);
    if (s) {
      s.classList.add("is-active");
      const msg = s.querySelector("[data-step-msg]");
      if (msg && stats.message) msg.textContent = stats.message;
      // Barre de progression (si un pourcentage est remonté)
      const pct = stats.pourcentage ?? 0;
      const bar = s.querySelector("[data-step-progress-bar]");
      const lbl = s.querySelector("[data-step-progress-pct]");
      if (bar) bar.style.width = pct + "%";
      if (lbl) lbl.textContent = pct + "%";
    }
  }
}

/* Bandeau du mode test : option du compte, ou envoi de test en cours */
function rendreModeTest() {
  const bandeau = document.querySelector("[data-sp-mode-test]");
  if (!bandeau) return;
  const actif = !!(compte && compte.mode_test) || !!(stats?.en_cours && stats.mode_test);
  bandeau.hidden = !actif;
  const adr = document.querySelector("[data-sp-mode-test-adresse]");
  if (adr) adr.textContent = compte ? compte.adresse : "ton adresse d'expédition";
}

/* « Passer en envoi réel » : coupe le mode essai du compte d'envoi, après confirmation */
async function passerEnEnvoiReel() {
  if (!confirm("Les prochains envois partiront vraiment vers les entreprises. Continuer ?")) return;
  try { compte = (await api.modeTestCompte(false)).compte || { ...compte, mode_test: false }; }
  catch (err) { alert(err.message); return; }
  rendreModeTest();
}

/* Ce que « Trouver des entreprises » ne cherchera pas, dit avant tout lancement */
function rendreAvertissement() {
  const bandeau = document.querySelector("[data-sp-avertissement]");
  if (!bandeau) return;
  const texte = stats?.avertissement_recuperer || "";
  bandeau.hidden = !texte;
  bandeau.textContent = texte;
}

/* Maximum d'un lancement : le plafond, borné par ce qui reste à traiter
   (entreprises à scraper, entreprises à contacter dans ce mode) */
function rendreMaximums() {
  const dispo = { scrapees: stats?.a_scraper, mails: stats?.a_envoyer };
  const textes = { scrapees: "aucune entreprise à scraper", mails: "aucune entreprise à contacter" };
  for (const [cle, n] of Object.entries(dispo)) {
    const champ = document.querySelector(`[data-limite="${cle}"]`);
    const etiquette = document.querySelector(`[data-limite-max="${cle}"]`);
    if (!champ || typeof n !== "number") continue;
    const plafond = parseInt(champ.dataset.plafond, 10) || n;
    const maximum = Math.min(plafond, n);
    champ.max = String(Math.max(maximum, 1));
    if (maximum >= 1 && parseInt(champ.value, 10) > maximum) champ.value = maximum;
    if (etiquette) {
      etiquette.textContent = maximum < 1 ? textes[cle]
        : `max ${maximum}${maximum < plafond ? `, ${n} disponible${n > 1 ? "s" : ""}` : ""}`;
    }
  }
}

/* Onglet « Adresses à valider » (D216) : chaque adresse se valide ou se rejette ;
   une adresse rejetée reste visible en bas, validable quand même */
const enAttente = () => aValider.filter(e => e.emails.length || e.ecartees_ia.length);

function adresseAValider(e, a) {
  const bouton = (action, texte, classe = "") => `<button type="button" class="btn btn--sm${classe}" data-adresse-action="${action}"
      data-adresse="${esc(a.adresse)}" data-entreprise="${e.id}">${texte}<span class="visuellement-cache"> ${esc(a.adresse)}</span></button>`;
  const boutons = a.validation === "douteuse" ? bouton("valider", "Valider") + bouton("rejeter", "Rejeter", " btn--ghost")
    : a.validation === "ecartee_ia" ? bouton("valider", "Valider quand même") + bouton("rejeter", "Rejeter", " btn--ghost")
    : a.validation === "rejetee" ? bouton("valider", "Valider quand même") : "";
  return `<div class="ent__actions a-valider__adresse"><span class="a-valider__email">${esc(a.adresse)}</span> ${etiquetteAdresse(a)} ${boutons}</div>`;
}

function ligneAValider(e, adresses) {
  const recherche = `${e.nom || ""} ${e.ville || ""} ${adresses.map(a => a.adresse).join(" ")}`.toLowerCase();
  const site = lienSur(e.site);
  return `<li class="ent" data-search-text="${esc(recherche)}">
      <span class="ent__initiale" aria-hidden="true">${esc((e.nom || "?").trim()[0] || "?")}</span>
      <div class="ent__corps">
        <p class="ent__nom">${esc(e.nom || "Entreprise sans nom")}${e.a_la_main ? ' <span class="chip chip--ambre">site reconnu à son titre seul</span>' : ""}</p>
        <p class="ent__detail">${esc([e.ville, e.preuve_site].filter(Boolean).join(" · "))}</p>
        ${site ? `<a class="ent__lien" href="${esc(site)}" target="_blank" rel="noopener">${esc(e.site)}<span class="visuellement-cache"> (nouvel onglet)</span></a>` : ""}
        ${adresses.map(a => adresseAValider(e, a)).join("")}
        ${adresses.filter(a => a.validation === "douteuse").length > 1 ? `<div class="ent__actions"><button type="button" class="btn btn--sm" data-adresse-action="tout"
          data-entreprise="${e.id}">Tout valider</button></div>` : ""}
      </div>
    </li>`;
}

function lignesAValider() {
  const rejetees = aValider.filter(e => e.rejetees.length)
    .map(e => ligneAValider(e, e.rejetees.map(adresse => ({ adresse, validation: "rejetee" }))));
  return [...enAttente().map(e => ligneAValider(e, e.adresses)),
    ...(rejetees.length ? ['<li class="a-valider__titre">Adresses rejetées</li>', ...rejetees] : [])];
}

async function agirSurAdresse(bouton) {
  bouton.disabled = true;
  try {
    const agir = { valider: api.spValiderAdresse, rejeter: api.spRejeterAdresse, tout: api.spValider }[bouton.dataset.adresseAction];
    await agir(parseInt(bouton.dataset.entreprise, 10), bouton.dataset.adresse);
  } catch (err) { alert(err.message); }
}

/* Répartition par source : entreprises, emails, envoyés, réponses, entretiens */
function rendreParSource(ps) {
  const liste = document.querySelector('[data-list="par-source"]');
  if (!liste) return;
  const lignes = [["Sirene", ps.sirene], ["La Bonne Alternance", ps.lba], ["Les deux", ps.les_deux]];
  liste.innerHTML = lignes.filter(([, l]) => l).map(([nom, l]) => `
    <tr><th scope="row">${nom}</th><td>${fmt(l.entreprises)}</td><td>${fmt(l.avec_email)}</td>
      <td>${fmt(l.envoyes)}</td><td>${fmt(l.reponses)}</td><td>${fmt(l.entretiens)}</td></tr>`).join("");
}

/* « Lancer une recherche » (D266) : avancement, puis état simple de la dernière */
const ETATS_CAMPAGNE = { en_cours: "en cours", terminee: "terminée", arretee: "arrêtée", erreur: "en erreur", interrompue: "interrompue" };
let _suiviCampagne = null;
let _campagneVue = false;    // vue en cours : la liste est rechargée à sa fin
async function rendreCampagne() {
  const bloc = document.querySelector("[data-campagne-bloc]");
  if (!bloc) return;
  clearTimeout(_suiviCampagne);
  let c;
  try { c = await api.spCampagne(); } catch (_) { return; }
  bloc.querySelector("[data-campagne-lancer]").disabled = c.en_cours;
  bloc.querySelector("[data-campagne-arreter]").hidden = !c.en_cours;
  const avancement = bloc.querySelector("[data-campagne-avancement]");
  avancement.hidden = !c.en_cours || !c.texte;
  avancement.textContent = c.texte || "";
  const d = c.derniere;
  const derniere = bloc.querySelector("[data-campagne-derniere]");
  derniere.hidden = c.en_cours || !d;
  derniere.textContent = !d ? "" : `Dernière recherche : ${d.debut}${d.fin ? ` → ${d.fin}` : ""}, ${ETATS_CAMPAGNE[d.etat] || d.etat}.`
    + (c.erreur ? ` ${c.erreur}` : "");
  bloc.querySelector("[data-campagne-resultat]").innerHTML = c.en_cours || !d ? ""
    : d.resultat.map(l => `<li>${esc(l)}</li>`).join("");
  if (c.en_cours) {
    _campagneVue = true;
    _suiviCampagne = setTimeout(rendreCampagne, 3000);
  } else if (_campagneVue) {
    _campagneVue = false;
    Spontanees.charger();          // « Prêtes » à jour
  }
}

async function lancerCampagne() {
  const modes = [...document.querySelectorAll("[data-campagne-mode]:checked")].map(c => c.value);
  const cible = parseInt(document.querySelector("[data-campagne-cible]")?.value, 10) || 30;
  if (!modes.length) { alert("Coche au moins un mode."); return; }
  try { await api.spCampagneLancer(modes, cible); } catch (err) { alert(err.message); return; }
  rendreCampagne();
}

async function arreterCampagne() {
  try { await api.spCampagneArreter(); } catch (err) { alert(err.message); }
  rendreCampagne();
}

/* Envoi programmé (D274) : la liste du jour, à valider (la sélection cochée,
   sinon les premières jusqu'à l'objectif) ou à annuler ; l'envoi en cours */
let jourBranche = false;
let jourCourant = null;          // dernier état lu : le clic le relit (attaché une seule fois)
async function rendreJourProgramme() {
  const bloc = document.querySelector("[data-prog-jour]");
  if (!bloc) return;
  let d;
  try { d = await api.programmation(); } catch (_) { bloc.hidden = true; return; }
  // Cinq états de l'envoi (D278) : validé en attente, en cours, en pause, plage finie avec un reste, terminé
  const visible = d.reglages.actif && (d.a_valider || d.en_cours || Boolean(d.etat_envoi)
    || d.etat === "prete" || d.etat === "recherche");
  bloc.hidden = !visible;
  if (!visible) return;
  bloc.querySelector("[data-prog-jour-texte]").textContent = `Envoi programmé : ${d.texte}`;
  const relances = d.relances || [];
  bloc.querySelector("[data-prog-relances]").hidden = !relances.length;
  // Jamais cochées d'avance (D280) ; 10 par jour au plus
  bloc.querySelector("[data-prog-relances-max]").textContent = d.relances_max ?? "";
  bloc.querySelector("[data-prog-relances-liste]").innerHTML = relances.map(r =>
    `<li><label><input type="checkbox" data-prog-relance="${r.id}"> <strong>${esc(r.nom)}</strong> · ${esc(r.adresse)}</label></li>`).join("");
  bloc.dataset.etat = d.etat_envoi || d.etat || "";
  jourCourant = d;
  bloc.querySelector("[data-prog-valider]").hidden = !d.a_valider;
  bloc.querySelector("[data-prog-annuler]").hidden = !(d.a_valider || d.en_cours || d.etat === "prete");
  if (jourBranche) return;
  jourBranche = true;
  bloc.addEventListener("click", async e => {
    const valider = e.target.closest("[data-prog-valider]");
    const annuler = e.target.closest("[data-prog-annuler]");
    if (!valider && !annuler) return;
    const ids = [...selection];
    const relances = [...bloc.querySelectorAll("[data-prog-relance]:checked")].map(c => parseInt(c.dataset.progRelance, 10));
    if (valider && relances.length > (jourCourant?.relances_max ?? 10)) {
      alert(`${jourCourant?.relances_max ?? 10} relance(s) au plus aujourd'hui : décoche-en.`); return;
    }
    const question = (relances.length ? `${relances.length} relance(s) cochée(s) partiront aussi. ` : "")
      + (ids.length ? `Programmer l'envoi aux ${ids.length} entreprise(s) cochée(s), étalé sur la plage du jour ?`
        : "Valider la liste du jour ? Les mails partiront un par un, étalés sur la plage d'envoi.")
      + (jourCourant?.mode_essai ? " Mode essai : cette validation ne vaudra pas pour un envoi réel." : "");
    if (valider && !confirm(question)) return;
    if (annuler && !confirm("Ne rien envoyer aujourd'hui ? Les entreprises restent prêtes pour le prochain jour d'envoi.")) return;
    try {
      if (valider) { await api.validerProgrammation(ids, relances); selection.clear(); rendreSelection(); }
      else await api.annulerProgrammation();
    } catch (err) { alert(err.message); }
    rendreJourProgramme();
  });
}

/* Mails qui ont pu partir pendant une coupure (D279) : « Il est parti » ou
   « Renvoyer » ; sinon le planificateur les cherche dans les messages envoyés */
let incertainsBranche = false;
async function rendreIncertains() {
  const bloc = document.querySelector("[data-incertains]");
  if (!bloc) return;
  let d;
  try { d = await api.incertains(); } catch (_) { bloc.hidden = true; return; }
  const liste = d.incertains || [];
  bloc.hidden = !liste.length;
  bloc.querySelector("[data-incertains-liste]").innerHTML = liste.map(i => `<li class="incertains__ligne">
      <span><strong>${esc(i.nom)}</strong> · ${esc(dateLisible(i.le, { heure: true }))}${i.essai ? " · essai" : ""}${i.controle ? "" : " · à vérifier toi-même"}</span>
      <span class="incertains__boutons">
        <button type="button" class="btn btn--ghost" data-incertain-parti="${i.entreprise_id}">Il est parti</button>
        <button type="button" class="btn btn--ghost" data-incertain-renvoyer="${i.entreprise_id}">Renvoyer</button>
      </span></li>`).join("");
  if (incertainsBranche) return;
  incertainsBranche = true;
  bloc.addEventListener("click", async e => {
    const parti = e.target.closest("[data-incertain-parti]");
    const renvoyer = e.target.closest("[data-incertain-renvoyer]");
    if (!parti && !renvoyer) return;
    if (renvoyer && !confirm("Le remettre dans la file ? Vérifie d'abord dans tes messages envoyés : "
      + "s'il y est déjà, l'entreprise le recevrait deux fois.")) return;
    try {
      if (parti) await api.incertainParti(parseInt(parti.dataset.incertainParti, 10));
      else await api.incertainRenvoyer(parseInt(renvoyer.dataset.incertainRenvoyer, 10));
    } catch (err) { alert(err.message); }
    rendreIncertains();
    rendreJourProgramme();
  });
}

/* « Envoyer la sélection » : seulement les entreprises cochées, à l'adresse montrée */
async function envoyerSelection() {
  const ids = [...selection];
  if (!ids.length) { alert("Coche d'abord les entreprises à qui envoyer, dans « Prêtes à envoyer »."); return; }
  const essai = compte?.mode_test ? " Mode essai : les mails arriveront dans ta propre boîte." : "";
  if (!confirm(`Envoyer ta candidature (${MODE}) à ${ids.length} entreprise${ids.length > 1 ? "s" : ""} ?${essai}`)) return;
  const r = await api.spEnvoyer(ids);
  const el = document.querySelector("[data-confirmation]");
  if (el) {
    el.classList.remove("is-erreur");
    el.textContent = `Envoi lancé : ${r.selection ?? ids.length} entreprise(s) cochée(s)`
      + (r.limite < (r.selection ?? ids.length) ? `, ${r.limite} au plus pour ce lancement` : "")
      + (r.mode_test ? ". Mode essai : tout part vers ton adresse d'expédition" : "") + ".";
    el.hidden = false;
  }
  selection.clear();
}

function fmt(n) { return (n ?? 0).toLocaleString("fr-FR"); }
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, m => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
}

/* Distance (D220) : filtre « Moins de N km » et tri « Plus proches » des
   prochaines entreprises ; l'ordre de la recherche d'emails et de l'envoi ne change pas */
const pres = e => (distanceMax === "all" || (e.distance && e.distance.km <= Number(distanceMax)))
  && dansLeTemps(e, trajetMax, garderSansDuree);         // sans durée connue : visible par défaut (D263)
const trierSp = liste => triSp === "proches" ? [...liste].sort((a, b) =>
  (a.distance == null) - (b.distance == null) || (a.distance?.km ?? 0) - (b.distance?.km ?? 0))
  : triSp === "trajet" ? [...liste].sort(parTrajet) : liste;

async function chargerReglageDistance() {
  if (reglageDistance) return;
  try { reglageDistance = await api.distance(); } catch (_) { return; }
  const aDesPoints = Object.keys(reglageDistance.points || {}).length > 0;
  const menu = document.querySelector("[data-sp-distance]");
  const triMenu = document.querySelector("[data-sp-tri]");
  if (menu) menu.disabled = !aDesPoints;
  if (menu && aDesPoints && reglageDistance.rayon_km) {
    menu.value = String(reglageDistance.rayon_km);
    distanceMax = menu.value;
  }
  // Trajet (D263) : seulement avec une adresse de domicile
  const domicile = Boolean((reglageDistance.points || {}).domicile);
  document.querySelectorAll("[data-trajet-sp]").forEach(el => { el.disabled = !domicile; });
  triMenu?.querySelector('option[value="proches"]')?.toggleAttribute("disabled", !aDesPoints);
  triMenu?.querySelector('option[value="trajet"]')?.toggleAttribute("disabled", !domicile);
}

export const Spontanees = {
  async charger() {
    try { stats = await api.spStats(); } catch (_) { stats = null; }
    try { compte = (await api.compteEnvoi()).compte; } catch (_) { compte = null; }
    try { aValider = await api.spAValider(); } catch (_) { aValider = []; }
    try { contactees = (await api.suivi()).filter(c => c.type === "spontanee"); } catch (_) { contactees = []; }
    await chargerReglageDistance();
    if (!this._brancheEssai) {
      document.querySelector("[data-sp-envoi-reel]")?.addEventListener("click", passerEnEnvoiReel);
      document.querySelector("[data-sp-source]")?.addEventListener("change", e => { source = e.target.value; rendreTable(); });
      document.querySelector("[data-sp-distance]")?.addEventListener("change", e => { distanceMax = e.target.value; rendreTable(); });
      document.querySelector("[data-sp-tri]")?.addEventListener("change", e => { triSp = e.target.value; rendreTable(); });
      document.querySelector("[data-sp-trajet]")?.addEventListener("change", e => { trajetMax = e.target.value; rendreTable(); });
      document.querySelector("[data-sp-sans-duree]")?.addEventListener("change", e => {
        garderSansDuree = e.target.checked;
        rendreTable();
      });
      this._brancheEssai = true;
    }
    rendreCampagne();
    rendreJourProgramme();
    rendreIncertains();
    if (!this._brancheSelection) {
      const liste = document.querySelector('[data-list="spontanees"]');
      liste?.addEventListener("change", e => {
        const c = e.target.closest("[data-choisir]");
        if (!c) return;
        const id = parseInt(c.dataset.choisir, 10);
        if (c.checked) selection.add(id); else selection.delete(id);
        rendreSelection();
      });
      const cocher = oui => {
        liste?.querySelectorAll("[data-choisir]").forEach(c => {
          c.checked = oui;
          const id = parseInt(c.dataset.choisir, 10);
          if (oui) selection.add(id); else selection.delete(id);
        });
        rendreSelection();
      };
      document.querySelector("[data-tout-cocher]")?.addEventListener("click", () => cocher(true));
      document.querySelector("[data-tout-decocher]")?.addEventListener("click", () => cocher(false));
      document.querySelector("[data-campagne-lancer]")?.addEventListener("click", lancerCampagne);
      document.querySelector("[data-campagne-arreter]")?.addEventListener("click", arreterCampagne);
      this._brancheSelection = true;
    }
    if (!this._brancheValider) {
      document.querySelector('[data-list="spontanees"]')?.addEventListener("click", async e => {
        const bouton = e.target.closest("[data-adresse-action]");
        if (!bouton) return;
        await agirSurAdresse(bouton);
        this.charger();
      });
      // Destinataire choisi à la main (D228)
      document.querySelector('[data-list="spontanees"]')?.addEventListener("change", async e => {
        const choix = e.target.closest("[data-destinataire]");
        if (!choix) return;
        choix.disabled = true;
        try { await api.spDestinataire(parseInt(choix.dataset.destinataire, 10), choix.value); }
        catch (err) { alert(err.message); }
        this.charger();
      });
      this._brancheValider = true;
    }
    // « J'ai postulé » après une candidature sur La Bonne Alternance (D130) ou ailleurs (D269)
    if (!this._branchePostule) {
      document.querySelector('[data-list="spontanees"]')?.addEventListener("click", async e => {
        const bouton = e.target.closest("[data-lba-postule], [data-postule]");
        if (!bouton) return;
        const zone = bouton.parentElement;
        bouton.disabled = true;
        try {
          if (bouton.dataset.postule) {    // ailleurs (D269), lien facultatif
            await api.postule(parseInt(bouton.dataset.postule, 10), zone.querySelector("[data-postule-date]")?.value,
                              zone.querySelector("[data-postule-lien]")?.value || "");
          } else {
            await api.postuleLba(parseInt(bouton.dataset.lbaPostule, 10), zone.querySelector("[data-lba-date]")?.value);
          }
          document.dispatchEvent(new Event("candidatures:maj"));
          this.charger();
        } catch (err) {
          alert(err.message);
          bouton.disabled = false;
        }
      });
      this._branchePostule = true;
    }
    rendreModeTest();
    rendreAvertissement();
    rendreMaximums();
    rendreKpis();
    rendreTable();
    rendrePipe();
  },

  setFiltre(f) { filtre = f; rendreTable(); },
  // Met à jour les cartes du pipeline depuis un état frais (appelé par le polling)
  majPipe(etatFrais) {
    stats = { ...(stats || {}), ...etatFrais };
    rendrePipe();
    rendreModeTest();
  },

  async action(nom) {
    try {
      if (nom === "envoyer") {
        await envoyerSelection();
        this.charger();
        return;
      }
      const cle = { fetch: "entreprises", scraper: "scrapees", revalider: "revalidations" }[nom];
      const lancer = { fetch: api.spFetch, scraper: api.spScraper, revalider: api.spRevalider }[nom];
      if (lancer) {
        const demandee = limite(cle);
        confirmerLancement(cle, demandee, await lancer(demandee));
      }
      this.charger();
    } catch (e) {
      alert(e.message);
    }
  },
};

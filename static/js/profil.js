/* ============================================================================
   profil.js — gestion du formulaire profil utilisateur
   - champs simples : [data-profil="..."]
   - tags : [data-tags="..."] + [data-tags-input="..."]
   - projets : [data-projets] (liste de cartes nom/url/description)
   ============================================================================ */

import { api, avecMode } from "./api.js";
import { CopieProfil } from "./copie_profil.js";
import { ImportCV } from "./import_cv.js";

const _tags = {};
let _modeProfilCourant = "alternance";   // mode du profil actuellement affiché
let _projets = [];
let _reference = null;   // formulaire tel que chargé ou enregistré en dernier (JSON), D121

/* ── Tags ──────────────────────────────────────────────────────────────── */
function rendreTags(champ) {
  const c = document.querySelector(`[data-tags="${champ}"]`);
  if (!c) return;
  c.innerHTML = "";
  (_tags[champ] || []).forEach((v, i) => {
    const el = document.createElement("li");
    el.className = "tag";
    el.innerHTML = `<span>${esc(v)}</span><button type="button" class="tag__x" data-rm="${i}"
      aria-label="Retirer ${esc(v)}">×</button>`;
    c.appendChild(el);
  });
}
/* Ajoute la saisie en cours comme étiquette (sans doublon) et vide le champ */
function validerSaisieTag(champ, input) {
  const v = (input?.value || "").trim();
  if (v && !(_tags[champ] || []).some(t => t.toLowerCase() === v.toLowerCase())) {
    (_tags[champ] = _tags[champ] || []).push(v);
    rendreTags(champ);
  }
  if (input) input.value = "";
}
function brancherTags(champ) {
  const input = document.querySelector(`[data-tags-input="${champ}"]`);
  const c = document.querySelector(`[data-tags="${champ}"]`);
  if (!input || !c) return;
  input.addEventListener("keydown", e => {
    if (e.key === "Enter") {
      e.preventDefault();
      validerSaisieTag(champ, input);
    }
  });
  // Choix dans la liste suggérée (datalist) : pas de touche Entrée, la
  // valeur arrive d'un coup ; elle devient une étiquette tout de suite
  input.addEventListener("input", e => {
    const options = input.list ? [...input.list.options].map(o => o.value) : [];
    if (e.inputType !== "insertText" && options.includes(input.value)) validerSaisieTag(champ, input);
  });
  // Champ quitté avec une saisie non validée : elle n'est pas perdue
  input.addEventListener("change", () => validerSaisieTag(champ, input));
  c.addEventListener("click", e => {
    const i = e.target.closest("[data-rm]")?.dataset.rm;
    if (i !== undefined) {
      _tags[champ].splice(Number(i), 1);
      rendreTags(champ);
      input.focus();   // le bouton retiré disparaît : le focus revient au champ
    }
  });
}

function avecSaisieEnCours(champ) {
  const liste = [...(_tags[champ] || [])];
  const v = (document.querySelector(`[data-tags-input="${champ}"]`)?.value || "").trim();
  if (v && !liste.some(t => t.toLowerCase() === v.toLowerCase())) liste.push(v);
  return liste;
}

/* ── Projets ───────────────────────────────────────────────────────────── */
function echap(s) { return esc(s || ""); }

function rendreProjets() {
  const c = document.querySelector("[data-projets]");
  if (!c) return;
  c.innerHTML = "";
  _projets.forEach((p, i) => {
    const el = document.createElement("div");
    el.className = "projet";
    el.innerHTML = `
      <button type="button" class="lien-bouton projet__rm" data-projet-rm="${i}">Retirer ce projet</button>
      <div class="projet__grid">
        <label class="field"><span class="field__label">Nom du projet</span>
          <input class="field__input" data-pj="${i}:nom" type="text" value="${echap(p.nom)}" placeholder="Mon projet"></label>
        <label class="field"><span class="field__label">Lien (GitHub…)</span>
          <input class="field__input" data-pj="${i}:url" type="text" value="${echap(p.url)}" placeholder="github.com/..."></label>
        <label class="field field--full"><span class="field__label">Description</span>
          <textarea class="field__area" data-pj="${i}:description" rows="2" placeholder="Ce que fait le projet, les technos utilisées…">${echap(p.description)}</textarea></label>
      </div>`;
    c.appendChild(el);
  });
}

function lireProjetsDepuisDOM() {
  document.querySelectorAll("[data-pj]").forEach(el => {
    const [i, champ] = el.dataset.pj.split(":");
    if (_projets[i]) _projets[i][champ] = el.value;
  });
}

function brancherProjets() {
  const btn = document.querySelector("[data-projet-add]");
  const c = document.querySelector("[data-projets]");
  if (btn) btn.addEventListener("click", () => {
    lireProjetsDepuisDOM();
    _projets.push({ nom: "", url: "", description: "" });
    rendreProjets();
  });
  if (c) c.addEventListener("click", e => {
    const i = e.target.closest("[data-projet-rm]")?.dataset.projetRm;
    if (i !== undefined) { lireProjetsDepuisDOM(); _projets.splice(Number(i), 1); rendreProjets(); }
  });
}

/* ── Job : mon expérience par domaine (D211) ───────────────────────────── */
let _experiences = [];
let _domainesExperience = [];

function rendreExperiences() {
  const c = document.querySelector("[data-experiences]");
  if (!c) return;
  c.innerHTML = _experiences.map((x, i) => `
    <div class="experience">
      <select class="field__input" data-exp="${i}:domaine" aria-label="Domaine ${i + 1}">
        <option value="">Choisis un domaine</option>
        ${_domainesExperience.map(d => `<option value="${esc(d.cle)}"${d.cle === x.domaine ? " selected" : ""}>${esc(d.libelle)}</option>`).join("")}
      </select>
      <input class="field__input" type="number" min="1" max="600" step="1" inputmode="numeric" data-exp="${i}:mois"
             aria-label="Mois d'expérience, domaine ${i + 1}" placeholder="Mois" value="${esc(x.mois ?? "")}">
      <button class="btn btn--sm btn--ghost" type="button" data-experience-rm="${i}" aria-label="Retirer le domaine ${i + 1}">Retirer</button>
    </div>`).join("");
}

function lireExperiences() {
  document.querySelectorAll("[data-exp]").forEach(el => {
    const [i, champ] = el.dataset.exp.split(":");
    if (_experiences[i]) _experiences[i][champ] = el.value;
  });
  return _experiences.filter(x => x.domaine && x.mois).map(x => ({ domaine: x.domaine, mois: Number(x.mois) }));
}

function brancherExperiences() {
  document.querySelector("[data-experience-add]")?.addEventListener("click", () => {
    lireExperiences();
    _experiences.push({ domaine: "", mois: "" });
    rendreExperiences();
  });
  document.querySelector("[data-experiences]")?.addEventListener("click", e => {
    const i = e.target.closest("[data-experience-rm]")?.dataset.experienceRm;
    if (i !== undefined) { lireExperiences(); _experiences.splice(Number(i), 1); rendreExperiences(); }
  });
}

async function chargerExperiences(liste) {
  try { _domainesExperience = (await api.criteresOptions()).experience_domaines || []; } catch (_) { _domainesExperience = []; }
  _experiences = (Array.isArray(liste) ? liste : []).map(x => ({ ...x }));
  rendreExperiences();
}

/* ── Les cinq parties (D147) : une affichée à la fois, état de chacune ─── */
const PARTIES = ["toi", "mode", "parcours", "recherche", "documents"];
let _partie = "toi";

function montrerPartie(cle, { focus = false } = {}) {
  _partie = cle;
  document.querySelectorAll("[data-partie]").forEach(p => { p.hidden = p.dataset.partie !== cle; });
  document.querySelectorAll("[data-partie-lien]").forEach(b => {
    if (b.dataset.partieLien === cle) b.setAttribute("aria-current", "step");
    else b.removeAttribute("aria-current");
  });
  const suivante = PARTIES[PARTIES.indexOf(cle) + 1];
  const bouton = document.querySelector("[data-partie-suivante]");
  bouton.hidden = !suivante;
  if (suivante) {
    const titre = document.querySelector(`[data-partie-lien="${suivante}"] .partie-lien__titre`).textContent;
    bouton.textContent = `Partie suivante : ${titre}`;
    bouton.dataset.suivante = suivante;
  }
  if (focus) document.getElementById(`partie-${cle}`)?.focus();
}

async function afficherCompletude() {
  let c;
  try { c = await api.completudeProfil(); } catch (_) { return; }
  for (const p of c.parties) {
    const etat = document.querySelector(`[data-partie-etat="${p.id}"]`);
    if (etat) {
      etat.textContent = p.complet ? "Complet" : "À compléter";
      etat.className = `partie-lien__etat partie-lien__etat--${p.complet ? "complet" : "manque"}`;
    }
    const manque = document.querySelector(`[data-partie-manque="${p.id}"]`);
    if (manque) { manque.textContent = p.manque; manque.hidden = p.complet; }
    const conseil = document.querySelector(`[data-partie-conseil="${p.id}"]`);
    if (conseil) { conseil.textContent = p.conseil; conseil.hidden = !p.conseil; }
  }
}

// « Modifier ma lettre type » depuis la page de la lettre : partie Tes documents
document.addEventListener("profil:partie", e => montrerPartie(e.detail));

function brancherParties() {
  document.querySelectorAll("[data-partie-lien]").forEach(b =>
    b.addEventListener("click", () => montrerPartie(b.dataset.partieLien, { focus: true })));
  document.querySelector("[data-partie-suivante]")?.addEventListener("click", e => {
    montrerPartie(e.currentTarget.dataset.suivante, { focus: true });
  });
}

/* ── Module ────────────────────────────────────────────────────────────── */
/* ── Validation de la lettre type ──────────────────────────────────────── */
function validerLettre(txt) {
  // Balises autorisées (D106) ; {paragraphe_entreprise} : ancien nom de {paragraphe}
  const autorises = ["entreprise", "poste", "date", "contact_entreprise", "paragraphe", "portfolio", "paragraphe_entreprise"];
  // Trouve tous les {...}
  const trouves = [...txt.matchAll(/\{([^}]*)\}/g)].map(m => m[1].trim());
  // Accolades non fermées / vides
  const ouvrantes = (txt.match(/\{/g) || []).length;
  const fermantes = (txt.match(/\}/g) || []).length;
  if (ouvrantes !== fermantes) return "accolade non fermée détectée. Vérifie les { et }.";
  for (const t of trouves) {
    if (!autorises.includes(t)) {
      return `accolade non autorisée : {${t}}. Seuls {paragraphe}, {entreprise}, {poste}, {date}, {contact_entreprise} et {portfolio} sont permis.`;
    }
  }
  if (!trouves.includes("paragraphe") && !trouves.includes("paragraphe_entreprise")) {
    return "il manque {paragraphe} : c'est là que va le paragraphe personnalisé. Ajoute-le.";
  }
  return null;
}

/* ── Pièces jointes ────────────────────────────────────────────────────── */
function rendrePiecesJointes(pieces) {
  const c = document.querySelector("[data-pj-list]");
  if (!c) return;
  c.innerHTML = "";
  (pieces || []).forEach(pj => {
    const el = document.createElement("div");
    el.className = "pj-item";
    el.innerHTML = `
      <span class="pj-item__nom">${esc(pj.nom)}</span>
      <span class="pj-item__actions">
        <a class="pj-item__link" href="${avecMode(`/api/profil/piece?nom=${encodeURIComponent(pj.nom)}`)}" target="_blank">Voir</a>
        <span class="pj-item__rm" data-pj-rm="${esc(pj.nom)}">Supprimer</span>
      </span>`;
    c.appendChild(el);
  });
}

async function rafraichirPiecesJointes() {
  let p;
  try { p = await api.profil(); } catch (_) { return; }
  rendrePiecesJointes(p.pieces_jointes || []);
}

function brancherPiecesJointes() {
  const fileInput = document.querySelector("[data-pj-file]");
  const fname = document.querySelector("[data-pj-fname]");
  const btnUp = document.querySelector("[data-pj-upload]");
  const liste = document.querySelector("[data-pj-list]");

  if (fileInput) fileInput.addEventListener("change", () => {
    fname.textContent = fileInput.files[0] ? fileInput.files[0].name : "Aucun fichier";
  });

  if (btnUp) btnUp.addEventListener("click", async () => {
    const fichier = fileInput.files[0];
    if (!fichier) { alert("Choisis un fichier PDF."); return; }
    const fd = new FormData();
    fd.append("fichier", fichier);
    try {
      await api.envoyerPiece(fd);
      fileInput.value = ""; fname.textContent = "Aucun fichier";
      await rafraichirPiecesJointes();
    } catch (e) {
      alert(e.message || "Erreur lors du téléversement");
    }
  });

  if (liste) liste.addEventListener("click", async e => {
    const nom = e.target.dataset.pjRm;
    if (nom && confirm(`Supprimer la pièce « ${nom} » ?`)) {
      try { await api.supprimerPiece(nom); } catch (e) { alert(e.message); }
      await rafraichirPiecesJointes();
    }
  });
}

/* ── Domaines recherchés ───────────────────────────────────────────────
   Grands domaines (lettre) d'abord, affinables par domaine (3 caractères).
   Enregistrés en codes : ["M18"], ["C"], [] pour indifférent. Un grand
   domaine coché couvre tous ses domaines (cases grisées). */
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function rendreDomaines(selectionnes, selecteur = "[data-domaines-choix]", indifferentChoisi = false) {
  const c = document.querySelector(selecteur);
  if (!c) return;
  // « Indifférent » coché par la personne elle-même, pas par défaut (D144)
  c.dataset.indifferentChoisi = indifferentChoisi && !selectionnes.length ? "1" : "";
  let arbre = [];
  try { arbre = await api.domaines(); } catch (_) { arbre = []; }
  const choisis = new Set(selectionnes);
  c.innerHTML = `
    <label class="domaine-case domaine-case--indifferent">
      <input type="checkbox" data-domaine-indifferent ${choisis.size ? "" : "checked"}>
      <span>Indifférent (tous les domaines)</span>
    </label>
    <div class="gd-liste">${arbre.map(g => `
      <div class="gd" data-gd="${esc(g.code)}">
        <div class="gd__tete">
          <label class="domaine-case">
            <input type="checkbox" value="${esc(g.code)}" data-gd-case ${choisis.has(g.code) ? "checked" : ""}>
            <span>${esc(g.libelle)}</span>
          </label>
          <button type="button" class="gd__affiner" data-gd-affiner>Affiner</button>
        </div>
        <div class="gd__domaines" data-gd-domaines hidden>${g.domaines.map(d => `
          <label class="domaine-case domaine-case--petit">
            <input type="checkbox" value="${esc(d.code)}" data-domaine-case ${choisis.has(d.code) ? "checked" : ""}>
            <span>${esc(d.libelle)}</span>
          </label>`).join("")}
        </div>
      </div>`).join("")}
    </div>`;

  majAffichageDomaines(c);
  if (c.dataset.branche) return;            // écouteurs posés une seule fois par conteneur
  c.dataset.branche = "1";
  c.addEventListener("change", e => {
    const indifferent = c.querySelector("[data-domaine-indifferent]");
    if (e.target === indifferent) {
      if (indifferent.checked) c.querySelectorAll("[data-gd-case], [data-domaine-case]").forEach(i => { i.checked = false; });
      c.dataset.indifferentChoisi = indifferent.checked ? "1" : "";
    } else if (e.target.checked) {
      indifferent.checked = false;
      c.dataset.indifferentChoisi = "";
    }
    if (!c.querySelector("[data-gd-case]:checked, [data-domaine-case]:checked")) indifferent.checked = true;
    majAffichageDomaines(c);
  });
  c.addEventListener("click", e => {
    const bouton = e.target.closest("[data-gd-affiner]");
    if (!bouton) return;
    const liste = bouton.closest(".gd").querySelector("[data-gd-domaines]");
    liste.hidden = !liste.hidden;
  });
}

function majAffichageDomaines(c) {
  c.querySelectorAll(".gd").forEach(gd => {
    const lettre = gd.querySelector("[data-gd-case]");
    const sous = [...gd.querySelectorAll("[data-domaine-case]")];
    sous.forEach(i => {
      i.disabled = lettre.checked;
      if (lettre.checked) i.checked = false;
    });
    const n = sous.filter(i => i.checked).length;
    gd.querySelector("[data-gd-affiner]").textContent = lettre.checked ? "Tout le domaine"
      : n ? `${n} domaine${n > 1 ? "s" : ""} choisi${n > 1 ? "s" : ""}` : "Affiner";
    if (n) gd.querySelector("[data-gd-domaines]").hidden = false;
  });
  c.querySelectorAll(".domaine-case").forEach(l => {
    l.classList.toggle("is-checked", l.querySelector("input").checked);
  });
  // Bandeau d'invitation (alternance) tant qu'aucun domaine n'est choisi
  const bandeau = c.parentElement.querySelector("[data-domaines-vide]");
  if (bandeau) bandeau.hidden = !c.querySelector("[data-domaine-indifferent]")?.checked;
}

// Conteneur des domaines de chaque mode
const DOMAINES_DU_MODE = {
  alternance: "[data-domaines-choix]", job: "[data-domaines-choix-job]", stage: "[data-domaines-choix-stage]",
};

function lireDomainesCoches(selecteur = "[data-domaines-choix]") {
  const c = document.querySelector(selecteur);
  if (!c || c.querySelector("[data-domaine-indifferent]")?.checked) return [];
  const lettres = [...c.querySelectorAll("[data-gd-case]:checked")].map(i => i.value);
  const domaines = [...c.querySelectorAll("[data-domaine-case]:checked")].map(i => i.value)
    .filter(code => !lettres.includes(code[0]));
  return [...lettres, ...domaines];
}

/* ── Options de recherche : taille des offres (alternance, job), taille des
   candidatures spontanées (tous les modes, réglage distinct, D63), thèmes
   (job), départements des spontanées (tous les modes), secteurs employeur.
   Rien de coché : aucun filtre (spontanées : tout sauf « sans salarié »).
   Taille des offres filtrée après récupération. Mode stage : intitulés
   filtrés, pas de taille des offres (peu d'offres, D74). */
/* Permis (D169) : cases du référentiel France Travail, « Aucun permis » exclusif */
async function rendrePermis(coches) {
  const c = document.querySelector("[data-permis]");
  if (!c) return;
  let o;
  try { o = await api.criteresOptions(); } catch (_) { c.innerHTML = ""; return; }
  const choisis = new Set(coches);
  const sugg = document.querySelector("[data-certifications-suggerees]");
  if (sugg) sugg.innerHTML = (o.certifications || []).map(x => `<option value="${esc(x)}"></option>`).join("");
  c.innerHTML = [{ code: "aucun", libelle: "Aucun permis" }, ...(o.permis || [])].map(p =>
    `<label class="domaine-case"><input type="checkbox" value="${esc(p.code)}" ${choisis.has(p.code) ? "checked" : ""}>
       <span>${p.code === "aucun" ? "Aucun permis" : `${esc(p.code)} <small>${esc(p.libelle)}</small>`}</span></label>`).join("");
  majPermis(c);
  if (!c.dataset.branche) {
    c.dataset.branche = "1";
    c.addEventListener("change", e => {
      const box = e.target.closest("input[type=checkbox]");
      if (box?.checked && box.value !== "aucun") caseAucunPermis(c).checked = false;
      majPermis(c);
    });
  }
}

/* « Aucun permis » coché : les autres cases sont décochées et grisées
   (comme les domaines avec « Indifférent ») ; cases cochées surlignées */
function caseAucunPermis(c) {
  return [...c.querySelectorAll("input")].find(x => x.value === "aucun") || {};
}
function majPermis(c) {
  const aucun = caseAucunPermis(c).checked;
  c.querySelectorAll("input").forEach(x => {
    if (x.value !== "aucun") {
      if (aucun) x.checked = false;
      x.disabled = !!aucun;
    }
    x.closest(".domaine-case")?.classList.toggle("is-checked", x.checked);
  });
}

async function rendreOptions(rech, mode) {
  const c = document.querySelector(`[data-options-recherche="${mode}"]`);
  if (!c) return;
  let o;
  try { o = await api.criteresOptions(); } catch (_) { c.innerHTML = ""; return; }
  const avecOffres = mode !== "stage";
  const sources = mode === "alternance" ? "de Sirene et de La Bonne Alternance" : "de Sirene";
  // Avertissements des petites tailles écrits pour l'alternance (D55)
  const recrue = { stage: "stagiaire", job: "salarié en contrat court" }[mode];
  const avert = t => recrue ? t.replace(/d'alternant/g, `de ${recrue}`).replace(/un alternant/g, `un ${recrue}`) : t;
  const tailles = new Set(rech.tailles || []), secteurs = new Set(rech.secteurs || []);
  const themes = new Set(rech.themes || []), departements = new Set(rech.departements || []);
  const taillesSp = new Set(rech.tailles_spontanees || []);
  const caseOption = (attribut, valeur, libelle, coche, extra = "") => `
    <label class="domaine-case domaine-case--petit">
      <input type="checkbox" value="${esc(valeur)}" ${attribut} ${coche ? "checked" : ""}>
      <span>${esc(libelle)}${extra}</span>
    </label>`;
  c.innerHTML = `
    ${avecOffres ? `
    <div class="options-bloc">
      <span class="field__label">Taille de l'entreprise (offres)</span>
      <p class="profil-card__sub" style="margin:4px 0 10px;">Rien de coché : toutes les tailles. France Travail indique en général l'effectif de l'établissement qui recrute.${mode === "alternance" ? " Une petite entreprise qui publie une offre veut recruter : mieux vaut ne rien cocher ici." : ""}</p>
      <div class="domaines-choix">${o.tailles.filter(t => t.cle !== "sans_salarie").map(t => caseOption("data-taille-case", t.cle, t.libelle, tailles.has(t.cle))).join("")}
      </div>
      <div class="domaines-choix" style="margin-top:8px;">
        <label class="domaine-case domaine-case--petit">
          <input type="checkbox" data-taille-inconnue ${rech.taille_inconnue !== false ? "checked" : ""}>
          <span>Garder les offres dont l'effectif est inconnu</span>
        </label>
      </div>
    </div>` : ""}
    <div class="options-bloc">
      <span class="field__label">Taille de l'entreprise (candidatures spontanées)</span>
      <p class="profil-card__sub" style="margin:4px 0 10px;">Entreprises ${sources}, effectif de l'entreprise entière. Rien de coché : toutes les tailles sauf « sans salarié ».</p>
      <div class="domaines-choix">${o.tailles.map(t => caseOption("data-taille-sp-case", t.cle, t.libelle, taillesSp.has(t.cle),
        t.avertissement ? ` <small class="options-avert">(${esc(avert(t.avertissement))})</small>` : "")).join("")}
      </div>
      <div class="domaines-choix" style="margin-top:8px;">
        <label class="domaine-case domaine-case--petit">
          <input type="checkbox" data-taille-inconnue-sp ${rech.taille_inconnue_spontanees !== false ? "checked" : ""}>
          <span>Garder les entreprises dont l'effectif est inconnu</span>
        </label>
      </div>
    </div>
    ${mode === "job" ? `
    <div class="options-bloc">
      <span class="field__label">Thèmes <span style="opacity:.6;font-weight:400;">(optionnel)</span></span>
      <p class="profil-card__sub" style="margin:4px 0 10px;">Renseignés volontairement par l'employeur : cocher un thème écarte les offres qui ne l'ont pas.</p>
      <div class="domaines-choix">${o.themes.map(t => caseOption("data-theme-case", t.code, t.libelle, themes.has(t.code))).join("")}</div>
    </div>` : ""}
    <div class="options-bloc">
      <span class="field__label">Départements des candidatures spontanées</span>
      <p class="profil-card__sub" style="margin:4px 0 10px;">Entreprises cherchées sur Sirene. Rien de coché : toute l'Île-de-France.</p>
      <div class="domaines-choix">${o.departements.map(d => caseOption("data-departement-case", d.code, `${d.code} · ${d.libelle}`, departements.has(d.code))).join("")}</div>
    </div>
    <div class="options-bloc">
      <span class="field__label">Candidatures spontanées : grandes entreprises hors de ton secteur</span>
      <div class="domaines-choix" style="margin-top:8px;">
        <label class="domaine-case domaine-case--petit">
          <input type="checkbox" data-inclure-transverses ${rech.inclure_transverses !== false ? "checked" : ""}>
          <span>Inclure les grandes entreprises qui ont un service interne de ton domaine (banque, assurance, sièges sociaux…)</span>
        </label>
      </div>
      <p class="profil-card__sub" style="margin:8px 0 10px;">250 salariés et plus, cherchées sur Sirene après celles de ton secteur. Décoché : seulement les entreprises de ton secteur.</p>
    </div>
    <div class="options-bloc" data-bloc-tous-secteurs>
      <span class="field__label">Candidatures spontanées : tous les secteurs</span>
      <div class="domaines-choix" style="margin-top:8px;">
        <label class="domaine-case domaine-case--petit">
          <input type="checkbox" data-tous-secteurs ${rech.tous_secteurs === true ? "checked" : ""}>
          <span>Chercher dans tous les secteurs <small class="options-avert">(${esc(o.volume_tous_secteurs)})</small></span>
        </label>
      </div>
      <p class="profil-card__sub" style="margin:8px 0 10px;">Sans filtre d'activité : Sirene renvoie les entreprises des départements et tailles choisis, sans lien avec tes domaines, après celles de tes domaines et secteurs. La limite de « Récupérer » s'applique toujours.</p>
      <p class="domaines-vide" data-sp-rien hidden></p>
    </div>
    <details class="options-bloc" ${secteurs.size ? "open" : ""}>
      <summary class="field__label options-resume">Secteur de l'employeur <span style="opacity:.6;font-weight:400;">(optionnel${secteurs.size ? `, ${secteurs.size} choisi${secteurs.size > 1 ? "s" : ""}` : ""})</span></summary>
      <p class="profil-card__sub" style="margin:4px 0 10px;">Le secteur est l'activité de l'entreprise, pas le métier.${avecOffres ? " Offres : rien de coché, tous les secteurs." : ""} Candidatures spontanées : ces secteurs servent à chercher les entreprises sur Sirene quand aucun domaine n'est choisi, ou pour un domaine sans correspondance NAF (seuls l'informatique et l'immobilier en ont une).</p>
      <div class="secteurs-liste">${o.secteurs.map(s => caseOption("data-secteur-case", s.code, `${s.code} · ${s.libelle}`, secteurs.has(s.code))).join("")}</div>
    </details>`;
  c.dataset.charge = "1";
  _options = o;
  majMessageSpontanees(mode);
  c.querySelectorAll(".domaine-case").forEach(l => l.classList.toggle("is-checked", l.querySelector("input").checked));
  if (c.dataset.branche) return;
  c.dataset.branche = "1";
  c.addEventListener("change", e => {
    const l = e.target.closest(".domaine-case");
    if (l) l.classList.toggle("is-checked", e.target.checked);
  });
}

function lireOptions(mode) {
  const c = document.querySelector(`[data-options-recherche="${mode}"]`);
  if (!c || !c.dataset.charge) return {};   // options non chargées : on n'écrase rien
  const coches = attribut => [...c.querySelectorAll(`[${attribut}]:checked`)].map(i => i.value);
  const out = { secteurs: coches("data-secteur-case"),
                tous_secteurs: !!c.querySelector("[data-tous-secteurs]")?.checked };
  const transverses = c.querySelector("[data-inclure-transverses]");
  if (transverses) out.inclure_transverses = transverses.checked;
  if (c.querySelector("[data-taille-inconnue]")) {
    out.tailles = coches("data-taille-case");
    out.taille_inconnue = c.querySelector("[data-taille-inconnue]").checked;
  }
  if (mode === "job") out.themes = coches("data-theme-case");
  if (c.querySelector("[data-taille-inconnue-sp]")) {   // toujours là depuis D75
    out.departements = coches("data-departement-case");
    out.tailles_spontanees = coches("data-taille-sp-case");
    out.taille_inconnue_spontanees = c.querySelector("[data-taille-inconnue-sp]").checked;
  }
  return out;
}

/* ── Candidatures spontanées : ce que « Récupérer » cherchera sur Sirene.
   Même règle que le serveur (shared/naf.py, avertissement_sirene) : rien
   sans domaine, secteur ni « tous les secteurs » ; un domaine sans
   correspondance NAF demande des secteurs ou « tous les secteurs ». ── */
let _options = null;

function majMessageSpontanees(mode) {
  const c = document.querySelector(`[data-options-recherche="${mode}"]`);
  const el = c?.querySelector("[data-sp-rien]");
  if (!el || !_options) return;
  const tous = !!c.querySelector("[data-tous-secteurs]")?.checked;
  const secteurs = c.querySelectorAll(".secteurs-liste input:checked").length;
  const conteneur = document.querySelector(DOMAINES_DU_MODE[mode] || DOMAINES_DU_MODE.alternance);
  const domaines = lireDomainesCoches(DOMAINES_DU_MODE[mode] || DOMAINES_DU_MODE.alternance);
  const couverts = new Set(_options.domaines_naf || []);
  const sousDomaines = lettre => [...(conteneur?.querySelectorAll(`.gd[data-gd="${lettre}"] [data-domaine-case]`) || [])]
    .map(i => i.value);
  const manquants = domaines.filter(code => code.length === 1
    ? sousDomaines(code).some(d => !couverts.has(d)) : !couverts.has(code));
  let texte = "";
  if (!tous && !domaines.length && !secteurs) texte = _options.message_rien_a_chercher;
  else if (!tous && manquants.length && !secteurs) {
    texte = `Domaines sans correspondance avec les secteurs de Sirene (${manquants.join(", ")}) : ils ne seront `
      + "pas cherchés pour les candidatures spontanées. Choisis des secteurs d'entreprise, ou coche « tous les secteurs ».";
  }
  el.textContent = texte;
  el.hidden = !texte;
}

/* ── Durée du stage : même règle que le serveur (shared/stage.py), jours
   du premier au dernier compris, divisés par 7, arrondis à la semaine la
   plus proche, au moins 1 ── */
function dureeSemaines(debut, fin) {
  if (!debut || !fin) return null;
  const jours = Math.round((Date.parse(fin) - Date.parse(debut)) / 86400000) + 1;
  if (Number.isNaN(jours) || jours < 1) return null;
  return Math.max(1, Math.floor((jours + 3) / 7));
}

function majDureeStage() {
  const el = document.querySelector("[data-duree-stage]");
  if (!el) return;
  const debut = document.querySelector('[data-profil="date_debut"]')?.value;
  const fin = document.querySelector('[data-profil="date_fin"]')?.value;
  const n = dureeSemaines(debut, fin);
  el.textContent = n ? `Durée : ${n} semaine${n > 1 ? "s" : ""} (balise {duree_semaines}).`
    : debut && fin ? "La date de fin est antérieure à la date de début."
    : "Durée : renseigne les deux dates.";
}

/* Niveau d'études retenu pour écarter les offres trop exigeantes : rien de
   lisible dans le niveau ni dans la formation, un avertissement le demande */
function afficherNiveau(niveau) {
  document.querySelectorAll("[data-niveau-avert]").forEach(el => {
    el.textContent = niveau?.avertissement || "";
    el.hidden = !niveau?.avertissement;
  });
}

/* Compétences, projets, expérience : sans eux, l'IA juge à l'aveugle */
function afficherManquesIA(manques) {
  const el = document.querySelector("[data-ia-avert]");
  if (!el) return;
  el.hidden = !(manques || []).length;
  el.textContent = el.hidden ? "" : `À remplir : ${manques.join(", ")}. Sans ces informations, l'IA juge `
    + "les offres et écrit les lettres à l'aveugle.";
}

/* ── Affichage des sections selon le mode (alternance/job/stage) ────────── */
async function appliquerModeProfil() {
  let mode = "alternance";
  try { mode = (await api.mode()).mode || "alternance"; } catch (_) {}
  _modeProfilCourant = mode;
  document.querySelectorAll("[data-mode-section]").forEach(sec => {
    // « commun », un mode, ou plusieurs modes séparés par des espaces
    const modes = sec.dataset.modeSection.split(" ");
    sec.style.display = (modes.includes("commun") || modes.includes(mode)) ? "" : "none";
  });
  return mode;
}

/* Un champ est-il dans une section visible (pas masquée par le mode) ? */
/* Adresse reconnue par le service d'adresses, sous chaque champ (D220) */
function afficherPointsDepart(points) {
  document.querySelectorAll("[data-point-depart]").forEach(el => {
    const p = points[el.dataset.pointDepart];
    el.textContent = p && p.libelle ? `Adresse reconnue : ${p.libelle}` : "";
  });
}

function _champVisible(el) {
  const section = el.closest("[data-mode-section]");
  if (!section) return true;                 // hors section mode = toujours visible
  return section.style.display !== "none";   // visible si la section n'est pas masquée
}

export const Profil = {
  _charge: false,

  async charger() {
    const mode = await appliquerModeProfil();
    let p;
    try { p = await api.profil(); } catch (_) { return; }

    document.querySelectorAll("[data-profil]").forEach(el => {
      if (!_champVisible(el)) return;        // ignore les doublons masqués
      el.value = p[el.dataset.profil] ?? "";
    });
    afficherNiveau(p.niveau_profil);
    afficherManquesIA(p.manques_ia);

    _tags["competences"] = Array.isArray(p.competences) ? [...p.competences] : [];
    rendreTags("competences");
    _tags["certifications"] = Array.isArray(p.recherche?.certifications) ? [...p.recherche.certifications] : [];
    rendreTags("certifications");
    await rendrePermis(p.recherche?.permis || []);
    await chargerExperiences(p.recherche?.experience_domaines);

    _projets = Array.isArray(p.projets) ? p.projets.map(x => ({ nom: x.nom || "", url: x.url || "", description: x.description || "" })) : [];
    rendreProjets();

    // Critères de recherche
    const rech = p.recherche || {};
    document.querySelectorAll("[data-rech]").forEach(el => {
      if (!_champVisible(el)) return;        // ignore les doublons masqués
      // Champs en lecture seule : on garde leur valeur par défaut si le profil est vide
      const val = rech[el.dataset.rech];
      if (el.hasAttribute("readonly")) {
        if (val) el.value = val;          // garde le défaut HTML si vide
      } else {
        el.value = val ?? "";
      }
    });
    afficherPointsDepart(rech.points_depart || {});
    // Sources cochées du mode (D223, D224)
    document.querySelectorAll("[data-source-opt]").forEach(c => {
      c.checked = Array.isArray(rech.sources) && rech.sources.includes(c.value);
    });
    const domainesSel = Array.isArray(rech.domaines) ? rech.domaines : [];
    await rendreDomaines(domainesSel, DOMAINES_DU_MODE[mode] || DOMAINES_DU_MODE.alternance,
                         rech.domaines_indifferent === true);
    await rendreOptions(rech, mode);
    majDureeStage();

    rendrePiecesJointes(p.pieces_jointes || []);
    // Copie depuis un autre mode : refusée tant que le formulaire a des
    // modifications non enregistrées (D121) ; après la copie, profil
    // rechargé depuis la base
    CopieProfil.brancher(mode, {
      aDesModifications: () => this.aDesModifications(),
      enregistrer: () => this.sauvegarder(),
      apresCopie: async libelles => {
        await this.charger();
        const statut = document.querySelector("[data-profil-status]");
        if (statut) statut.textContent = `✓ Copié : ${libelles.join(", ")}`;
      },
    });

    // Import d'un CV (D255) : même garde que la copie, profil rechargé après
    ImportCV.brancher({
      aDesModifications: () => this.aDesModifications(),
      enregistrer: () => this.sauvegarder(),
      apresImport: () => this.charger(),
    });

    if (!this._charge) {
      document.querySelectorAll("[data-stage-date]").forEach(el => el.addEventListener("input", majDureeStage));
      // Domaines, secteurs, « tous les secteurs » : message des spontanées à jour
      document.querySelector('[data-page-content="profil"]')?.addEventListener("change", () =>
        majMessageSpontanees(_modeProfilCourant));
      // Exemple de lettre type du mode, seulement dans un champ vide (ou après confirmation)
      document.querySelector("[data-lettre-exemple]")?.addEventListener("click", () => {
        const champ = [...document.querySelectorAll('[data-profil="lettre_type"]')].find(_champVisible);
        const exemple = document.querySelector("[data-lettre-exemple-texte]")?.innerHTML
          .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&").replace(/&#39;/g, "'").replace(/&quot;/g, '"');
        if (champ && exemple && (!champ.value.trim() || confirm("Remplacer ta lettre type par l'exemple ?"))) champ.value = exemple;
      });
            brancherTags("competences");
      brancherTags("certifications");
      brancherProjets();
      brancherExperiences();
      brancherPiecesJointes();
      brancherParties();
      montrerPartie(_partie);
      this._charge = true;
    }
    // Référence des modifications non enregistrées : le formulaire tel que chargé
    _reference = JSON.stringify(this.collecter());
    CopieProfil.masquerGarde();
    afficherCompletude();
  },

  /* Ce que « Enregistrer » envoie : tout le formulaire du mode */
  collecter() {
    const data = {};
    document.querySelectorAll("[data-profil]").forEach(el => {
      if (!_champVisible(el)) return;        // ignore les doublons masqués (évite d'écraser)
      data[el.dataset.profil] = el.value;
    });
    // Saisie d'étiquette en cours (pas encore validée par Entrée) : comptée
    // aussi, pour qu'« Enregistrer » ne la perde pas
    data.competences = avecSaisieEnCours("competences");
    lireProjetsDepuisDOM();
    data.projets = _projets.filter(p => p.nom || p.url || p.description).map(p => ({ ...p }));

    // Reconstruire l'objet recherche
    const rech = {};
    document.querySelectorAll("[data-rech]").forEach(el => {
      if (!_champVisible(el)) return;        // ignore les doublons masqués (évite d'écraser)
      rech[el.dataset.rech] = el.value;
    });
    const selecteurDomaines = DOMAINES_DU_MODE[_modeProfilCourant] || DOMAINES_DU_MODE.alternance;
    rech.domaines = lireDomainesCoches(selecteurDomaines);
    const domainesC = document.querySelector(selecteurDomaines);
    rech.domaines_indifferent = !rech.domaines.length && domainesC?.dataset.indifferentChoisi === "1";
    Object.assign(rech, lireOptions(_modeProfilCourant));
    // Permis et certifications (D169), communs aux trois modes
    rech.permis = [...document.querySelectorAll("[data-permis] input:checked")].map(c => c.value);
    rech.certifications = avecSaisieEnCours("certifications");
    if (_modeProfilCourant === "job") rech.experience_domaines = lireExperiences();
    rech.sources = [...document.querySelectorAll("[data-source-opt]:checked")].map(c => c.value);
    data.recherche = rech;
    return data;
  },

  /* Formulaire différent de ce qui a été chargé ou enregistré en dernier (D121) */
  aDesModifications() {
    return _reference !== null && JSON.stringify(this.collecter()) !== _reference;
  },

  async sauvegarder() {
    const data = this.collecter();
    // Validation de la lettre type : placeholders autorisés uniquement
    const lettre = data.lettre_type || "";
    if (lettre.trim()) {
      const erreur = validerLettre(lettre);
      if (erreur) { alert("Lettre type : " + erreur); return false; }
    }

    try {
      const ok = (await api.sauverProfil(data)).ok === true;
      if (ok) {
        _reference = JSON.stringify(data);
        CopieProfil.masquerGarde();
        api.profil().then(p => { afficherNiveau(p.niveau_profil); afficherManquesIA(p.manques_ia);
          afficherPointsDepart(p.recherche?.points_depart || {}); }, () => {});
        afficherCompletude();
      }
      return ok;
    } catch (e) {
      // Refus du serveur (date illisible, balise inconnue...) : message lisible
      if (e.message) alert(e.message);
      return false;
    }
  },
};

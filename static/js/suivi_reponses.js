/* ============================================================================
   suivi_reponses.js — réponses, relances, statistiques et boîte, dans le
   suivi des candidatures (D266, ancien onglet Réponses D229)
   Bloc « À traiter » : réponses à trier, actions à faire (D236), brouillons
   de réponse, candidatures faites ailleurs (D269), relances proposées (D238). Sur chaque carte : la réponse
   reçue. Statistiques repliées (D239). « Actualiser la boîte » : relevé en
   arrière-plan, avancement, résumé. Rien ne part sans un clic.
   ============================================================================ */
import { api, esc } from "./api.js";

const CATEGORIES = { positive: ["Positive ou entretien", "vert"], refus: ["Refus", "rouge"],
  demande_infos: ["Demande d'informations", "ambre"], redirection: ["Redirection", "ambre"], accuse: ["Accusé de réception", "gris"], autre: ["Autre", "gris"] };
const TYPES = { bounce: ["Adresse en échec", "rouge"], automatique: ["Réponse automatique", "gris"] };
const ETATS = { a_trier: ["À trier à la main", "ambre"], repondue: ["Déjà répondu", "vert"] };
const RAISONS = { inexistante: "adresse inexistante", domaine_introuvable: "domaine introuvable",
  boite_pleine: "boîte pleine", boite_desactivee: "boîte désactivée", refuse: "refusé par le serveur",
  autre: "autre raison", inconnue: "raison inconnue" };
const STATUTS = { envoye: "Envoyée", a_relancer: "À relancer", relancee: "Relancée", a_repondre: "À répondre",
  entretien: "Entretien", refus: "Refusée", bounce: "Adresse invalide", reponse: "Réponse", acceptee: "Acceptée" };
const ACTIONS = { lien: "Site carrières", site: "Site carrières cité sans lien", adresse: "Adresse de recrutement donnée" };
const STATS = [["scrapees", "Scrapées"], ["avec_email", "Avec email"], ["contactees", "Contactées"], ["bounces", "Bounces"],
  ["automatiques", "Rép. auto"], ["humaines", "Rép. humaines"], ["redirections", "Redirections"], ["refus", "Refus"],
  ["entretiens", "Entretiens"]];

let _gmail = false;
let _relances = [];
let _externes = { propositions: [], existantes: [] };
const MODES_CAND = ["alternance", "stage", "job"];
const STATUTS_PROPOSABLES = ["envoye", "entretien", "a_repondre", "reponse", "acceptee", "refus"];
const chip = ([texte, couleur]) => `<span class="chip chip--${couleur}">${esc(texte)}</span>`;

function message(texte) {
  const p = document.querySelector("[data-cand-message]");
  if (p) p.textContent = texte;
}

/* Étiquette d'une réponse : catégorie (humaine), ou type (bounce, automatique) */
export const etiquette = r => r.type === "humaine" ? (CATEGORIES[r.categorie] ? chip(CATEGORIES[r.categorie]) : "")
  : TYPES[r.type] ? chip(TYPES[r.type]) : "";

/* Une réponse correspond-elle au filtre « Réponse » du suivi ? */
export const deLaCategorie = (r, categorie) => r.type === "humaine" ? r.categorie === categorie : r.type === categorie;

/* Ce qui attend une action : à trier, action pas faite, brouillon de réponse pas encore répondu */
const aTraiter = r => r.etat === "a_trier" || (r.actions || []).some(a => !a.faite)
  || (Boolean(r.brouillon) && r.etat !== "repondue");

export function carteReponse(r, { avecQui = true } = {}) {
  const tags = [etiquette(r), ETATS[r.etat] ? chip(ETATS[r.etat]) : "", r.mode ? chip([r.mode, "gris"]) : ""].join(" ");
  const qui = avecQui ? `<p class="rep-carte__quoi">${r.entreprise ? esc(r.entreprise) : "Candidature à choisir"}</p>` : "";
  const statut = r.statut_apres
    ? `<p>Statut : ${esc(STATUTS[r.statut_avant] || r.statut_avant)} → <strong>${esc(STATUTS[r.statut_apres] || r.statut_apres)}</strong></p>` : "";
  const bounce = r.type === "bounce"
    ? `<p>${esc(r.adresse)} : ${esc(RAISONS[r.raison_bounce] || r.raison_bounce)} (${esc(r.code_bounce || "sans code")})</p>` : "";
  const actions = (r.actions || []).length ? `<ul class="rep-actions">${r.actions.map((a, i) => {
      const valeur = a.type === "adresse" ? `${esc(a.valeur)} <em>(prochaine adresse visée, rien n'est envoyé)</em>`
        : /^https?:\/\//i.test(a.valeur || "") ? `<a href="${esc(a.valeur)}" target="_blank" rel="noopener noreferrer">${esc(a.valeur)}</a>` : "";
      return `<li><label><input type="checkbox" data-action-rep="${r.id}" data-index="${i}" ${a.faite ? "checked" : ""}> fait</label>
        <span class="${a.faite ? "faite" : ""}">${esc(ACTIONS[a.type] || a.type)} ${valeur ? ": " + valeur : ""}</span></li>`;
    }).join("")}</ul>` : "";
  const phrase = r.justification ? `<p class="rep-carte__phrase">« ${esc(r.justification)} »</p>` : "";
  const aTrier = r.etat === "a_trier"
    ? `<p class="rep-carte__note">${esc(r.raison_a_trier)}</p>` + (r.candidats.length ? `<p>Candidatures possibles :
       ${r.candidats.map(c => `<button type="button" class="btn btn--sm" data-rattacher="${r.id}" data-eid="${c.entreprise_id}"
         data-cmode="${esc(c.mode)}">${esc(c.nom)} (${esc(c.mode)})</button>`).join(" ")}</p>` : "") : "";
  const brouillon = r.brouillon || r.brouillon_note
    ? `${r.brouillon_note ? `<p class="rep-carte__note">${esc(r.brouillon_note)}</p>` : ""}
       ${r.brouillon_gmail_le ? `<p class="rep-carte__note">Brouillon déposé dans Gmail le ${esc(r.brouillon_gmail_le)}, dans le fil du mail : relis-le et envoie-le depuis Gmail.</p>` : ""}
       ${r.brouillon ? `<label>Brouillon de réponse (jamais envoyé seul)
         <textarea class="rep-carte__brouillon" data-brouillon="${r.id}">${esc(r.brouillon)}</textarea></label>
       <div class="rep-carte__actions">
         <button type="button" class="btn btn--sm btn--primary" data-copier="${r.id}">Copier</button>
         <button type="button" class="btn btn--sm" data-enregistrer="${r.id}">Enregistrer</button>
         ${_gmail && !r.brouillon_gmail_le ? `<button type="button" class="btn btn--sm" data-gmail="${r.id}">Créer le brouillon dans Gmail</button>` : ""}
       </div>` : ""}` : "";
  return `<li class="rep-carte" data-id="${r.id}">
    <p class="rep-carte__tete">${tags} <span>${esc(r.recu_le)}</span></p>
    ${qui}${r.objet ? `<p>Objet : ${esc(r.objet)}</p>` : ""}
    ${phrase}${bounce}${statut}${actions}${aTrier}${brouillon}
    ${r.annulable ? `<div class="rep-carte__actions"><button type="button" class="btn btn--sm" data-annuler-rep="${r.id}">Annuler ce changement</button></div>` : ""}
  </li>`;
}

function carteRelance(r) {
  return `<li class="rep-carte" data-relance="${r.id}">
    <p class="rep-carte__tete">${chip([r.mode, "gris"])} <span>candidature du ${esc(r.envoye_le)}</span></p>
    <p class="rep-carte__quoi">${esc(r.entreprise)} → ${esc(r.destinataire)}</p>
    <p>Objet : ${esc(r.objet)}</p>
    ${r.brouillon_note ? `<p class="rep-carte__note">${esc(r.brouillon_note)}</p>` : ""}
    <label>Relance (relis-la : elle ne part que sur ton clic)
      <textarea class="rep-carte__brouillon" data-relance-texte="${r.id}">${esc(r.brouillon)}</textarea></label>
    <div class="rep-carte__actions">
      <button type="button" class="btn btn--sm btn--primary" data-relance-envoyer="${r.id}">Envoyer la relance</button>
      <button type="button" class="btn btn--sm" data-relance-enregistrer="${r.id}">Enregistrer</button>
      <button type="button" class="btn btn--sm" data-relance-copier="${r.id}">Copier</button>
      <button type="button" class="btn btn--sm" data-relance-ignorer="${r.id}">Ne pas relancer</button>
    </div>
  </li>`;
}

/* Candidature faite ailleurs (D269) : pré-remplie, modifiable ; créer ou rattacher, ou ignorer */
function carteExterne(p) {
  const options = (liste, choisi, libelle) => liste.map(v =>
    `<option value="${esc(v)}"${v === choisi ? " selected" : ""}>${esc(libelle(v))}</option>`).join("");
  const existantes = _externes.existantes.map(c =>
    `<option value="${c.entreprise_id}|${esc(c.mode)}">${esc(c.nom)}${c.poste ? ` – ${esc(c.poste)}` : ""} (${esc(c.mode)}, ${esc(c.envoye_le)})</option>`).join("");
  const tri = p.justification
    ? `<p class="rep-carte__phrase">« ${esc(p.justification)} »${CATEGORIES[p.categorie] ? " " + chip(CATEGORIES[p.categorie]) : ""}</p>`
    : p.raison_a_trier ? `<p class="rep-carte__note">Statut non déduit du mail : ${esc(p.raison_a_trier)}</p>` : "";
  const qui = p.ecrit_par_moi ? `Mail que j'ai envoyé à ${esc(p.destinataires.join(", "))}`
    : `${esc(p.nom_expediteur || "")} &lt;${esc(p.expediteur)}&gt;${p.plateforme ? ` · ${esc(p.plateforme)}` : ""}`;
  return `<li class="rep-carte" data-externe="${p.id}">
    <p class="rep-carte__tete">${chip([p.origine_texte, p.origine === "a_rattacher" ? "ambre" : "gris"])} <span>${esc(p.recu_le)}</span></p>
    <p>${qui}</p>
    <p>Objet : ${esc(p.objet)}</p>
    ${tri}
    <div class="rep-externe">
      <label>Rattacher à <select data-ext-cible>
        <option value="">Nouvelle candidature</option>${existantes}</select></label>
      <label data-ext-nouvelle>Entreprise <input type="text" data-ext-entreprise maxlength="300" value="${esc(p.entreprise)}"></label>
      <label data-ext-nouvelle>Poste <input type="text" data-ext-poste maxlength="300" value="${esc(p.poste)}" placeholder="facultatif"></label>
      <label data-ext-nouvelle>Mode <select data-ext-mode>${options(MODES_CAND, p.mode || "job", m => m)}</select></label>
      <label>Statut <select data-ext-statut>${options(STATUTS_PROPOSABLES, p.statut_propose, v => STATUTS[v] || v)}</select></label>
    </div>
    <div class="rep-carte__actions">
      <button type="button" class="btn btn--sm btn--primary" data-ext-confirmer="${p.id}">Confirmer</button>
      <button type="button" class="btn btn--sm" data-ext-ignorer="${p.id}">Ignorer</button>
    </div>
  </li>`;
}

function rendreExternes(bloc) {
  const props = _externes.propositions;
  bloc.querySelector("[data-externes-titre]").hidden = !props.length;
  bloc.querySelector("[data-externes-aide]").hidden = !props.length;
  bloc.querySelector('[data-list="externes"]').innerHTML = props.map(carteExterne).join("");
  const depuis = document.querySelector("[data-externes-depuis]");
  if (depuis && _externes.depuis) depuis.value = _externes.depuis;
}

async function confirmerExterne(b) {
  const carte = b.closest("[data-externe]");
  const cible = carte.querySelector("[data-ext-cible]").value;
  const corps = { id: Number(b.dataset.extConfirmer), statut: carte.querySelector("[data-ext-statut]").value };
  if (cible) {
    const [eid, mode] = cible.split("|");
    Object.assign(corps, { entreprise_id: Number(eid), mode_candidature: mode });
  } else {
    Object.assign(corps, { entreprise: carte.querySelector("[data-ext-entreprise]").value.trim(),
      poste: carte.querySelector("[data-ext-poste]").value.trim(), mode_candidature: carte.querySelector("[data-ext-mode]").value });
    if (!corps.entreprise) { message("Indique le nom de l'entreprise."); return false; }
  }
  const r = await api.externeConfirmer(corps);
  message(r.cree ? "Candidature créée : elle est dans le tableau." : "Mail rattaché à la candidature.");
  return true;
}

function rendreATraiter(reponses, relances, jours) {
  const bloc = document.querySelector("[data-a-traiter]");
  if (!bloc) return;
  const items = reponses.filter(aTraiter);
  _relances = relances.filter(r => r.etat === "proposee");
  const n = items.length + _relances.length + _externes.propositions.length;
  bloc.hidden = !n;
  bloc.querySelector("[data-a-traiter-nombre]").textContent = String(n);
  rendreExternes(bloc);
  bloc.querySelector('[data-list="a-traiter"]').innerHTML = items.map(r => carteReponse(r)).join("");
  bloc.querySelector("[data-relances-titre]").hidden = !_relances.length;
  const aide = bloc.querySelector("[data-rep-relances-aide]");
  aide.hidden = !_relances.length;
  aide.textContent = `Candidatures spontanées sans réponse humaine depuis ${jours} jours ouvrés. `
    + "Une seule relance par entreprise ; aucune après un refus, une redirection ou un bounce.";
  bloc.querySelector('[data-list="relances"]').innerHTML = _relances.map(carteRelance).join("");
}

function rendreStats(r) {
  const zone = document.querySelector("[data-rep-stats]");
  if (!zone) return;
  const jj = d => d ? d.split("-").reverse().join("/") : "?";
  const taux = t => t === null || t === undefined ? "—" : `${String(t).replace(".", ",")} %`;
  const ligne = (nom, s) => `<tr><td>${esc(nom)}</td>${STATS.map(([k]) => `<td>${s[k]}</td>`).join("")}<td>${taux(s.taux_reponse)}</td></tr>`;
  const modes = Object.entries(r.modes).filter(([, s]) => STATS.some(([k]) => s[k]));
  zone.innerHTML = `<p>Période : du ${jj(r.periode.debut)} au ${jj(r.periode.fin)}. Taux de réponse : réponses humaines ÷ (contactées − bounces).</p>
    <table class="rep-stats"><thead><tr><th>Mode</th>${STATS.map(([, t]) => `<th>${esc(t)}</th>`).join("")}<th>Taux de réponse</th></tr></thead>
    <tbody>${modes.map(([m, s]) => ligne(m, s)).join("")}${ligne("Total", r.total)}</tbody></table>`;
}

async function statistiques() {
  const depuis = document.querySelector("[data-stats-depuis]")?.value || "";
  const jusqua = document.querySelector("[data-stats-jusqua]")?.value || "";
  try { rendreStats(await api.statistiques(depuis, jusqua)); } catch (err) { message(err.message); }
}

/* Textarea de la carte du bouton (une réponse peut être dans « À traiter » et sur sa carte) */
const zoneDe = (b, attribut) => b.closest(".rep-carte")?.querySelector(`[${attribut}]`);

let _branche = false;
export const ReponsesSuivi = {
  /* Réponses (ce mode, ou tous) et relances ; « À traiter » rendu. Retourne les réponses. */
  async charger() {
    const tous = Boolean(document.querySelector("[data-a-traiter-tous]")?.checked);
    const [r, rel, ext] = await Promise.all([api.reponses("", tous), api.relances(tous), api.externes()]);
    _gmail = r.brouillons_gmail;
    _externes = ext;
    rendreATraiter(r.reponses, rel.relances, rel.jours);
    if (document.querySelector("[data-rep-stats-bloc]")?.open) statistiques();
    return r.reponses;
  },

  /* Clics et cases de la page (À traiter et cartes) ; recharger() après un changement */
  brancher(recharger) {
    if (_branche) return;
    const page = document.querySelector('[data-page-content="candidatures"]');
    if (!page) return;
    page.addEventListener("change", async e => {
      if (e.target.matches("[data-a-traiter-tous]")) recharger();
      if (e.target.matches("[data-ext-cible]")) {     // rattacher : entreprise, poste et mode viennent de la candidature
        e.target.closest("[data-externe]").querySelectorAll("[data-ext-nouvelle]").forEach(l => { l.hidden = Boolean(e.target.value); });
      }
      if (e.target.matches("[data-externes-depuis]") && e.target.value) {
        try { await api.externesDepuis(e.target.value); message("Date de départ enregistrée : prise en compte au prochain relevé."); }
        catch (err) { message(err.message); }
      }
      if (e.target.matches("[data-stats-depuis], [data-stats-jusqua]")) statistiques();
      if (e.target.matches("[data-action-rep]")) {
        try {
          await api.reponseAction(Number(e.target.dataset.actionRep), Number(e.target.dataset.index), e.target.checked);
          recharger();
        } catch (err) { message(err.message); e.target.checked = !e.target.checked; }
      }
    });
    page.querySelector("[data-rep-stats-bloc]")?.addEventListener("toggle", e => { if (e.target.open) statistiques(); });
    page.addEventListener("click", async e => {
      const b = e.target.closest("button");
      if (!b) return;
      try {
        if (b.dataset.copier) {
          await navigator.clipboard.writeText(zoneDe(b, "data-brouillon").value);
          message("Brouillon copié.");
        } else if (b.dataset.enregistrer) {
          await api.reponseBrouillon(Number(b.dataset.enregistrer), zoneDe(b, "data-brouillon").value);
          message("Brouillon enregistré.");
        } else if (b.dataset.gmail) {
          const r = await api.reponseGmail(Number(b.dataset.gmail));
          message(`Brouillon déposé dans ${r.dossier}. Il n'est pas envoyé.`);
        } else if (b.dataset.annulerRep) {
          message((await api.reponseAnnuler(Number(b.dataset.annulerRep))).message);
          recharger();
        } else if (b.dataset.relanceEnvoyer) {
          const id = b.dataset.relanceEnvoyer;
          const r = _relances.find(x => String(x.id) === id);
          if (!confirm(`Envoyer maintenant cette relance à ${r?.destinataire || "l'entreprise"} ?`)) return;
          b.disabled = true;
          try { message((await api.relanceEnvoyer(Number(id), zoneDe(b, "data-relance-texte").value)).message); }
          finally { b.disabled = false; }
          recharger();
        } else if (b.dataset.relanceEnregistrer) {
          await api.relanceBrouillon(Number(b.dataset.relanceEnregistrer), zoneDe(b, "data-relance-texte").value);
          message("Relance enregistrée (pas envoyée).");
        } else if (b.dataset.relanceCopier) {
          await navigator.clipboard.writeText(zoneDe(b, "data-relance-texte").value);
          message("Relance copiée.");
        } else if (b.dataset.relanceIgnorer) {
          await api.relanceIgnorer(Number(b.dataset.relanceIgnorer));
          message("Pas de relance pour cette entreprise.");
          recharger();
        } else if (b.dataset.extConfirmer) {
          b.disabled = true;
          try { if (await confirmerExterne(b)) recharger(); } finally { b.disabled = false; }
        } else if (b.dataset.extIgnorer) {
          await api.externeIgnorer(Number(b.dataset.extIgnorer));
          message("Ignoré : il ne sera plus proposé.");
          recharger();
        } else if (b.dataset.rattacher) {
          await api.reponseRattacher(Number(b.dataset.rattacher), Number(b.dataset.eid), b.dataset.cmode);
          message("Réponse rattachée. Change son statut dans le tableau si besoin.");
          recharger();
        }
      } catch (err) { message(err.message); }
    });
    Boite.brancher(recharger);
    _branche = true;
  },
};

/* « Actualiser la boîte » (D266) : relevé en arrière-plan, avancement, résumé */
const Boite = {
  _minuteur: null,

  rendre(etat) {
    const zone = document.querySelector("[data-boite-etat]");
    const bouton = document.querySelector("[data-boite-actualiser]");
    if (!zone || !bouton) return;
    bouton.disabled = etat.en_cours;
    bouton.textContent = etat.en_cours ? "Relevé en cours…" : "Actualiser la boîte";
    if (etat.en_cours) {
      zone.innerHTML = `<p class="boite__etape"><span class="boite__roue" aria-hidden="true"></span>${esc(etat.etape || "Relevé en cours")}</p>`
        + (etat.message ? `<p class="cand-barre__aide">${esc(etat.message)}</p>` : "");
    } else if (etat.erreur) {
      zone.innerHTML = `<p class="bandeau-attention">Relevé du ${esc(etat.fini_le || "")} : ${esc(etat.erreur)}</p>`;
    } else if (etat.resume) {
      zone.innerHTML = `<p><strong>Dernier relevé, le ${esc(etat.fini_le || "")}</strong></p>
        <ul class="boite__resume">${etat.resume.map(l => `<li>${esc(l)}</li>`).join("")}</ul>`;
    } else {
      zone.innerHTML = "";
    }
  },

  async suivre(recharger) {
    clearTimeout(this._minuteur);
    let etat;
    try { etat = await api.boiteEtat(); } catch (_) { return; }
    this.rendre(etat);
    if (etat.en_cours) {
      this._vuEnCours = true;
      this._minuteur = setTimeout(() => this.suivre(recharger), 1500);
    } else if (this._vuEnCours) {      // relevé fini : le tableau et « À traiter » sont à jour
      this._vuEnCours = false;
      recharger();
    }
  },

  brancher(recharger) {
    document.querySelector("[data-boite-actualiser]")?.addEventListener("click", async () => {
      try { await api.boiteActualiser(); } catch (err) { message(err.message); return; }
      this._vuEnCours = true;
      this.suivre(recharger);
    });
    this.suivre(recharger);    // un relevé lancé avant (autre onglet) : son avancement, ou le dernier résumé
  },
};

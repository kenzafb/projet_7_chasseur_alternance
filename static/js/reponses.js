/* ============================================================================
   reponses.js — page Réponses (D229)
   Réponses reçues aux candidatures spontanées, rattachées par le relevé de la
   boîte : catégorie et phrase qui la justifie, brouillon modifiable et
   copiable, annulation d'un changement, choix de la candidature d'une
   réponse à trier. Actions à faire tirées des réponses (D236), relances
   proposées (D238), statistiques (D239). Rien ne part sans un clic.
   ============================================================================ */
import { api, esc } from "./api.js";

const CATEGORIES = { positive: ["Positive ou entretien", "vert"], refus: ["Refus", "rouge"],
  demande_infos: ["Demande d'informations", "ambre"], redirection: ["Redirection", "ambre"], autre: ["Autre", "gris"] };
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

let _data = [];
let _relances = [];
let _gmail = false;
let _branche = false;
const chip = ([texte, couleur]) => `<span class="chip chip--${couleur}">${esc(texte)}</span>`;

function message(texte) {
  const p = document.querySelector("[data-rep-message]");
  if (p) p.textContent = texte;
}

function carte(r) {
  const tags = [r.type === "humaine" ? (CATEGORIES[r.categorie] ? chip(CATEGORIES[r.categorie]) : "") : chip(TYPES[r.type]),
    ETATS[r.etat] ? chip(ETATS[r.etat]) : "", r.mode ? chip([r.mode, "gris"]) : ""].join(" ");
  const qui = r.entreprise ? `${esc(r.entreprise)}` : "Candidature à choisir";
  const lien = r.mode ? `<a href="/${encodeURIComponent(r.mode)}#candidatures">voir la candidature</a>` : "";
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
       ${r.brouillon ? `<label>Brouillon de réponse (jamais envoyé seul)
         <textarea class="rep-carte__brouillon" data-brouillon="${r.id}">${esc(r.brouillon)}</textarea></label>
       <div class="rep-carte__actions">
         <button type="button" class="btn btn--sm btn--primary" data-copier="${r.id}">Copier</button>
         <button type="button" class="btn btn--sm" data-enregistrer="${r.id}">Enregistrer</button>
         ${_gmail ? `<button type="button" class="btn btn--sm" data-gmail="${r.id}">Créer le brouillon dans Gmail</button>` : ""}
       </div>` : ""}` : "";
  return `<li class="rep-carte" data-id="${r.id}">
    <p class="rep-carte__tete">${tags} <span>${esc(r.recu_le)}</span></p>
    <p class="rep-carte__quoi">${qui} ${lien}</p>
    ${r.objet ? `<p>Objet : ${esc(r.objet)}</p>` : ""}
    ${phrase}${bounce}${statut}${actions}${aTrier}${brouillon}
    ${r.annulable ? `<div class="rep-carte__actions"><button type="button" class="btn btn--sm" data-annuler-rep="${r.id}">Annuler ce changement</button></div>` : ""}
  </li>`;
}

function carteRelance(r) {
  const proposee = r.etat === "proposee";
  const etat = proposee ? "" : chip([r.etat === "envoyee" ? `Envoyée le ${r.envoyee_le}` : "Écartée", r.etat === "envoyee" ? "vert" : "gris"]);
  return `<li class="rep-carte" data-relance="${r.id}">
    <p class="rep-carte__tete">${chip([r.mode, "gris"])} ${etat} <span>candidature du ${esc(r.envoye_le)}</span></p>
    <p class="rep-carte__quoi">${esc(r.entreprise)} → ${esc(r.destinataire)}</p>
    <p>Objet : ${esc(r.objet)}</p>
    ${r.brouillon_note ? `<p class="rep-carte__note">${esc(r.brouillon_note)}</p>` : ""}
    ${proposee ? `<label>Relance (relis-la : elle ne part que sur ton clic)
      <textarea class="rep-carte__brouillon" data-relance-texte="${r.id}">${esc(r.brouillon)}</textarea></label>
      <div class="rep-carte__actions">
        <button type="button" class="btn btn--sm btn--primary" data-relance-envoyer="${r.id}">Envoyer la relance</button>
        <button type="button" class="btn btn--sm" data-relance-enregistrer="${r.id}">Enregistrer</button>
        <button type="button" class="btn btn--sm" data-relance-copier="${r.id}">Copier</button>
        <button type="button" class="btn btn--sm" data-relance-ignorer="${r.id}">Ne pas relancer</button>
      </div>` : ""}
  </li>`;
}

function rendreRelances(jours) {
  const bloc = document.querySelector("[data-rep-relances-bloc]");
  const liste = document.querySelector('[data-list="relances"]');
  if (!bloc || !liste) return;
  bloc.hidden = !_relances.length;
  const aide = document.querySelector("[data-rep-relances-aide]");
  if (aide) aide.textContent = `Candidatures spontanées sans réponse humaine depuis ${jours} jours ouvrés. `
    + "Une seule relance par entreprise ; aucune après un refus, une redirection ou un bounce.";
  liste.innerHTML = _relances.map(carteRelance).join("");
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

function rendre() {
  const liste = document.querySelector('[data-list="reponses"]');
  if (!liste) return;
  liste.innerHTML = _data.length ? _data.map(carte).join("")
    : '<li class="vide">Aucune réponse rattachée pour l\'instant.</li>';
}

export const Reponses = {
  async charger() {
    this.brancher();
    const categorie = document.querySelector("[data-rep-categorie]")?.value || "";
    const tous = document.querySelector("[data-rep-modes]")?.value === "tous";
    try {
      const [r, rel] = await Promise.all([api.reponses(categorie, tous), api.relances(tous)]);
      _data = r.reponses;
      _gmail = r.brouillons_gmail;
      _relances = rel.relances;
      rendreRelances(rel.jours);
    } catch (err) { message(err.message); return; }
    rendre();
    if (document.querySelector("[data-rep-stats-bloc]")?.open) this.statistiques();
  },

  async statistiques() {
    const depuis = document.querySelector("[data-stats-depuis]")?.value || "";
    const jusqua = document.querySelector("[data-stats-jusqua]")?.value || "";
    try { rendreStats(await api.statistiques(depuis, jusqua)); } catch (err) { message(err.message); }
  },

  brancher() {
    if (_branche) return;
    const page = document.querySelector('[data-page-content="reponses"]');
    if (!page) return;
    page.addEventListener("change", async e => {
      if (e.target.matches("[data-rep-categorie], [data-rep-modes]")) this.charger();
      if (e.target.matches("[data-stats-depuis], [data-stats-jusqua]")) this.statistiques();
      if (e.target.matches("[data-action-rep]")) {
        try {
          await api.reponseAction(Number(e.target.dataset.actionRep), Number(e.target.dataset.index), e.target.checked);
          e.target.closest("li")?.querySelector("span")?.classList.toggle("faite", e.target.checked);
        } catch (err) { message(err.message); e.target.checked = !e.target.checked; }
      }
    });
    page.querySelector("[data-rep-stats-bloc]")?.addEventListener("toggle", e => { if (e.target.open) this.statistiques(); });
    page.addEventListener("click", async e => {
      const b = e.target.closest("button");
      if (!b) return;
      try {
        if (b.dataset.copier) {
          const zone = page.querySelector(`[data-brouillon="${b.dataset.copier}"]`);
          await navigator.clipboard.writeText(zone.value);
          message("Brouillon copié.");
        } else if (b.dataset.enregistrer) {
          const zone = page.querySelector(`[data-brouillon="${b.dataset.enregistrer}"]`);
          await api.reponseBrouillon(Number(b.dataset.enregistrer), zone.value);
          message("Brouillon enregistré.");
        } else if (b.dataset.gmail) {
          const r = await api.reponseGmail(Number(b.dataset.gmail));
          message(`Brouillon déposé dans ${r.dossier}. Il n'est pas envoyé.`);
        } else if (b.dataset.annulerRep) {
          const r = await api.reponseAnnuler(Number(b.dataset.annulerRep));
          message(r.message);
          await this.charger();
        } else if (b.dataset.relanceEnvoyer) {
          const id = b.dataset.relanceEnvoyer;
          const r = _relances.find(x => String(x.id) === id);
          const zone = page.querySelector(`[data-relance-texte="${id}"]`);
          if (!confirm(`Envoyer maintenant cette relance à ${r?.destinataire || "l'entreprise"} ?`)) return;
          b.disabled = true;
          try { message((await api.relanceEnvoyer(Number(id), zone.value)).message); } finally { b.disabled = false; }
          await this.charger();
        } else if (b.dataset.relanceEnregistrer) {
          const zone = page.querySelector(`[data-relance-texte="${b.dataset.relanceEnregistrer}"]`);
          await api.relanceBrouillon(Number(b.dataset.relanceEnregistrer), zone.value);
          message("Relance enregistrée (pas envoyée).");
        } else if (b.dataset.relanceCopier) {
          const zone = page.querySelector(`[data-relance-texte="${b.dataset.relanceCopier}"]`);
          await navigator.clipboard.writeText(zone.value);
          message("Relance copiée.");
        } else if (b.dataset.relanceIgnorer) {
          await api.relanceIgnorer(Number(b.dataset.relanceIgnorer));
          message("Pas de relance pour cette entreprise.");
          await this.charger();
        } else if (b.dataset.rattacher) {
          await api.reponseRattacher(Number(b.dataset.rattacher), Number(b.dataset.eid), b.dataset.cmode);
          message("Réponse rattachée. Change son statut dans Candidatures si besoin.");
          await this.charger();
        }
      } catch (err) { message(err.message); }
    });
    _branche = true;
  },
};

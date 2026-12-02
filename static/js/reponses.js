/* ============================================================================
   reponses.js — page Réponses (D227)
   Réponses reçues aux candidatures spontanées, rattachées par le relevé de la
   boîte : catégorie et phrase qui la justifie, brouillon modifiable et
   copiable, annulation d'un changement, choix de la candidature d'une
   réponse à trier. Rien ne part sans un clic.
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

let _data = [];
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
    ${phrase}${bounce}${statut}${aTrier}${brouillon}
    ${r.annulable ? `<div class="rep-carte__actions"><button type="button" class="btn btn--sm" data-annuler-rep="${r.id}">Annuler ce changement</button></div>` : ""}
  </li>`;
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
      const r = await api.reponses(categorie, tous);
      _data = r.reponses;
      _gmail = r.brouillons_gmail;
    } catch (err) { message(err.message); return; }
    rendre();
  },

  brancher() {
    if (_branche) return;
    const page = document.querySelector('[data-page-content="reponses"]');
    if (!page) return;
    page.addEventListener("change", e => {
      if (e.target.matches("[data-rep-categorie], [data-rep-modes]")) this.charger();
    });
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

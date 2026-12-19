/* ============================================================================
   suivi_reponses.js — réponses, candidatures faites ailleurs, statistiques
   et ligne de la boîte, dans le suivi des candidatures (D266, D282)
   Réponses : dans le détail d'une candidature (« Plus de détails »), avec
   « Annuler ce changement ». Mail à trier : candidatures possibles, à
   rattacher. Candidature faite ailleurs (D269) : formulaire pré-rempli,
   confirmer ou ignorer. Ligne « Boîte lue à 14 h 15 » et « Actualiser ».
   Rien ne part d'ici.
   ============================================================================ */
import { api, dateLisible, esc } from "./api.js";

const CATEGORIES = { positive: "Réponse positive", refus: "Refus", demande_infos: "Demande d'informations",
  redirection: "Redirection", accuse: "Accusé de réception", autre: "Réponse" };
const TYPES = { bounce: "Adresse en échec", automatique: "Réponse automatique" };
const RAISONS = { inexistante: "adresse inexistante", domaine_introuvable: "domaine introuvable",
  boite_pleine: "boîte pleine", boite_desactivee: "boîte désactivée", refuse: "refusé par le serveur",
  autre: "autre raison", inconnue: "raison inconnue" };
export const STATUTS = { envoye: "Envoyée", a_relancer: "À relancer", relancee: "Relancée", a_repondre: "À répondre",
  entretien: "Entretien", refus: "Refus", bounce: "Adresse invalide", reponse: "Réponse reçue", acceptee: "Acceptée" };
const STATS = [["scrapees", "Scrapées"], ["avec_email", "Avec email"], ["contactees", "Contactées"], ["bounces", "Bounces"],
  ["automatiques", "Rép. auto"], ["humaines", "Rép. humaines"], ["redirections", "Redirections"], ["refus", "Refus"],
  ["entretiens", "Entretiens"]];
const MODES_CAND = ["alternance", "stage", "job"];
const STATUTS_PROPOSABLES = ["envoye", "entretien", "a_repondre", "reponse", "acceptee", "refus"];

export function message(texte) {
  const p = document.querySelector("[data-cand-message]");
  if (p) p.textContent = texte;
}

/* Mot d'une réponse : catégorie (humaine) ou type (bounce, automatique) */
export const motReponse = r => r.type === "humaine" ? CATEGORIES[r.categorie] || "Réponse" : TYPES[r.type] || "Réponse";

/* Une réponse correspond-elle au filtre « Réponse reçue » ? */
export const deLaCategorie = (r, categorie) => r.type === "humaine" ? r.categorie === categorie : r.type === categorie;

/* Réponses d'une candidature, dans « Plus de détails » : date, mot, objet, annulation */
export function listeReponses(reps) {
  return `<ul class="suivi-reponses">${reps.map(r => `<li class="suivi-reponse">
    <p class="suivi-reponse__tete"><strong>${esc(motReponse(r))}</strong>, ${esc(dateLisible(r.recu_le, { heure: true }))}</p>
    ${r.objet ? `<p class="suivi-reponse__objet">${esc(r.objet)}</p>` : ""}
    ${r.type === "bounce" ? `<p class="suivi-reponse__objet">${esc(r.adresse)} : ${esc(RAISONS[r.raison_bounce] || r.raison_bounce)}</p>` : ""}
    ${r.annulable ? `<button type="button" class="lien-bouton" data-annuler-rep="${esc(r.id)}">Annuler ce que ce mail a changé</button>` : ""}
  </li>`).join("")}</ul>`;
}

/* Mail à trier : candidatures possibles, un bouton chacune */
export function candidatsARattacher(reponseId, candidats) {
  if (!candidats?.length) return "";
  return `<div class="suivi-detail__bloc"><h3 class="suivi-detail__h">À quelle candidature est ce mail ?</h3>
    <p class="suivi-detail__boutons">${candidats.map(c => `<button type="button" class="btn btn--sm" data-rattacher="${esc(reponseId)}"
      data-eid="${esc(c.entreprise_id)}" data-cmode="${esc(c.mode)}">${esc(c.nom)} (${esc(c.mode)})</button>`).join(" ")}</p></div>`;
}

/* Candidature faite ailleurs (D269) : pré-remplie, modifiable ; créer ou rattacher, ou ignorer */
export function formulaireExterne(p, existantes) {
  const options = (liste, choisi, libelle) => liste.map(v =>
    `<option value="${esc(v)}"${v === choisi ? " selected" : ""}>${esc(libelle(v))}</option>`).join("");
  const autres = existantes.map(c =>
    `<option value="${esc(c.entreprise_id)}|${esc(c.mode)}">${esc(c.nom)}${c.poste ? ` – ${esc(c.poste)}` : ""} (${esc(c.mode)})</option>`).join("");
  const qui = p.ecrit_par_moi ? `Mail que tu as envoyé à ${esc(p.destinataires.join(", "))}`
    : `${esc(p.nom_expediteur || p.expediteur)}${p.plateforme ? `, via ${esc(p.plateforme)}` : ""}`;
  return `<div class="suivi-detail__bloc" data-externe="${esc(p.id)}">
    <p class="suivi-detail__qui">${qui}, ${esc(dateLisible(p.recu_le))}</p>
    <p class="suivi-detail__objet">${esc(p.objet)}</p>
    ${p.justification ? `<blockquote class="suivi-citation">${esc(p.justification)}</blockquote>` : ""}
    <div class="rep-externe">
      <label>Rattacher à <select class="filtre-menu" data-ext-cible>
        <option value="">Nouvelle candidature</option>${autres}</select></label>
      <label data-ext-nouvelle>Entreprise <input type="text" class="filtre-menu" data-ext-entreprise maxlength="300" value="${esc(p.entreprise)}"></label>
      <label data-ext-nouvelle>Poste <input type="text" class="filtre-menu" data-ext-poste maxlength="300" value="${esc(p.poste)}" placeholder="facultatif"></label>
      <label data-ext-nouvelle>Mode <select class="filtre-menu" data-ext-mode>${options(MODES_CAND, p.mode || "job", m => m)}</select></label>
      <label>Étape <select class="filtre-menu" data-ext-statut>${options(STATUTS_PROPOSABLES, p.statut_propose, v => STATUTS[v] || v)}</select></label>
    </div>
    <p class="suivi-detail__boutons">
      <button type="button" class="btn btn--primary" data-ext-confirmer="${esc(p.id)}">Ajouter au suivi</button>
      <button type="button" class="btn" data-ext-ignorer="${esc(p.id)}">Ignorer</button></p>
  </div>`;
}

async function confirmerExterne(b) {
  const bloc = b.closest("[data-externe]");
  const cible = bloc.querySelector("[data-ext-cible]").value;
  const corps = { id: Number(b.dataset.extConfirmer), statut: bloc.querySelector("[data-ext-statut]").value };
  if (cible) {
    const [eid, mode] = cible.split("|");
    Object.assign(corps, { entreprise_id: Number(eid), mode_candidature: mode });
  } else {
    Object.assign(corps, { entreprise: bloc.querySelector("[data-ext-entreprise]").value.trim(),
      poste: bloc.querySelector("[data-ext-poste]").value.trim(), mode_candidature: bloc.querySelector("[data-ext-mode]").value });
    if (!corps.entreprise) { message("Indique le nom de l'entreprise."); return false; }
  }
  const r = await api.externeConfirmer(corps);
  message(r.cree ? "Candidature ajoutée au suivi." : "Mail rattaché à la candidature.");
  return true;
}

/* ─── Statistiques (D239), repliées dans le menu discret ───────────────── */
function rendreStats(r) {
  const zone = document.querySelector("[data-rep-stats]");
  if (!zone) return;
  const taux = t => t === null || t === undefined ? "—" : `${String(t).replace(".", ",")} %`;
  const ligne = (nom, s) => `<tr><td>${esc(nom)}</td>${STATS.map(([k]) => `<td>${esc(s[k])}</td>`).join("")}<td>${taux(s.taux_reponse)}</td></tr>`;
  const modes = Object.entries(r.modes).filter(([, s]) => STATS.some(([k]) => s[k]));
  zone.innerHTML = `<p>Du ${esc(dateLisible(r.periode.debut) || "début")} au ${esc(dateLisible(r.periode.fin) || "?")}.
    Taux de réponse : réponses humaines ÷ (contactées − bounces).</p>
    <table class="rep-stats"><thead><tr><th>Mode</th>${STATS.map(([, t]) => `<th>${esc(t)}</th>`).join("")}<th>Taux de réponse</th></tr></thead>
    <tbody>${modes.map(([m, s]) => ligne(m, s)).join("")}${ligne("Total", r.total)}</tbody></table>`;
}

async function statistiques() {
  const depuis = document.querySelector("[data-stats-depuis]")?.value || "";
  const jusqua = document.querySelector("[data-stats-jusqua]")?.value || "";
  try { rendreStats(await api.statistiques(depuis, jusqua)); } catch (err) { message(err.message); }
}

let _branche = false;
export const ReponsesSuivi = {
  /* Clics du suivi (détail, externes, statistiques) ; recharger() après un changement */
  brancher(recharger) {
    if (_branche) return;
    const page = document.querySelector('[data-page-content="candidatures"]');
    if (!page) return;
    _branche = true;
    page.addEventListener("change", e => {
      if (e.target.matches("[data-ext-cible]")) {     // rattacher : entreprise, poste et mode viennent de la candidature
        e.target.closest("[data-externe]").querySelectorAll("[data-ext-nouvelle]").forEach(l => { l.hidden = Boolean(e.target.value); });
      }
      if (e.target.matches("[data-stats-depuis], [data-stats-jusqua]")) statistiques();
    });
    page.querySelector("[data-rep-stats-bloc]")?.addEventListener("toggle", e => { if (e.target.open) statistiques(); });
    page.addEventListener("click", async e => {
      const b = e.target.closest("button");
      if (!b) return;
      try {
        if (b.dataset.annulerRep) {
          message((await api.reponseAnnuler(Number(b.dataset.annulerRep))).message);
          recharger();
        } else if (b.dataset.extConfirmer) {
          b.disabled = true;
          try { if (await confirmerExterne(b)) recharger({ fermer: true }); } finally { b.disabled = false; }
        } else if (b.dataset.extIgnorer) {
          await api.externeIgnorer(Number(b.dataset.extIgnorer));
          message("Ignoré : il ne sera plus proposé.");
          recharger({ fermer: true });
        } else if (b.dataset.rattacher) {
          await api.reponseRattacher(Number(b.dataset.rattacher), Number(b.dataset.eid), b.dataset.cmode);
          message("Mail rattaché à la candidature.");
          recharger({ fermer: true });
        }
      } catch (err) { message(err.message); }
    });
    Boite.brancher(recharger);
  },
};

/* ─── Ligne « Boîte lue à 14 h 15 » et « Actualiser » (D266, D282) ─────── */
/* « à 14 h 15 » aujourd'hui, « hier à 2 h 54 », « 14 déc. à 9 h » */
const aQuelleHeure = t => dateLisible(t, { heure: true }).replace(/^aujourd'hui /, "");

const Boite = {
  _minuteur: null,
  _vuEnCours: false,

  rendre(etat) {
    const texte = document.querySelector("[data-boite-texte]");
    const bouton = document.querySelector("[data-boite-actualiser]");
    if (!texte || !bouton) return;
    bouton.disabled = etat.en_cours;
    bouton.textContent = etat.en_cours ? "Lecture…" : "Actualiser";
    const l = etat.lecture || {};
    const echec = l.erreur && l.essai_le && l.essai_le >= (l.lue_le || "");
    texte.classList.toggle("is-erreur", Boolean(echec || etat.erreur));
    if (etat.en_cours) {
      texte.innerHTML = `<span class="boite__roue" aria-hidden="true"></span> ${esc(etat.etape || "Lecture de la boîte en cours")}`;
    } else if (etat.erreur && !echec) {    // bouton : erreur avant même la lecture (verrou, compte)
      texte.textContent = `Boîte non lue : ${etat.erreur}`;
    } else if (echec) {
      // court ; la cause complète au toucher
      texte.innerHTML = `<details class="suivi-boite__echec"><summary>Boîte injoignable ${esc(aQuelleHeure(l.essai_le))}</summary>
        <p>${esc(l.erreur)}</p></details>`;
    } else {
      texte.textContent = l.lue_le ? `Boîte lue ${aQuelleHeure(l.lue_le)}` : "Boîte pas encore lue";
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
    } else if (this._vuEnCours) {      // lecture finie : listes à jour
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
    this.suivre(recharger);    // une lecture lancée avant (autre onglet) : son avancement, ou la dernière
  },

  rafraichir() { return api.boiteEtat().then(e => this.rendre(e)).catch(() => {}); },
};
export const LigneBoite = Boite;

/* ============================================================================
   programmation.js — envoi programmé du mode, page Paramètres (D274)
   Quatre réglages : activé, mails par jour, plage et jours, « Me prévenir
   avant l'envoi » ; plus le seuil des offres signalées. Enregistré dès que
   ça change ; le serveur borne et renvoie les valeurs retenues.
   ============================================================================ */
import { api } from "./api.js";

const $ = sel => document.querySelector(sel);

const AIDE_PREVENIR = {
  oui: ": la liste attend ta validation. Notification quand elle est prête, rappel à mi-plage ; rien ne part sans toi.",
  non: ": l'envoi démarre seul au début de la plage, sans que tu voies la liste. Notification à la fin.",
};

function remplir(d) {
  const bloc = $("[data-prog-reglages]");
  const r = d.reglages;
  bloc.querySelector('[data-prog="actif"]').checked = r.actif;
  const objectif = bloc.querySelector('[data-prog="objectif"]');
  objectif.value = r.objectif;
  objectif.max = d.plafond;
  bloc.querySelector('[data-prog="debut"]').value = r.debut;
  bloc.querySelector('[data-prog="fin"]').value = r.fin;
  bloc.querySelectorAll("[data-prog-jour]").forEach(c => { c.checked = r.jours.includes(Number(c.dataset.progJour)); });
  bloc.querySelector('[data-prog="prevenir"]').checked = r.prevenir;
  const aide = bloc.querySelector("[data-prog-prevenir-aide]");
  aide.textContent = AIDE_PREVENIR[r.prevenir ? "oui" : "non"];
  aide.classList.toggle("prog__attention", !r.prevenir);
  const seuil = bloc.querySelector('[data-prog="seuil_offres"]');
  seuil.innerHTML = d.seuils.map(s => `<option value="${s.valeur}">${s.libelle}</option>`).join("");
  seuil.value = String(r.seuil_offres);
  bloc.querySelectorAll("[data-prog-detail]").forEach(el => { el.hidden = !r.actif; });
  $("[data-prog-resume]").textContent = d.texte;
}

function lireFormulaire() {
  const bloc = $("[data-prog-reglages]");
  const v = cle => bloc.querySelector(`[data-prog="${cle}"]`);
  return {
    actif: v("actif").checked,
    objectif: parseInt(v("objectif").value, 10),
    debut: v("debut").value,
    fin: v("fin").value,
    jours: [...bloc.querySelectorAll("[data-prog-jour]")].filter(c => c.checked).map(c => Number(c.dataset.progJour)),
    prevenir: v("prevenir").checked,
    seuil_offres: parseInt(v("seuil_offres").value, 10),
  };
}

function brancher() {
  const bloc = $("[data-prog-reglages]");
  bloc.addEventListener("change", async () => {
    const el = $("[data-prog-message]");
    const valeurs = lireFormulaire();
    if (Number.isNaN(valeurs.objectif)) { el.textContent = "Indique un nombre de mails par jour."; return; }
    try {
      const d = await api.enregistrerProgrammation(valeurs);
      remplir(d);
      el.textContent = d.reglages.objectif !== valeurs.objectif
        ? `Enregistré, ramené à ${d.reglages.objectif} mails par jour (limite du jour : ${d.plafond}).` : "Enregistré.";
      el.classList.add("is-ok");
      el.classList.remove("is-ko");
    } catch (err) {
      el.textContent = `Non enregistré : ${err.message}`;
      el.classList.remove("is-ok");
      el.classList.add("is-ko");
    }
  });
}

export const Programmation = {
  _branche: false,
  async afficher() {
    if (!$("[data-prog-reglages]")) return;
    if (!this._branche) { brancher(); this._branche = true; }
    try { remplir(await api.programmation()); } catch (err) { $("[data-prog-resume]").textContent = err.message; }
  },
};

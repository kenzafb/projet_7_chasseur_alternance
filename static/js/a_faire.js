/* ═══════════════════════════════════════════════════════════════════════════
   static/js/a_faire.js
   Liste « À faire » (D280) : une ligne par action, un bouton « Ouvrir dans
   Gmail ». La personne agit dans Gmail ; le relevé constate et ferme l'action.
   Rien à confirmer ici. Ordinateur : lien vers la conversation. iPhone : le
   même lien (le plus sûr), et l'appli Gmail par googlegmail://, à essayer.
   ═══════════════════════════════════════════════════════════════════════════ */
import { api, esc } from "./api.js";

const IOS = /iPhone|iPad|iPod/.test(navigator.userAgent)
  || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

function ligne(a) {
  const valeur = /^https?:\/\//i.test(a.valeur || "")
    ? `<a href="${esc(a.valeur)}" target="_blank" rel="noopener noreferrer">${esc(a.valeur)}</a>` : esc(a.valeur || "");
  const appli = IOS && a.gmail.appli
    ? ` <a class="btn btn--sm" href="${esc(a.gmail.appli)}">Appli Gmail</a>` : "";
  return `<li class="rep-carte a-faire__ligne">
    <p class="rep-carte__quoi">${esc(a.libelle)} · ${esc(a.entreprise || "?")}</p>
    ${valeur || a.detail ? `<p class="rep-carte__note">${valeur}${valeur && a.detail ? " · " : ""}${esc(a.detail)}</p>` : ""}
    <div class="rep-carte__actions">
      <a class="btn btn--sm btn--primary" href="${esc(a.gmail.web)}" target="_blank" rel="noopener noreferrer">Ouvrir dans Gmail</a>${appli}
    </div></li>`;
}

export const AFaire = {
  /* Liste rendue ; retourne le nombre d'actions ouvertes */
  async charger() {
    const bloc = document.querySelector("[data-a-faire]");
    if (!bloc) return 0;
    const { actions } = await api.actions();
    bloc.querySelector('[data-list="a-faire"]').innerHTML = actions.map(ligne).join("");
    bloc.querySelector("[data-a-faire-nombre]").textContent = actions.length;
    bloc.querySelector("[data-a-faire-vide]").hidden = actions.length > 0;
    return actions.length;
  },
};

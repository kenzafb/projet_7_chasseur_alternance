/* ============================================================================
   parametres.js — page Paramètres, commune aux trois modes (D122)
   Email de connexion, mot de passe, compte d'envoi. Les mots de passe saisis
   ne sont jamais gardés : formulaires vidés après chaque envoi.
   ============================================================================ */

import { api, esc } from "./api.js";
import { CompteEnvoi } from "./compte_envoi.js";
import { Notifications } from "./notifications.js";
import { Programmation } from "./programmation.js";

const $ = sel => document.querySelector(sel);

function message(cle, texte, ok) {
  const el = $(`[data-compte-message="${cle}"]`);
  if (!el) return;
  el.textContent = texte || "";
  el.classList.toggle("is-ok", ok === true);
  el.classList.toggle("is-ko", ok === false);
}

async function afficherCompte() {
  try {
    const c = await api.compte();
    $("[data-compte-email]").textContent = c.email;
  } catch (_) {}
}

const ENVOIS = {
  email: async f => {
    const r = await api.changerEmail(f.email.value, f.mot_de_passe.value);
    $("[data-compte-email]").textContent = r.email;
    return `Email de connexion changé : ${r.email}.`;
  },
  mot_de_passe: async f => {
    await api.changerMotDePasse(f.ancien.value, f.nouveau.value, f.confirmation.value);
    await afficherCompte();
    return "Mot de passe changé. Tes autres sessions sont déconnectées.";
  },
};

/* Réglages avancés du mode (D145) : enregistrés dès qu'ils changent ; le
   serveur borne chaque valeur et renvoie celles retenues */
function brancherReglages() {
  const bloc = $("[data-reglages]");
  if (!bloc) return;
  bloc.addEventListener("change", async e => {
    const champ = e.target.closest("[data-reglage]");
    if (!champ) return;
    const cle = champ.dataset.reglage;
    const choix = champ.tagName === "SELECT";   // liste à choix (seuil de l'alerte des offres, D249)
    const valeur = champ.type === "checkbox" ? champ.checked : choix ? champ.value : parseInt(champ.value, 10);
    const el = $("[data-reglages-message]");
    if (champ.type !== "checkbox" && !choix && Number.isNaN(valeur)) { el.textContent = "Indique un nombre."; return; }
    try {
      const r = await api.enregistrerReglages({ [cle]: valeur });
      if (champ.type !== "checkbox") champ.value = r[cle];
      el.textContent = champ.type !== "checkbox" && !choix && r[cle] !== valeur
        ? `Enregistré, ramené à ${r[cle]} (valeurs permises : ${champ.min} à ${champ.max}).` : "Enregistré.";
      el.classList.add("is-ok");
    } catch (err) {
      el.textContent = `Non enregistré : ${err.message}`;
      el.classList.remove("is-ok");
    }
  });
}
brancherReglages();

/* Invitations (administratrice seulement, securite) : la carte n'existe
   que pour elle ; le code n'est montré qu'une fois, à sa création */
const ETATS_INVITATION = { valable: "en attente", utilisee: "utilisée", expiree: "expirée" };
const dateCourte = iso => new Date(iso).toLocaleDateString("fr-FR", { day: "numeric", month: "short" });

async function afficherInvitations() {
  const liste = $("[data-invitations-liste]");
  if (!liste) return;
  try {
    const r = await api.invitations();
    $("[data-invitations-jours]").textContent = r.jours;
    liste.innerHTML = r.invitations.map(i => `
      <li class="invitations-liste__ligne">
        <span>Créée le ${esc(dateCourte(i.cree_le))}, ${esc(ETATS_INVITATION[i.etat] || i.etat)}
          ${i.etat === "utilisee" ? `par ${esc(i.utilisee_par || "un compte supprimé")}` : ""}
          ${i.etat === "valable" ? `jusqu'au ${esc(dateCourte(i.expire_le))}` : ""}</span>
        ${i.etat !== "utilisee" ? `<button class="btn btn--ghost" type="button" data-invitation-supprimer="${esc(i.id)}">Retirer</button>` : ""}
      </li>`).join("") || "<li>Aucune invitation pour l'instant.</li>";
  } catch (err) {
    message("invitations", err.message, false);
  }
}

function brancherInvitations() {
  const carte = $("[data-invitations]");
  if (!carte) return;
  carte.addEventListener("click", async e => {
    const creer = e.target.closest("[data-invitation-creer]");
    const retirer = e.target.closest("[data-invitation-supprimer]");
    if (!creer && !retirer) return;
    (creer || retirer).disabled = true;
    message("invitations", "");
    try {
      if (creer) {
        const r = await api.creerInvitation();
        const code = $("[data-invitation-code]");
        code.textContent = `Code : ${r.code} (valable jusqu'au ${dateCourte(r.expire_le)}, une seule fois)`;
        code.hidden = false;
      } else {
        await api.supprimerInvitation(retirer.dataset.invitationSupprimer);
        message("invitations", "Invitation retirée.", true);
      }
      await afficherInvitations();
    } catch (err) {
      message("invitations", err.message, false);
    } finally {
      (creer || retirer).disabled = false;
    }
  });
}
brancherInvitations();

/* Candidatures faites ailleurs (D269) : date de départ des accusés proposés,
   réglée ici depuis la refonte du suivi (D282) */
async function afficherExternes() {
  const champ = $("[data-externes-depuis]");
  if (!champ) return;
  champ.max = new Date().toLocaleDateString("sv-SE");
  try { champ.value = (await api.externes()).depuis || ""; } catch (_) {}
}

function brancherExternes() {
  const champ = $("[data-externes-depuis]");
  const msg = $("[data-externes-message]");
  champ?.addEventListener("change", async () => {
    if (!champ.value) return;
    try {
      await api.externesDepuis(champ.value);
      msg.textContent = "Date enregistrée : prise en compte au prochain relevé.";
    } catch (err) { msg.textContent = err.message; }
  });
}
brancherExternes();

export const Parametres = {
  _charge: false,

  async charger() {
    await afficherCompte();
    CompteEnvoi.charger();
    afficherInvitations();
    afficherExternes();
    Notifications.afficher();
    Programmation.afficher();
    if (this._charge) return;
    this._charge = true;
    document.querySelectorAll("[data-compte-form]").forEach(form => {
      form.addEventListener("submit", async e => {
        e.preventDefault();
        const cle = form.dataset.compteForm;
        const bouton = form.querySelector('[type="submit"]');
        bouton.disabled = true;
        message(cle, "");
        try {
          message(cle, await ENVOIS[cle](form), true);
          form.reset();
        } catch (err) {
          message(cle, err.message, false);
        } finally {
          bouton.disabled = false;
        }
      });
    });
  },
};

/* ============================================================================
   import_cv.js — pré-remplir le profil depuis un CV (D255)
   Le serveur lit le CV, l'IA locale le range, chaque élément absent du CV
   est écarté. Ici : une proposition par champ, avec la valeur actuelle ;
   par défaut « Ignorer » ; seuls les champs choisis sont enregistrés.
   ============================================================================ */
import { api, esc } from "./api.js";

const $ = s => document.querySelector(s);
const deps = { aDesModifications: () => false, enregistrer: async () => {}, apresImport: async () => {} };
let champs = [];

function statut(texte) { const el = $("[data-cv-statut]"); if (el) el.textContent = texte; }

function separateur(champ) {
  if (champ.champ === "langues") return ", ";
  return champ.propose.startsWith("- ") ? "\n" : " ; ";
}

function ecartes(c) {
  if (!c.ecartes.length) return "";
  return `<details class="import-cv__ecartes"><summary>${c.ecartes.length} élément(s) écarté(s) : pas écrit(s) dans le CV</summary><ul>${
    c.ecartes.map(e => `<li>${esc(e.texte)} <span class="field__hint">(absent : ${esc(e.absents.join(", "))})</span></li>`).join("")
  }</ul></details>`;
}

function rendre() {
  const zone = $("[data-cv-propositions]");
  zone.innerHTML = champs.map((c, i) => {
    if (c.champ === "competences") {
      const nouvelles = c.propose.length
        ? `<ul class="import-cv__tags">${c.propose.map((x, j) => `<li><label><input type="checkbox" data-cv-comp="${j}"> ${esc(x)}</label></li>`).join("")}</ul>`
        : `<p class="field__hint">Aucune compétence nouvelle trouvée dans le CV.</p>`;
      return `<fieldset class="import-cv__champ"><legend>${esc(c.libelle)} à ajouter</legend>
        <p class="field__hint">Déjà dans ton profil : ${esc(c.actuel.join(", ") || "aucune")}</p>${nouvelles}${ecartes(c)}</fieldset>`;
    }
    if (!c.propose) {
      return `<fieldset class="import-cv__champ"><legend>${esc(c.libelle)}</legend>
        <p class="field__hint">Rien trouvé dans le CV pour ce champ.</p>${ecartes(c)}</fieldset>`;
    }
    const nom = `cv-choix-${i}`;
    return `<fieldset class="import-cv__champ"><legend>${esc(c.libelle)}</legend>
      <p class="field__hint">Actuellement : ${c.actuel ? `<span class="import-cv__actuel">${esc(c.actuel)}</span>` : "vide"}</p>
      <label class="field"><span class="field__label">Proposé (modifiable)</span>
        <textarea class="field__area" rows="${Math.min(8, c.propose.split("\n").length + 1)}" data-cv-texte="${i}">${esc(c.propose)}</textarea></label>
      <div class="import-cv__radios" role="radiogroup" aria-label="${esc(c.libelle)}">
        <label><input type="radio" name="${nom}" value="ignorer" checked> Ignorer</label>
        <label><input type="radio" name="${nom}" value="remplacer"> Remplacer</label>
        ${c.actuel ? `<label><input type="radio" name="${nom}" value="ajouter"> Ajouter à la suite</label>` : ""}
      </div>${ecartes(c)}</fieldset>`;
  }).join("");
  $("[data-cv-actions]").hidden = !champs.length;
}

function choisis() {
  const out = {};
  champs.forEach((c, i) => {
    if (c.champ === "competences") {
      const coches = [...document.querySelectorAll("[data-cv-comp]:checked")].map(b => c.propose[Number(b.dataset.cvComp)]);
      if (coches.length) out.competences = coches;
      return;
    }
    const choix = document.querySelector(`input[name="cv-choix-${i}"]:checked`)?.value;
    const texte = document.querySelector(`[data-cv-texte="${i}"]`)?.value.trim() || "";
    if (!texte || !choix || choix === "ignorer") return;
    out[c.champ] = choix === "ajouter" ? `${c.actuel.trimEnd()}${separateur(c)}${texte}` : texte;
  });
  return out;
}

function vider() {
  champs = [];
  $("[data-cv-propositions]").innerHTML = "";
  $("[data-cv-actions]").hidden = true;
}

async function lire() {
  const fichier = $("[data-cv-fichier]")?.files[0];
  if (!fichier) { statut("Choisis un CV en PDF ou en Word (.docx)."); return; }
  if (deps.aDesModifications()) {
    if (!confirm("Tes modifications du profil doivent d'abord être enregistrées. Les enregistrer maintenant ?")) return;
    if (!(await deps.enregistrer())) return;     // refusé : le formulaire garde ses modifications
  }
  vider();
  const bouton = $("[data-cv-lire]");
  bouton.disabled = true;
  statut("Lecture du CV par l'IA locale… (une à deux minutes sur processeur)");
  try {
    const fd = new FormData();
    fd.append("fichier", fichier);
    const r = await api.lireCV(fd);
    champs = r.champs || [];
    rendre();
    statut(`CV lu (${Number(r.caracteres).toLocaleString("fr-FR")} caractères). Choisis, champ par champ, ce que tu gardes.`);
  } catch (e) {
    statut(e.message || "Lecture du CV impossible.");
  } finally {
    bouton.disabled = false;
  }
}

async function appliquer() {
  const donnees = choisis();
  if (!Object.keys(donnees).length) { statut("Rien de choisi : rien n'est enregistré."); return; }
  try {
    const r = await api.appliquerCV(donnees);
    const libelles = (r.enregistres || []).map(k => champs.find(c => c.champ === k)?.libelle || k);
    vider();
    const f = $("[data-cv-fichier]"); if (f) f.value = "";
    await deps.apresImport();
    statut(`✓ Enregistré : ${libelles.join(", ")}`);
  } catch (e) {
    statut(e.message || "Enregistrement impossible.");
  }
}

export const ImportCV = {
  _branche: false,
  brancher(fonctions) {
    Object.assign(deps, fonctions || {});
    if (this._branche) return;
    this._branche = true;
    $("[data-cv-lire]")?.addEventListener("click", lire);
    $("[data-cv-appliquer]")?.addEventListener("click", appliquer);
    $("[data-cv-annuler]")?.addEventListener("click", () => { vider(); statut(""); const p = $("[data-cv]"); if (p) p.hidden = true; });
    // Menu « Remplir plus vite » : ouvre le panneau du CV, et se referme après chaque choix
    $("[data-cv-ouvrir]")?.addEventListener("click", () => {
      const p = $("[data-cv]"); if (!p) return;
      p.hidden = false; $("[data-cv-fichier]")?.focus();
    });
    document.querySelectorAll("[data-menu-remplir] button").forEach(b =>
      b.addEventListener("click", () => b.closest("details")?.removeAttribute("open")));
  },
};

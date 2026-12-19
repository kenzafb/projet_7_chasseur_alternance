/* ============================================================================
   api.js — couche d'accès à l'API FastAPI
   Toutes les requêtes réseau passent par ici. Le reste du code ne connaît
   que des fonctions, jamais des URL.
   ============================================================================ */

/* Mode de chasse de la page : vient de l'URL (/alternance, /job), posé par
   le serveur sur <html data-mode>. Chaque appel à l'API le transmet
   (paramètre « mode ») : deux onglets dans deux modes ne se gênent pas. */
export const MODE = document.documentElement.dataset.mode;

/* Lien externe sûr (D132) : seulement http(s), sinon "" ; le serveur filtre
   déjà, la page vérifie encore avant de mettre un lien dans un href */
export function lienSur(url) {
  const texte = String(url ?? "").trim();
  return /^https?:\/\/[^\s<>"'`]+$/i.test(texte) ? texte : "";
}

/* Compteur de ce qui attend (menu et barre d'onglets du téléphone) : masqué
   à zéro, nommé pour les lecteurs d'écran */
export function majCompteur(cle, n, libelle) {
  document.querySelectorAll(`[data-count="${cle}"]`).forEach(c => {
    c.textContent = Number(n || 0).toLocaleString("fr-FR");
    c.hidden = !n;
    c.setAttribute("aria-label", libelle);
  });
}

/* Dates lisibles (D282) : « aujourd'hui à 14 h 15 », « hier », « 14 déc. »,
   « 3 mars 2025 » une autre année ; jamais « 2026-12-14 01:54 ». Accepte
   « AAAA-MM-JJ » (un jour) ou un instant ISO (avec heure si heure: true). */
const MOIS_COURTS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
export function heureLisible(d) {
  return d.getMinutes() ? `${d.getHours()} h ${String(d.getMinutes()).padStart(2, "0")}` : `${d.getHours()} h`;
}
export function dateLisible(valeur, { heure = false, maintenant = new Date() } = {}) {
  // « AAAA-MM-JJ HH:MM » (heure de Paris, routes plus anciennes) : lu comme une heure locale
  const texte = String(valeur ?? "").trim().replace(/^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})/, "$1T$2");
  if (!texte) return "";
  const jourSeul = /^\d{4}-\d{2}-\d{2}$/.test(texte);
  const d = jourSeul ? new Date(`${texte}T12:00:00`) : new Date(texte);
  if (Number.isNaN(d.getTime())) return "";
  const jour = x => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const ecart = Math.round((jour(maintenant) - jour(d)) / 86400000);
  const quand = ecart === 0 ? "aujourd'hui" : ecart === 1 ? "hier"
    : `${d.getDate()} ${MOIS_COURTS[d.getMonth()]}${d.getFullYear() === maintenant.getFullYear() ? "" : ` ${d.getFullYear()}`}`;
  return heure && !jourSeul ? `${quand} à ${heureLisible(d)}` : quand;
}

/* « le 14 déc. », mais « aujourd'hui », « hier » sans « le » */
export const leJour = d => (/^\d/.test(d) ? `le ${d}` : d);

/* Texte sûr dans du HTML construit par les modules */
export function esc(texte) {
  return String(texte ?? "").replace(/[&<>"']/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

export function avecMode(url) {
  const u = new URL(url, location.origin);
  if (u.pathname.startsWith("/api/") && !u.searchParams.has("mode")) u.searchParams.set("mode", MODE);
  return u.pathname + u.search;
}

/* Session absente ou expirée : retour à la page de connexion, qui le dit
   (rien n'a été enregistré) ; l'appel s'arrête là (D280) */
export const SESSION_EXPIREE = "Session expirée : rien n'a été enregistré. Reconnecte-toi.";
function verifierSession(r) {
  if (r.status === 401) {
    window.location.href = "/login?expiree=1";
    throw new Error(SESSION_EXPIREE);
  }
}

/* Pas de réseau, ou le Chasseur injoignable (PC éteint, Tailscale coupé) :
   un message clair à la place de « Failed to fetch » ou « Load failed » (D280) */
export const HORS_LIGNE_GET = "Pas de connexion au Chasseur : la page n'a pas pu être mise à jour. Réessaie une fois connecté au réseau.";
export const HORS_LIGNE_POST = "Pas de connexion au Chasseur : rien n'a été validé ni enregistré. Réessaie une fois connecté au réseau.";
async function appel(url, options) {
  try {
    return await fetch(url, options);
  } catch (_) {
    throw new Error(options?.method === "POST" ? HORS_LIGNE_POST : HORS_LIGNE_GET);
  }
}

/* Limite saisie dans un champ [data-limite="cle"], envoyée telle quelle : le
   serveur la ramène dans ses bornes et renvoie la valeur appliquée, affichée
   par confirmerLancement. Champ absent ou vide : défaut du serveur */
export function limite(cle) {
  const champ = document.querySelector(`[data-limite="${cle}"]`);
  const n = parseInt(champ?.value, 10);
  return !champ || Number.isNaN(n) ? undefined : n;
}

/* Confirmation d'un lancement avec la valeur réellement appliquée par le
   serveur ; le champ reprend cette valeur. */
const LANCEMENTS = {
  offres:      { champ: "max_offres",      texte: n => `Recherche lancée : ${n} offres ajoutées au plus, sans analyse` },
  analyses:    { champ: "max_analyses",    texte: n => `Analyse lancée : ${n} offres au plus, les plus récentes d'abord` },
  entreprises: { champ: "max_entreprises", texte: n => `Recherche d'entreprises lancée : ${n} nouvelles au plus` },
  scrapees:    { champ: "max_scrapees",    texte: n => `Recherche des emails lancée : ${n} entreprises au plus` },
  mails:       { champ: "limite",          texte: n => `Envoi lancé : ${n} mails au plus` },
  revalidations: { champ: "max_revalidations", texte: n => `Vérification par l'IA lancée : ${n} entreprises au plus` },
};

export function confirmerLancement(cle, demandee, reponse) {
  const regle = LANCEMENTS[cle];
  const appliquee = reponse?.[regle.champ];
  if (appliquee === undefined) return;
  let texte = regle.texte(appliquee);
  if (demandee !== undefined && demandee !== appliquee) texte += ` (demandé : ${demandee}, ramené à ${appliquee})`;
  if (reponse.mode_test) texte += ". Mode essai : tout part vers ton adresse d'expédition";
  if (reponse.avertissement) texte += ". ⚠️ " + reponse.avertissement.replace(/\.$/, "");
  const champ = document.querySelector(`[data-limite="${cle}"]`);
  if (champ) champ.value = appliquee;
  const el = document.querySelector("[data-confirmation]");
  if (!el) return;
  el.classList.remove("is-erreur");
  el.textContent = texte + ".";
  el.hidden = false;
  clearTimeout(confirmerLancement._minuteur);
  confirmerLancement._minuteur = setTimeout(() => { el.hidden = true; }, 20000);
}

async function get(url) {
  url = avecMode(url);
  const r = await appel(url);
  verifierSession(r);
  if (!r.ok) throw new Error(`GET ${url} → ${r.status}`);
  return r.json();
}

/* GET dont l'erreur garde le message du serveur ({"erreur"}) : « Gmail ne répond pas... » (D288) */
async function getAvecMessage(url) {
  url = avecMode(url);
  const r = await appel(url);
  verifierSession(r);
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.erreur || "Lecture impossible : réessaie dans un moment.");
  return d;
}

async function post(url, body) {
  url = avecMode(url);
  const r = await appel(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : "{}",
  });
  verifierSession(r);
  if (!r.ok) {
    let detail = "";
    try { detail = (await r.json()).erreur || ""; } catch (_) {}
    throw new Error(detail || `POST ${url} → ${r.status}`);
  }
  return r.json();
}

/* Envoi multipart (téléversement de fichier) */
async function postForm(url, formData) {
  url = avecMode(url);
  const r = await appel(url, { method: "POST", body: formData });
  verifierSession(r);
  if (!r.ok) {
    let detail = "";
    try { detail = (await r.json()).erreur || ""; } catch (_) {}
    throw new Error(detail || `POST ${url} → ${r.status}`);
  }
  return r.json();
}

/* Télécharge un fichier servi par l'API (PDF...) : vrai téléchargement
   navigateur, sous le nom donné par le serveur ou `nom` à défaut. */
async function telecharger(url, nom) {
  url = avecMode(url);
  const r = await appel(url);
  verifierSession(r);
  if (!r.ok) {
    let detail = "";
    try { detail = (await r.json()).erreur || ""; } catch (_) {}
    throw new Error(detail || `GET ${url} → ${r.status}`);
  }
  const blob = await r.blob();
  const lien = document.createElement("a");
  lien.href = URL.createObjectURL(blob);
  lien.download = nom || "document.pdf";
  document.body.appendChild(lien);
  lien.click();
  lien.remove();
  setTimeout(() => URL.revokeObjectURL(lien.href), 10000);
}

export const api = {
  // Offres / candidatures
  candidatures:      ()        => get("/api/candidatures"),
  distance:          ()        => get("/api/distance"),   // rayon et points de départ du profil (D220)
  ficheOffre:        (id)      => get(`/api/offre/fiche?id=${encodeURIComponent(id)}`),   // D225
  recherche:         (max)     => post("/api/recherche", { max_offres: max }),
  statutPipelines:   ()        => get("/api/statut_pipelines"),
  analyseAttente:    (max, toute = false) => post("/api/analyse", toute ? { toute_la_file: true } : { max_analyses: max }),
  analyseStatut:     ()        => get("/api/analyse/statut"),
  analyseStop:       ()        => post("/api/analyse/stop"),
  analyser:          (id)      => post("/api/analyser", { id }),
  paragrapheLettre:  (id)      => post("/api/lettre/paragraphe", { id }),
  assemblerLettre:   (id, paragraphe) => post("/api/lettre/assembler", { id, paragraphe }),
  apercuLettre:      (id, paragraphe, lettre) => post("/api/lettre/apercu", lettre === null ? { id, paragraphe } : { id, paragraphe, lettre }),
  majStatut:         (id, s)   => post("/api/maj_statut", { id, statut: s }),
  offreVue:          (id)      => post("/api/offre/vue", { id }),
  postuler:          (id, corps) => post("/api/offre/postuler", { id, ...corps }),
  externes:          () => get("/api/externes"),
  externeConfirmer:  corps => post("/api/externes/confirmer", corps),
  externeIgnorer:    id => post("/api/externes/ignorer", { id }),
  externesDepuis:    date => post("/api/externes/depuis", { date }),
  desarchiver:       (id)      => post("/api/offre/archivage", { id, desarchiver: true }),
  changerRaison:     (id, r)   => post("/api/offre/archivage", { id, raison: r }),
  sauvegarder:       (payload) => post("/api/sauvegarder", payload),
  // Génère le PDF côté serveur puis le télécharge
  telechargerPdf:    async (id, l) => {
    const r = await post("/api/telecharger_pdf", { id, lettre: l });
    await telecharger(r.url, r.nom);
  },

  // Profil, mode, domaines
  profil:          ()        => get("/api/profil"),
  sauverProfil:    (donnees) => post("/api/profil", donnees),
  completudeProfil: ()       => get("/api/profil/completude"),
  mode:            ()        => get("/api/mode"),
  domaines:        ()        => get("/api/domaines"),
  criteresOptions: ()        => get("/api/criteres_options"),
  envoyerPiece:    (fd)      => postForm("/api/profil/upload", fd),
  supprimerPiece:  (nom)     => post("/api/profil/piece/supprimer", { nom }),
  // Copie de sections depuis le profil d'un autre mode (cible : mode de la page)
  copieSections:   (source)  => get(`/api/profil/copie/sections?source=${encodeURIComponent(source)}`),
  copieApercu:     (source, sections) => post("/api/profil/copie/apercu", { source, sections }),
  copierProfil:    (source, sections, ecraser) => post("/api/profil/copie", { source, sections, ecraser }),
  // Import d'un CV (D255) : propositions, puis enregistrement de ce qui est validé
  lireCV:          (fd)      => postForm("/api/profil/cv/lire", fd),
  appliquerCV:     (champs)  => post("/api/profil/cv/appliquer", { champs }),

  // Réglages avancés du mode (page Paramètres, D145)
  enregistrerReglages: (corps) => post("/api/reglages", corps),
  // Compte de connexion (page Paramètres)
  compte:            ()      => get("/api/compte"),
  changerMotDePasse: (ancien, nouveau, confirmation) => post("/api/compte/mot_de_passe", { ancien, nouveau, confirmation }),
  changerEmail:      (email, mot_de_passe) => post("/api/compte/email", { email, mot_de_passe }),
  invitations:       ()      => get("/api/invitations"),
  notifications:     ()      => get("/api/notifications"),
  abonnerAppareil:   abonnement => post("/api/notifications/abonnement", abonnement),
  retirerAppareil:   id      => post(`/api/notifications/appareils/${encodeURIComponent(id)}/retirer`),
  notificationEssai: ()      => post("/api/notifications/essai"),
  typesNotifications: actifs => post("/api/notifications/types", { actifs }),
  creerInvitation:   ()      => post("/api/invitations"),
  supprimerInvitation: id    => post(`/api/invitations/${encodeURIComponent(id)}/supprimer`),

  // Compte d'envoi (le mot de passe part au serveur, il n'en revient jamais)
  compteEnvoi:          ()      => get("/api/compte_envoi"),
  enregistrerCompte:    (corps) => post("/api/compte_envoi", corps),
  supprimerCompte:      ()      => post("/api/compte_envoi/supprimer"),
  testerCompte:         ()      => post("/api/compte_envoi/tester"),
  mailTestCompte:       ()      => post("/api/compte_envoi/mail_test"),
  modeTestCompte:       (actif) => post("/api/compte_envoi/mode_test", { actif }),

  // Spontanées
  postuleLba:      (id, date) => post("/api/spontanees/postule_lba", { id, date }),
  postule:         (id, date, lien) => post("/api/spontanees/postule", { id, date, lien }),
  nonContactees:   () => get("/api/spontanees/non_contactees"),
  // Suivi unique des candidatures (offres postulées et spontanées, D107)
  suivi:         ()           => get("/api/suivi"),
  accueil:       ()           => get("/api/accueil"),
  suiviStatut:   (type, id, statut) => post("/api/suivi/statut", { type, id, statut }),
  // Réponses reçues (D229)
  actions:       (tousModes) => get(`/api/actions${tousModes ? "?tous_modes=true" : ""}`),
  jaiPostule:    (id) => post("/api/actions/postule", { id }),            // D287
  texteMail:     (id) => getAvecMessage(`/api/actions/${encodeURIComponent(id)}/texte`),   // D288 : lu dans Gmail si absent
  annulerPostule: (id) => post("/api/actions/postule/annuler", { id }),
  reponses:      (categorie, tousModes) => get(`/api/reponses?categorie=${encodeURIComponent(categorie || "")}${tousModes ? "&tous_modes=true" : ""}`),
  reponseAnnuler:   (id)        => post("/api/reponses/annuler", { id }),
  reponseRattacher: (id, entreprise_id, mode_candidature) => post("/api/reponses/rattacher", { id, entreprise_id, mode_candidature }),
  boiteActualiser:  ()          => post("/api/boite/actualiser"),
  boiteEtat:        ()          => get("/api/boite/etat"),
  statistiques:     (depuis, jusqua) => get(`/api/statistiques?depuis=${encodeURIComponent(depuis || "")}&jusqua=${encodeURIComponent(jusqua || "")}`),
  spStats:    ()       => get("/api/spontanees/stats"),
  spFetch:    (max)    => post("/api/spontanees/fetch", { max_entreprises: max }),
  spScraper:  (max)    => post("/api/spontanees/scraper", { max_scrapees: max }),
  spEnvoyer:  (ids)    => post("/api/spontanees/envoyer", { ids }),
  spCampagne: ()       => get("/api/spontanees/campagne"),
  spCampagneLancer:  (modes, cible) => post("/api/spontanees/campagne/lancer", { modes, cible }),
  // Envoi programmé du mode (D274)
  programmation:        ()        => get("/api/programmation"),
  enregistrerProgrammation: (r)   => post("/api/programmation", r),
  validerProgrammation: (ids, relances) => post("/api/programmation/valider", {
    ...(ids && ids.length ? { ids } : {}), ...(relances && relances.length ? { relances } : {}) }),
  incertains:          ()        => get("/api/incertains"),
  incertainParti:      (id)      => post("/api/incertains/parti", { entreprise_id: id }),
  incertainRenvoyer:   (id)      => post("/api/incertains/renvoyer", { entreprise_id: id }),
  annulerProgrammation: ()        => post("/api/programmation/annuler", {}),
  spCampagneArreter: ()             => post("/api/spontanees/campagne/arreter"),
  spStop:     ()       => post("/api/spontanees/stop"),
  spAValider:  ()      => get("/api/spontanees/a_valider"),
  spValider:   (id)    => post("/api/spontanees/valider", { id }),
  spValiderAdresse: (id, adresse) => post("/api/spontanees/valider_adresse", { id, adresse }),
  spRejeterAdresse: (id, adresse) => post("/api/spontanees/rejeter_adresse", { id, adresse }),
  spDestinataire: (id, adresse) => post("/api/spontanees/destinataire", { id, adresse }),
  spRevalider: (max)   => post("/api/spontanees/revalider", { max_revalidations: max }),
};

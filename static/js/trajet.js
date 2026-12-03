/* ============================================================================
   trajet.js — temps de trajet en transports (D256) dans les listes (D263) :
   filtre « Moins de N min » et tri par durée, pour les offres et les
   Spontanées. Une ligne sans durée connue (pas encore calculée, ou pas de
   trajet en transports) reste visible par défaut et passe en fin de tri.
   Aucune note automatique : l'affichage seulement.
   ============================================================================ */

/* Durée en minutes, null si inconnue */
export function minutesDe(x) {
  const m = x && x.trajet ? x.trajet.minutes : null;
  return typeof m === "number" && Number.isFinite(m) ? m : null;
}

/* max : "all" ou un nombre de minutes ; garderInconnues : lignes sans durée gardées */
export function dansLeTemps(x, max, garderInconnues = true) {
  if (max === "all" || max == null || max === "") return true;
  const m = minutesDe(x);
  return m == null ? Boolean(garderInconnues) : m <= Number(max);
}

/* Durée croissante, lignes sans durée à la fin (0 : à départager ailleurs) */
export function parTrajet(a, b) {
  const ma = minutesDe(a), mb = minutesDe(b);
  return (ma == null) - (mb == null) || (ma ?? 0) - (mb ?? 0);
}

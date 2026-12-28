/**
 * Utilitários globais de formatação (pt-BR): pluralização e datas/horas unificadas.
 */

export function pluralize(count: number, singular: string, plural: string): string {
  const safe = Number.isFinite(count) ? count : 0;
  return `${safe} ${safe === 1 ? singular : plural}`;
}

export function formatDateTime(iso?: string | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatTimeOnly(iso?: string | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString("pt-BR", {
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function latestIsoTimestamp(...values: Array<string | null | undefined>): string | null {
  let bestMs = -Infinity;
  let bestIso: string | null = null;
  for (const val of values) {
    if (!val) continue;
    const ms = Date.parse(val);
    if (Number.isFinite(ms) && ms > bestMs) {
      bestMs = ms;
      bestIso = val;
    }
  }
  return bestIso;
}

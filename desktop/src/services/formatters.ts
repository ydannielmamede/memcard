/**
 * Utilitários globais de formatação (pt-BR): pluralização e datas/horas unificadas.
 */

export function formatBytes(bytes?: number | null): string {
  const safe = typeof bytes === "number" && Number.isFinite(bytes) && bytes >= 0 ? bytes : 0;
  if (safe < 1024) return `${safe} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let value = safe / 1024;
  let unitIdx = 0;
  while (value >= 1024 && unitIdx < units.length - 1) {
    value /= 1024;
    unitIdx += 1;
  }
  return `${value.toLocaleString("pt-BR", { minimumFractionDigits: value < 10 ? 1 : 0, maximumFractionDigits: 1 })} ${units[unitIdx]}`;
}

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

export function earliestIsoTimestamp(...values: Array<string | null | undefined>): string | null {
  let bestMs = Infinity;
  let bestIso: string | null = null;
  for (const val of values) {
    if (!val) continue;
    const ms = Date.parse(val);
    if (Number.isFinite(ms) && ms < bestMs) {
      bestMs = ms;
      bestIso = val;
    }
  }
  return bestIso;
}

export function formatCleanBytes(bytes?: number | null): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) return "";
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${Math.round(kb)} KB`;
  const units = ["MB", "GB", "TB"];
  let value = kb / 1024;
  let unitIdx = 0;
  while (value >= 1024 && unitIdx < units.length - 1) {
    value /= 1024;
    unitIdx += 1;
  }
  const rounded = Math.round(value * 10) / 10;
  const isWhole = Math.abs(rounded - Math.round(rounded)) < 0.01;
  return `${rounded.toLocaleString("pt-BR", {
    minimumFractionDigits: isWhole ? 0 : 1,
    maximumFractionDigits: isWhole ? 0 : 1,
  })} ${units[unitIdx]}`;
}

export function formatRelativeSaveDate(iso?: string | null, now = new Date()): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const hhmm = date.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const diffDays = Math.round((startOfDay(now) - startOfDay(date)) / 86_400_000);
  if (diffDays === 0) return `hoje, ${hhmm}`;
  if (diffDays === 1) return `ontem, ${hhmm}`;
  const ddmm = date.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" });
  return `${ddmm}, ${hhmm}`;
}

export function formatSaveOrigin(
  latestDevice?: string | null,
  localDeviceName?: string | null,
): string | null {
  const trimmed = (latestDevice ?? "").trim();
  if (!trimmed) return null;
  const low = trimmed.toLowerCase();
  if (low === "switch" || low === "nintendo switch" || low === "jksv") {
    return "do Switch";
  }
  if (low === "android") {
    return "do Android";
  }
  if (low === "pc") {
    return null;
  }
  const localLow = (localDeviceName ?? "").trim().toLowerCase();
  if (localLow && low === localLow) {
    return null;
  }
  return `de ${trimmed}`;
}

export function formatSaveMetaLine(opts: {
  lastModified?: string | null;
  size?: number | null;
  latestDevice?: string | null;
  localDeviceName?: string | null;
  reason?: string | null;
  now?: Date;
}): string {
  const parts: string[] = [];
  const rel = formatRelativeSaveDate(opts.lastModified, opts.now);
  if (rel) parts.push(`Save de ${rel}`);
  const sz = formatCleanBytes(opts.size);
  if (sz) parts.push(sz);
  const origin = formatSaveOrigin(opts.latestDevice, opts.localDeviceName);
  if (origin) parts.push(origin);
  if (opts.reason) parts.push(opts.reason);
  return parts.join(" · ");
}

export function formatCardSaveFooter(opts: {
  lastModified?: string | null;
  latestSize?: number | null;
  versionCount?: number;
  now?: Date;
}): string {
  const parts: string[] = [];
  if (opts.lastModified) {
    const date = new Date(opts.lastModified);
    if (!Number.isNaN(date.getTime())) {
      const now = opts.now ?? new Date();
      const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
      const diffDays = Math.round((startOfDay(now) - startOfDay(date)) / 86_400_000);
      const hhmm = date.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
      if (diffDays === 0) {
        parts.push(`Hoje, ${hhmm}`);
      } else if (diffDays === 1) {
        parts.push(`Ontem, ${hhmm}`);
      } else {
        const dayMonth = date
          .toLocaleDateString("pt-BR", { day: "numeric", month: "short" })
          .replace(/\./g, "")
          .replace(/\s+de\s+/i, " ");
        parts.push(dayMonth);
      }
    }
  }
  const sz = formatCleanBytes(opts.latestSize);
  if (sz) parts.push(sz);
  if (parts.length > 0) return parts.join(" · ");
  return opts.versionCount ? pluralize(opts.versionCount, "versão", "versões") : "Sem saves ainda";
}

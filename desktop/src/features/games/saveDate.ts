import { formatRelativeSaveDate } from "../../services/formatters";

/** Inclui o ano nos históricos que atravessam a virada do ano. */
export function saveDate(iso?: string | null, now = new Date()): string {
  const relative = formatRelativeSaveDate(iso, now);
  if (!iso || !relative) return "";
  const date = new Date(iso);
  if (date.getFullYear() !== now.getFullYear()) {
    return date.toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" });
  }
  return relative.replace(/^./, (first) => first.toUpperCase());
}

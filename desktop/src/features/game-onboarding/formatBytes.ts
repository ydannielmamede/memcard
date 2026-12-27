export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let idx = 0;
  while (value >= 1024 && idx < units.length - 1) {
    value /= 1024;
    idx += 1;
  }
  const formatted = idx === 0 ? String(Math.round(value)) : value.toFixed(1).replace(".", ",");
  return `${formatted} ${units[idx]}`;
}

export function formatEta(etaSecs: number | null | undefined): string | null {
  if (etaSecs == null || !Number.isFinite(etaSecs) || etaSecs <= 0) return null;
  if (etaSecs < 60) return `~${Math.round(etaSecs)} s`;
  const mins = Math.floor(etaSecs / 60);
  const secs = Math.round(etaSecs % 60);
  return `~${mins}m ${secs}s`;
}

export function gameInitials(name: string): string {
  const parts = name
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
}

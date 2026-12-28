import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useNavigate } from "react-router-dom";
import { useBackend } from "../../app/providers/BackendContext";
import { useFocusTrap } from "../../hooks/useFocusTrap";
import { tauriClient } from "../../services/tauriClient";
import type { ConflictDto, GameSummaryDto } from "../../services/types";
import { Tag, type TagTone } from "./Tag";
import styles from "./QuickSearchPalette.module.css";

type PaletteItem = {
  id: string;
  group: "JOGOS" | "CONFLITOS ABERTOS" | "AÇÕES RÁPIDAS";
  title: string;
  subtitle: string;
  badge: string;
  tone: TagTone;
  onSelect: () => void;
};

export function QuickSearchPalette({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const backend = useBackend();
  const navigate = useNavigate();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const [games, setGames] = useState<GameSummaryDto[]>([]);
  const [conflicts, setConflicts] = useState<ConflictDto[]>([]);
  const [loading, setLoading] = useState(false);

  useFocusTrap(containerRef, {
    active: open,
    onEscape: onClose,
    autoFocus: true,
  });

  useEffect(() => {
    if (!open) {
      setQuery("");
      setActiveIndex(0);
      return;
    }
    const raf = window.requestAnimationFrame(() => inputRef.current?.focus());
    return () => window.cancelAnimationFrame(raf);
  }, [open]);

  useEffect(() => {
    if (!open || !backend.isTauri) return;
    let active = true;
    const timer = window.setTimeout(() => {
      setLoading(true);
      void Promise.allSettled([
        backend.serverProfile
          ? tauriClient.listGames({
              query: query.trim() || undefined,
              page: 1,
              perPage: 8,
            })
          : Promise.resolve(null),
        backend.serverProfile
          ? tauriClient.listConflicts("open")
          : Promise.resolve(null),
      ])
        .then(([gamesRes, conflictsRes]) => {
          if (!active) return;
          if (gamesRes.status === "fulfilled" && gamesRes.value) {
            setGames(gamesRes.value.games ?? []);
          }
          if (conflictsRes.status === "fulfilled" && conflictsRes.value) {
            setConflicts(conflictsRes.value.conflicts ?? []);
          }
        })
        .finally(() => {
          if (active) setLoading(false);
        });
    }, 100);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [open, query, backend.isTauri, backend.serverProfile]);

  const items = useMemo<PaletteItem[]>(() => {
    const q = query.trim().toLowerCase();
    const match = (text: string) => !q || text.toLowerCase().includes(q);
    const list: PaletteItem[] = [];

    for (const g of games.slice(0, 6)) {
      list.push({
        id: `game-${g.id}`,
        group: "JOGOS",
        title: g.name,
        subtitle: `${g.platform} · ${g.versionCount} ${g.versionCount === 1 ? "versão" : "versões"}`,
        badge: g.openConflicts > 0 ? "Conflito" : "Jogo",
        tone: g.openConflicts > 0 ? "error" : "success",
        onSelect: () => {
          onClose();
          navigate(`/games/${g.id}`);
        },
      });
    }

    const pcGames = backend.pcAgent?.games ?? [];
    for (const pg of pcGames) {
      if (!match(pg.name)) continue;
      if (games.some((sg) => sg.name.toLowerCase() === pg.name.toLowerCase())) continue;
      const slug = pg.name
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-|-$/g, "");
      list.push({
        id: `local-${pg.name}`,
        group: "JOGOS",
        title: pg.name,
        subtitle: "PC · Local",
        badge: "Local",
        tone: "info",
        onSelect: () => {
          onClose();
          navigate(`/games/local/${slug}`);
        },
      });
      if (list.length >= 10) break;
    }

    for (const c of conflicts) {
      if (!match(c.gameName) && !match(c.reasonLabel) && !match("conflito")) continue;
      list.push({
        id: `conflict-${c.id}`,
        group: "CONFLITOS ABERTOS",
        title: c.gameName,
        subtitle: c.reasonLabel || "Versões divergentes aguardando escolha",
        badge: "Resolver",
        tone: "error",
        onSelect: () => {
          onClose();
          navigate("/conflicts");
        },
      });
      if (list.filter((i) => i.group === "CONFLITOS ABERTOS").length >= 4) break;
    }

    const quickActions: Array<Omit<PaletteItem, "group">> = [
      {
        id: "act-games",
        title: "Abrir jogos",
        subtitle: "Ver biblioteca sincronizada e jogos locais",
        badge: "Ir",
        tone: "panel",
        onSelect: () => {
          onClose();
          navigate("/games");
        },
      },
      {
        id: "act-pc-sync",
        title: "Gerenciar este PC",
        subtitle: "Sincronização automática, atalhos e prefixos",
        badge: "Ir",
        tone: "panel",
        onSelect: () => {
          onClose();
          navigate("/pc-sync");
        },
      },
      {
        id: "act-settings",
        title: "Abrir configurações",
        subtitle: "Preferências, aparência e diagnóstico",
        badge: "Ir",
        tone: "panel",
        onSelect: () => {
          onClose();
          navigate("/settings");
        },
      },
      {
        id: "act-storage",
        title: "Abrir armazenamento",
        subtitle: "Bibliotecas, retenção e tarefas",
        badge: "Ir",
        tone: "panel",
        onSelect: () => {
          onClose();
          navigate("/storage");
        },
      },
    ];
    for (const qa of quickActions) {
      if (match(`${qa.title} ${qa.subtitle}`)) {
        list.push({ ...qa, group: "AÇÕES RÁPIDAS" });
      }
    }

    return list;
  }, [backend.pcAgent?.games, conflicts, games, navigate, onClose, query]);

  useEffect(() => {
    setActiveIndex(0);
  }, [items.length, query]);

  if (!open || typeof document === "undefined") return null;

  const grouped: Array<{ label: PaletteItem["group"]; entries: Array<{ item: PaletteItem; index: number }> }> = [];
  items.forEach((item, index) => {
    let bucket = grouped.find((g) => g.label === item.group);
    if (!bucket) {
      bucket = { label: item.group, entries: [] };
      grouped.push(bucket);
    }
    bucket.entries.push({ item, index });
  });

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (items.length > 0) setActiveIndex((prev) => (prev + 1) % items.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (items.length > 0) setActiveIndex((prev) => (prev - 1 + items.length) % items.length);
    } else if (e.key === "Enter") {
      e.preventDefault();
      const target = items[activeIndex];
      if (target) target.onSelect();
    }
  };

  return createPortal(
    <div
      className={styles.backdrop}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={containerRef}
        tabIndex={-1}
        className={styles.palette}
        role="dialog"
        aria-modal="true"
        aria-label="Busca rápida"
      >
        <div className={styles.inputRow}>
          <svg
            className={styles.searchIcon}
            width="18"
            height="18"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            aria-hidden="true"
          >
            <circle cx="11" cy="11" r="7" />
            <path d="m20 20-3.5-3.5" />
          </svg>
          <input
            ref={inputRef}
            type="search"
            className={styles.input}
            placeholder="Buscar jogos, conflitos ou ações…"
            aria-label="Buscar jogos, conflitos ou ações"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={handleKeyDown}
          />
          <span className={styles.kbd}>Esc</span>
        </div>

        <div className={styles.body} role="listbox" aria-label="Resultados da busca rápida">
          {loading && items.length === 0 ? (
            <div className={styles.empty}>Buscando…</div>
          ) : grouped.length === 0 ? (
            <div className={styles.empty}>Nenhum resultado encontrado.</div>
          ) : (
            grouped.map((g) => (
              <div key={g.label} className={styles.group}>
                <div className={styles.groupTitle}>{g.label}</div>
                {g.entries.map(({ item, index }) => (
                  <button
                    key={item.id}
                    type="button"
                    role="option"
                    aria-selected={index === activeIndex}
                    className={[
                      styles.item,
                      index === activeIndex ? styles.itemActive : "",
                    ]
                      .filter(Boolean)
                      .join(" ")}
                    onMouseEnter={() => setActiveIndex(index)}
                    onClick={item.onSelect}
                  >
                    <span className={styles.itemCopy}>
                      <span className={styles.itemTitle}>{item.title}</span>
                      <span className={styles.itemSub}>{item.subtitle}</span>
                    </span>
                    <Tag tone={item.tone}>{item.badge}</Tag>
                  </button>
                ))}
              </div>
            ))
          )}
        </div>

        <div className={styles.footer}>
          ↑↓ navegar · ↵ abrir · Esc fechar
        </div>
      </div>
    </div>,
    document.body,
  );
}

import { memo } from "react";
import { NavLink } from "react-router-dom";
import { useBackend } from "../app/providers/BackendContext";
import { useUiPrefs } from "../app/providers/UiPrefs";
import { navGroups, shellIcons, shellIconsLight } from "./navigation";
import styles from "./Sidebar.module.css";

/** Barra lateral retrátil Obsidian + Electric Lime (240px ↔ rail 64px abaixo de 900px ou manual). */
export const Sidebar = memo(function Sidebar() {
  const { theme, sidebarCollapsed, isAutoCollapsed, toggleSidebarCollapsed } = useUiPrefs();
  const backend = useBackend();
  const brandIcon = theme === "light" ? shellIconsLight.brandMemory : shellIcons.brandMemory;
  const pendingCount = (backend.overview?.openConflicts ?? 0)
    + (backend.pcAgent?.watcherStatus?.queueLen ?? 0)
    + (backend.switchAgent?.watcherStatus?.queueLen ?? 0);

  return (
    <nav
      className={[styles.sidebar, sidebarCollapsed ? styles.collapsed : ""].filter(Boolean).join(" ")}
      aria-label="Navegação principal"
      data-collapsed={sidebarCollapsed ? "true" : "false"}
    >
      <div className={styles.top}>
        <div className={styles.brand}>
          <div className={styles.brandIdentity}>
            <div className={styles.brandMark}>
              <img src={brandIcon} width={28} height={28} alt="" />
            </div>
            {!sidebarCollapsed ? <p className={styles.brandName}>MemCard</p> : null}
          </div>
          {!isAutoCollapsed ? (
            <button
              type="button"
              className={styles.collapseBtn}
              onClick={toggleSidebarCollapsed}
              aria-label={sidebarCollapsed ? "Expandir barra lateral" : "Recolher barra lateral"}
              title={sidebarCollapsed ? "Expandir barra lateral" : "Recolher barra lateral"}
              aria-expanded={!sidebarCollapsed}
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                {sidebarCollapsed ? (
                  <path d="m13 17 5-5-5-5M6 17l5-5-5-5" />
                ) : (
                  <path d="m11 17-5-5 5-5M18 17l-5-5 5-5" />
                )}
              </svg>
            </button>
          ) : null}
        </div>
        <div className={styles.destinations}>
          {navGroups.map((group, gi) => (
            <div key={gi} className={styles.group}>
              {group.label && !sidebarCollapsed ? (
                <p className={styles.groupLabel}>{group.label}</p>
              ) : null}
              {group.items.map((item) => {
                const badge =
                  item.id === "nav3" && pendingCount > 0
                    ? String(pendingCount)
                    : undefined;
                return (
                  <NavLink
                    key={item.id}
                    to={item.to}
                    title={sidebarCollapsed ? item.label : undefined}
                    aria-label={
                      sidebarCollapsed
                        ? badge
                          ? `${item.label} (${badge})`
                          : item.label
                        : undefined
                    }
                    className={({ isActive }) => `${styles.item} ${isActive ? styles.active : ""}`}
                  >
                    <span
                      className={styles.navIcon}
                      style={{
                        WebkitMaskImage: `url("${item.icon}")`,
                        maskImage: `url("${item.icon}")`,
                      }}
                      aria-hidden="true"
                    />
                    {!sidebarCollapsed ? (
                      <>
                        <span className={styles.itemLabel}>{item.label}</span>
                        {badge ? <span className={styles.badge}>{badge}</span> : null}
                      </>
                    ) : badge ? (
                      <span className={styles.railDot} aria-hidden="true" />
                    ) : null}
                  </NavLink>
                );
              })}
            </div>
          ))}
        </div>
      </div>
    </nav>
  );
});

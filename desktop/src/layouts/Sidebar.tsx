import { memo } from "react";
import { NavLink } from "react-router-dom";
import { useBackend } from "../app/providers/BackendContext";
import { useUiPrefs } from "../app/providers/UiPrefs";
import { navGroups, shellIcons, shellIconsLight } from "./navigation";
import styles from "./Sidebar.module.css";

/** Barra lateral Obsidian + Electric Lime (240px, 4 grupos, contador coral sem caixa). */
export const Sidebar = memo(function Sidebar() {
  const { theme } = useUiPrefs();
  const backend = useBackend();
  const brandIcon = theme === "light" ? shellIconsLight.brandMemory : shellIcons.brandMemory;
  const openConflictsCount = backend.overview?.openConflicts ?? 0;

  return (
    <nav className={styles.sidebar} aria-label="Navegação principal">
      <div className={styles.top}>
        <div className={styles.brand}>
          <div className={styles.brandMark}>
            <img src={brandIcon} width={28} height={28} alt="" />
          </div>
          <p className={styles.brandName}>MemCard</p>
        </div>
        <div className={styles.destinations}>
          {navGroups.map((group, gi) => (
            <div key={gi} className={styles.group}>
              {group.label ? <p className={styles.groupLabel}>{group.label}</p> : null}
              {group.items.map((item) => {
                const badge = backend.isTauri
                  ? item.id === "nav3" && openConflictsCount > 0
                    ? String(openConflictsCount)
                    : undefined
                  : item.badge;
                return (
                  <NavLink
                    key={item.id}
                    to={item.to}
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
                    <span className={styles.itemLabel}>{item.label}</span>
                    {badge ? <span className={styles.badge}>{badge}</span> : null}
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

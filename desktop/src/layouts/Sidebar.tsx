import { NavLink } from "react-router-dom";
import { useUiPrefs } from "../app/providers/UiPrefs";
import { navGroups, shellIcons, shellIconsLight } from "./navigation";
import styles from "./Sidebar.module.css";

export function Sidebar() {
  const { theme, toggleTheme, compact, toggleCompact } = useUiPrefs();
  const brandIcon = theme === "light" ? shellIconsLight.brandMemory : shellIcons.brandMemory;
  const themeIcon = theme === "light" ? shellIconsLight.themeLight : shellIcons.themeDark;

  return (
    <nav className={styles.sidebar} aria-label="Navegação principal">
      <div className={styles.top}>
        <div className={styles.brand}>
          <div className={styles.brandMark}>
            <img src={brandIcon} width={22} height={22} alt="" />
          </div>
          <div className={styles.identity}>
            <p className={styles.brandName}>MemCard Desktop</p>
            <p className={styles.brandSub}>CLIENTE LINUX</p>
          </div>
        </div>
        <div className={styles.destinations}>
          {navGroups.map((group, gi) => (
            <div key={gi} className={styles.group}>
              {group.label ? <p className={styles.groupLabel}>{group.label}</p> : null}
              {group.items.map((item) => (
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
                  {item.badge ? <span className={styles.badge}>{item.badge}</span> : null}
                </NavLink>
              ))}
            </div>
          ))}
        </div>
      </div>
      <div className={styles.footer}>
        <button type="button" className={styles.footerAction} onClick={toggleTheme}>
          <img src={themeIcon} width={16} height={16} alt="" />
          <span>{theme === "dark" ? "Tema escuro" : "Tema claro"}</span>
        </button>
        <p className={styles.version}>{"MEMCARD  /  CLIENTE 1.8.4"}</p>
        <button type="button" className={styles.footerAction} onClick={toggleCompact} aria-pressed={compact}>
          <img src={themeIcon} width={16} height={16} alt="" />
          <span>{compact ? "Janela de 1440 × 900" : "Janela de 1100 × 700"}</span>
        </button>
      </div>
    </nav>
  );
}

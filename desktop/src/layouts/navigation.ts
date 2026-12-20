import brandMemory from "../assets/icons/brand-memory.svg";
import navConnect from "../assets/icons/nav-connect.svg";
import navOverview from "../assets/icons/nav-overview.svg";
import navGames from "../assets/icons/nav-games.svg";
import navConflicts from "../assets/icons/nav-conflicts.svg";
import navPcSync from "../assets/icons/nav-pc-sync.svg";
import navSteamSrm from "../assets/icons/nav-steam-srm.svg";
import navIntegrations from "../assets/icons/nav-integrations.svg";
import navStorage from "../assets/icons/nav-storage.svg";
import navSettings from "../assets/icons/nav-settings.svg";
import themeDark from "../assets/icons/theme-dark.svg";
import statusShield from "../assets/icons/status-shield.svg";
import brandMemoryLight from "../assets/icons/light/brand-memory.svg";
import statusShieldLight from "../assets/icons/light/status-shield.svg";
import themeLight from "../assets/icons/light/theme-light.svg";

export const shellIcons = {
  brandMemory,
  navConnect,
  navOverview,
  navGames,
  navConflicts,
  navPcSync,
  navSteamSrm,
  navIntegrations,
  navStorage,
  navSettings,
  themeDark,
  statusShield,
};

export const shellIconsLight = {
  brandMemory: brandMemoryLight,
  statusShield: statusShieldLight,
  themeLight,
};

export type NavItem = { id: string; label: string; to: string; icon: string; badge?: string };
export type NavGroup = { label?: string; items: NavItem[] };

/** Destinos conforme interações do protótipo (frame 2:75). Contagem de conflitos: 2. */
export const navGroups: NavGroup[] = [
  { items: [{ id: "nav0", label: "Conectar ao MemCard", to: "/connect", icon: navConnect }] },
  {
    label: "CATÁLOGO",
    items: [
      { id: "nav1", label: "Visão geral", to: "/overview", icon: navOverview },
      { id: "nav2", label: "Jogos", to: "/games", icon: navGames },
      { id: "nav3", label: "Conflitos", to: "/conflicts", icon: navConflicts, badge: "2" },
    ],
  },
  {
    label: "INTEGRAÇÕES",
    items: [
      { id: "nav4", label: "PC e sincronização", to: "/pc-sync", icon: navPcSync },
      { id: "nav4b", label: "Switch e JKSV", to: "/switch-sync", icon: navPcSync },
      { id: "nav5", label: "Steam e SRM", to: "/steam-srm", icon: navSteamSrm },
      { id: "nav6", label: "Outras integrações", to: "/integrations", icon: navIntegrations },
    ],
  },
  {
    label: "SISTEMA",
    items: [
      { id: "nav7", label: "Armazenamento e tarefas", to: "/storage", icon: navStorage },
      { id: "nav8", label: "Configurações e segurança", to: "/settings", icon: navSettings },
    ],
  },
];

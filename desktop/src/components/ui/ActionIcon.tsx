export type ActionIconName =
  | "search"
  | "sync"
  | "zap"
  | "unlink"
  | "download"
  | "upload"
  | "user"
  | "folder"
  | "gamepad"
  | "monitor"
  | "refresh"
  | "check"
  | "alert"
  | "plus"
  | "trash"
  | "plug"
  | "layers"
  | "archive"
  | "sparkles"
  | "power"
  | "image"
  | "clock"
  | "more-horizontal"
  | "settings"
  | "grid"
  | "list"
  | "star"
  | "star-filled"
  | "x"
  | "chevron-right"
  | "chevron-down"
  | "info"
  | "check-circle"
  | "shield-check";

type ActionIconProps = {
  name: ActionIconName;
  size?: number;
};

/** Ícones vetoriais inline (sem dependência externa) para botões autoexplicativos. */
export function ActionIcon({ name, size = 14 }: ActionIconProps) {
  const paths = (() => {
    switch (name) {
      case "search":
        return (
          <>
            <circle cx="11" cy="11" r="7" />
            <path d="m20 20-3.5-3.5" />
          </>
        );
      case "sync":
      case "refresh":
        return (
          <>
            <path d="M21 12a9 9 0 0 1-15.4 6.4L3 16" />
            <path d="M3 12a9 9 0 0 1 15.4-6.4L21 8" />
            <path d="M21 3v5h-5" />
            <path d="M3 21v-5h5" />
          </>
        );
      case "zap":
        return <path d="M13 2 4 14h7l-1 8 9-12h-7l1-8z" />;
      case "unlink":
        return (
          <>
            <path d="m18.84 12.25 1.72-1.71a5 5 0 0 0-7.07-7.07l-1.72 1.71" />
            <path d="m5.17 11.75-1.71 1.71a5 5 0 0 0 7.07 7.07l1.71-1.71" />
            <path d="M8 2v3M2 8h3M16 22v-3M22 16h-3" />
          </>
        );
      case "download":
        return (
          <>
            <path d="M12 3v12" />
            <path d="m7 10 5 5 5-5" />
            <path d="M4 20h16" />
          </>
        );
      case "upload":
        return (
          <>
            <path d="M12 15V3" />
            <path d="m7 8 5-5 5 5" />
            <path d="M4 20h16" />
          </>
        );
      case "user":
        return (
          <>
            <circle cx="12" cy="8" r="4" />
            <path d="M5 20a7 7 0 0 1 14 0" />
          </>
        );
      case "folder":
        return (
          <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z" />
        );
      case "gamepad":
        return (
          <>
            <rect x="2" y="6" width="20" height="12" rx="4" />
            <path d="M6 12h4M8 10v4" />
            <circle cx="15.5" cy="11" r="0.8" fill="currentColor" stroke="none" />
            <circle cx="17.5" cy="13" r="0.8" fill="currentColor" stroke="none" />
          </>
        );
      case "monitor":
        return (
          <>
            <rect x="3" y="4" width="18" height="12" rx="2" />
            <path d="M8 20h8M12 16v4" />
          </>
        );
      case "check":
        return <path d="m5 12 4.5 4.5L19 7" />;
      case "alert":
        return (
          <>
            <path d="m12 3 9 16H3L12 3z" />
            <path d="M12 9v4M12 16.5v.5" />
          </>
        );
      case "plus":
        return <path d="M12 5v14M5 12h14" />;
      case "trash":
        return (
          <>
            <path d="M4 7h16" />
            <path d="M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" />
            <path d="M6 7l1 13h10l1-13" />
          </>
        );
      case "plug":
        return (
          <>
            <path d="M9 7v4a3 3 0 0 0 6 0V7" />
            <path d="M10 3v4M14 3v4M12 14v7" />
          </>
        );
      case "layers":
        return (
          <>
            <path d="m12 3 9 5-9 5-9-5 9-5z" />
            <path d="m3 12 9 5 9-5" />
            <path d="m3 16 9 5 9-5" />
          </>
        );
      case "archive":
        return (
          <>
            <rect x="3" y="4" width="18" height="4" rx="1" />
            <path d="M5 8v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8" />
            <path d="M10 12h4" />
          </>
        );
      case "sparkles":
        return (
          <>
            <path d="M12 3l1.8 4.6L18.5 9.5l-4.7 1.9L12 16l-1.8-4.6L5.5 9.5l4.7-1.9L12 3z" />
            <path d="M19 16l.8 2 .2.2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8.8-2z" />
          </>
        );
      case "power":
        return (
          <>
            <path d="M12 3v9" />
            <path d="M6.4 6.6a8 8 0 1 0 11.2 0" />
          </>
        );
      case "image":
        return (
          <>
            <rect x="3" y="5" width="18" height="14" rx="2" />
            <circle cx="8.5" cy="10" r="1.5" />
            <path d="m21 16-5-5L5 19" />
          </>
        );
      case "clock":
        return (
          <>
            <circle cx="12" cy="12" r="9" />
            <path d="M12 7v5l3 2" />
          </>
        );
      case "more-horizontal":
        return (
          <>
            <circle cx="5" cy="12" r="1.5" fill="currentColor" stroke="none" />
            <circle cx="12" cy="12" r="1.5" fill="currentColor" stroke="none" />
            <circle cx="19" cy="12" r="1.5" fill="currentColor" stroke="none" />
          </>
        );
      case "settings":
        return (
          <>
            <circle cx="12" cy="12" r="3" />
            <path d="M12 2.5v2.2M12 19.3v2.2M4.9 4.9l1.6 1.6M17.5 17.5l1.6 1.6M2.5 12h2.2M19.3 12h2.2M4.9 19.1l1.6-1.6M17.5 6.5l1.6-1.6" />
          </>
        );
      case "grid":
        return (
          <>
            <rect x="3" y="3" width="7" height="7" rx="1.5" />
            <rect x="14" y="3" width="7" height="7" rx="1.5" />
            <rect x="3" y="14" width="7" height="7" rx="1.5" />
            <rect x="14" y="14" width="7" height="7" rx="1.5" />
          </>
        );
      case "list":
        return (
          <>
            <circle cx="4.5" cy="6" r="1" fill="currentColor" stroke="none" />
            <path d="M9 6h11" />
            <circle cx="4.5" cy="12" r="1" fill="currentColor" stroke="none" />
            <path d="M9 12h11" />
            <circle cx="4.5" cy="18" r="1" fill="currentColor" stroke="none" />
            <path d="M9 18h11" />
          </>
        );
      case "star":
        return (
          <path d="M12 3.2 14.7 8.7l6.1.9-4.4 4.3 1 6.1L12 17.1 6.6 20l1-6.1-4.4-4.3 6.1-.9L12 3.2Z" />
        );
      case "star-filled":
        return (
          <path
            d="M12 3.2 14.7 8.7l6.1.9-4.4 4.3 1 6.1L12 17.1 6.6 20l1-6.1-4.4-4.3 6.1-.9L12 3.2Z"
            fill="currentColor"
          />
        );
      case "x":
        return <path d="M18 6 6 18M6 6l12 12" />;
      case "chevron-right":
        return <path d="m9 18 6-6-6-6" />;
      case "chevron-down":
        return <path d="m6 9 6 6 6-6" />;
      case "info":
        return (
          <>
            <circle cx="12" cy="12" r="9" />
            <path d="M12 11v5" />
            <circle cx="12" cy="7.7" r="0.8" fill="currentColor" stroke="none" />
          </>
        );
      case "check-circle":
        return (
          <>
            <circle cx="12" cy="12" r="9" />
            <path d="m8.5 12.3 2.4 2.4 4.8-5" />
          </>
        );
      case "shield-check":
        return (
          <>
            <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
            <path d="m9 12 2 2 4-4" />
          </>
        );
    }
  })();

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.85}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      style={{ flexShrink: 0 }}
    >
      {paths}
    </svg>
  );
}

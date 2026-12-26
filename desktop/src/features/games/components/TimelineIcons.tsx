export type TimelineIconName =
  | "pen"
  | "pin"
  | "pin-filled"
  | "download"
  | "trash"
  | "restore"
  | "check"
  | "sync"
  | "upload"
  | "star"
  | "star-filled"
  | "more-horizontal"
  | "image"
  | "banner"
  | "folder"
  | "alert";

/** Ícones vetoriais do frame 7:2 (currentColor, adaptam ao tema escuro e claro). */
export function TimelineIcon({
  name,
  size = 16,
  className,
}: {
  name: TimelineIconName;
  size?: number;
  className?: string;
}) {
  const sw = 1.45;
  const content = (() => {
    switch (name) {
      case "pen":
        return (
          <path
            d="M10.7 2.9a1.4 1.4 0 0 1 2 2L5.3 12.3 2.5 13.2l.9-2.8 7.3-7.5Z"
            stroke="currentColor"
            strokeWidth={sw}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        );
      case "pin":
        return (
          <path
            d="M8 10v4.67M10.67 6V2.67L11.33 2H4.67l.66.67V6c0 1.13-.66 2-2 2.67V10h9.34V8.67c-1.34-.67-2-1.54-2-2.67Z"
            stroke="currentColor"
            strokeWidth={sw}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        );
      case "pin-filled":
        return (
          <>
            <path
              d="M10.67 6V2.67L11.33 2H4.67l.66.67V6c0 1.13-.66 2-2 2.67V10h9.34V8.67c-1.34-.67-2-1.54-2-2.67Z"
              fill="currentColor"
              stroke="currentColor"
              strokeWidth={1.1}
              strokeLinejoin="round"
            />
            <path
              d="M8 10v4.67"
              stroke="currentColor"
              strokeWidth={sw}
              strokeLinecap="round"
            />
          </>
        );
      case "download":
        return (
          <path
            d="M8 2v8M5.33 7.33 8 10l2.67-2.67M2.67 10.67v2.66h10.66v-2.66"
            stroke="currentColor"
            strokeWidth={sw}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        );
      case "trash":
        return (
          <path
            d="M2 4h12M5.33 4V2h5.34v2M12.67 4l-.67 9.33H4L3.33 4M6.67 6.67v4M9.33 6.67v4"
            stroke="currentColor"
            strokeWidth={sw}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        );
      case "restore":
        return (
          <path
            d="M2 7.33A6 6 0 1 1 3.67 11.5M2 7.33V4M2 7.33h3.33M8 4.67V8l2 1.33"
            stroke="currentColor"
            strokeWidth={sw}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        );
      case "check":
        return (
          <path
            d="M2.67 8 6 11.33 13.33 4"
            stroke="currentColor"
            strokeWidth={1.7}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        );
      case "sync":
        return (
          <path
            d="M13.33 4.67V8H10M2.67 11.33V8H6M4 5.33A4.67 4.67 0 0 1 11.73 4l1.6 2M2.67 10l1.6 2A4.67 4.67 0 0 0 12 10.67"
            stroke="currentColor"
            strokeWidth={sw}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        );
      case "upload":
        return (
          <path
            d="M8 10V2M5.33 4.67 8 2l2.67 2.67M2.67 10.67v2.66h10.66v-2.66"
            stroke="currentColor"
            strokeWidth={sw}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        );
      case "star":
        return (
          <path
            d="M8 2.1 9.8 5.8l4.1.6-3 2.9.7 4.1L8 11.4l-3.6 2 .7-4.1-3-2.9 4.1-.6L8 2.1Z"
            stroke="currentColor"
            strokeWidth={sw}
            strokeLinejoin="round"
          />
        );
      case "star-filled":
        return (
          <path
            d="M8 2.1 9.8 5.8l4.1.6-3 2.9.7 4.1L8 11.4l-3.6 2 .7-4.1-3-2.9 4.1-.6L8 2.1Z"
            fill="currentColor"
            stroke="currentColor"
            strokeWidth={1.1}
            strokeLinejoin="round"
          />
        );
      case "more-horizontal":
        return (
          <>
            <circle cx="3.5" cy="8" r="1.2" fill="currentColor" />
            <circle cx="8" cy="8" r="1.2" fill="currentColor" />
            <circle cx="12.5" cy="8" r="1.2" fill="currentColor" />
          </>
        );
      case "image":
        return (
          <>
            <rect x="2.5" y="2.5" width="11" height="11" rx="2" stroke="currentColor" strokeWidth={sw} />
            <circle cx="5.8" cy="5.8" r="1" fill="currentColor" />
            <path
              d="m13.5 10.5-3-3L4 13.5"
              stroke="currentColor"
              strokeWidth={sw}
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </>
        );
      case "banner":
        return (
          <>
            <rect x="1.8" y="4" width="12.4" height="8" rx="1.8" stroke="currentColor" strokeWidth={sw} />
            <path
              d="m12.8 10-2.6-2.6L5.5 12"
              stroke="currentColor"
              strokeWidth={sw}
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </>
        );
      case "folder":
        return (
          <path
            d="M2.2 4.5a1.5 1.5 0 0 1 1.5-1.5h2.6l1.3 1.4h4.7a1.5 1.5 0 0 1 1.5 1.5v5.6a1.5 1.5 0 0 1-1.5 1.5H3.7a1.5 1.5 0 0 1-1.5-1.5V4.5Z"
            stroke="currentColor"
            strokeWidth={sw}
            strokeLinejoin="round"
          />
        );
      case "alert":
        return (
          <>
            <path d="M8 2 14.2 13.2H1.8L8 2Z" stroke="currentColor" strokeWidth={sw} strokeLinejoin="round" />
            <path d="M8 6.2v3.2M8 11.1h.01" stroke="currentColor" strokeWidth={sw} strokeLinecap="round" />
          </>
        );
    }
  })();

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 16 16"
      fill="none"
      aria-hidden="true"
      className={className}
      style={{ flexShrink: 0 }}
    >
      {content}
    </svg>
  );
}

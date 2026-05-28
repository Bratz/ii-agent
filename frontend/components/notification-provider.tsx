"use client";

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type NotifType = "info" | "success" | "warning" | "error" | "agent";

export interface AppNotification {
  id: string;
  type: NotifType;
  title: string;
  message?: string;
  agentName?: string;
  duration?: number; // ms, default 4000
}

export interface NotifContext {
  notify: (n: Omit<AppNotification, "id">) => void;
  dismiss: (id: string) => void;
}

// ---------------------------------------------------------------------------
// Icons (unicode only, no external deps)
// ---------------------------------------------------------------------------

const NOTIF_ICONS: Record<NotifType, string> = {
  info: "\u2139", // i
  success: "\u2713", // check
  warning: "\u26A0", // triangle
  error: "\u2715", // x
  agent: "\uD83E\uDD16", // robot
};

const NOTIF_BORDER_COLORS: Record<NotifType, string> = {
  info: "var(--office-accent, hsl(190,90%,60%))",
  success: "hsl(145, 80%, 55%)",
  warning: "hsl(45, 90%, 55%)",
  error: "hsl(0, 85%, 55%)",
  agent: "var(--office-accent, hsl(190,90%,60%))",
};

// ---------------------------------------------------------------------------
// Context
// ---------------------------------------------------------------------------

const Ctx = createContext<NotifContext | undefined>(undefined);

let idCounter = 0;

export function NotificationProvider({
  children,
}: {
  children: React.ReactNode;
}) {
  const [notifications, setNotifications] = useState<AppNotification[]>([]);

  const notify = useCallback((n: Omit<AppNotification, "id">) => {
    const id = `jn-${++idCounter}-${Date.now()}`;
    setNotifications((prev) => {
      const next = [...prev, { ...n, id }];
      // Keep max 5 visible, trim oldest
      return next.length > 5 ? next.slice(next.length - 5) : next;
    });
  }, []);

  const dismiss = useCallback((id: string) => {
    setNotifications((prev) => prev.filter((n) => n.id !== id));
  }, []);

  const value = useMemo(() => ({ notify, dismiss }), [notify, dismiss]);

  return (
    <Ctx.Provider value={value}>
      {children}
      <NotificationContainer
        notifications={notifications}
        onDismiss={dismiss}
      />
    </Ctx.Provider>
  );
}

export function useNotifications(): NotifContext {
  const ctx = useContext(Ctx);
  if (!ctx) {
    throw new Error(
      "useNotifications must be used within a NotificationProvider",
    );
  }
  return ctx;
}

// ---------------------------------------------------------------------------
// Toast item
// ---------------------------------------------------------------------------

function ToastItem({
  notification,
  onDismiss,
}: {
  notification: AppNotification;
  onDismiss: (id: string) => void;
}) {
  const [visible, setVisible] = useState(false);
  const [exiting, setExiting] = useState(false);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const duration = notification.duration ?? 4000;

  // Enter animation
  useEffect(() => {
    const raf = requestAnimationFrame(() => setVisible(true));
    return () => cancelAnimationFrame(raf);
  }, []);

  // Auto-dismiss
  useEffect(() => {
    timerRef.current = setTimeout(() => {
      setExiting(true);
      setTimeout(() => onDismiss(notification.id), 300);
    }, duration);
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [duration, notification.id, onDismiss]);

  const handleManualDismiss = () => {
    if (timerRef.current) clearTimeout(timerRef.current);
    setExiting(true);
    setTimeout(() => onDismiss(notification.id), 300);
  };

  const borderColor = NOTIF_BORDER_COLORS[notification.type];
  const icon = NOTIF_ICONS[notification.type];

  return (
    <div
      role="alert"
      style={{
        display: "flex",
        alignItems: "flex-start",
        gap: 10,
        padding: "10px 14px",
        minWidth: 260,
        maxWidth: 360,
        background: "rgba(12, 14, 22, 0.88)",
        backdropFilter: "blur(12px)",
        WebkitBackdropFilter: "blur(12px)",
        borderRadius: 8,
        borderLeft: `3px solid ${borderColor}`,
        boxShadow: "0 4px 20px rgba(0,0,0,0.5)",
        transform: visible && !exiting ? "translateX(0)" : "translateX(120%)",
        opacity: visible && !exiting ? 1 : 0,
        transition: "transform 0.3s ease, opacity 0.3s ease",
        cursor: "pointer",
        fontFamily: "'Inter', system-ui, sans-serif",
        color: "#ddd",
        pointerEvents: "auto",
      }}
      onClick={handleManualDismiss}
    >
      {/* Icon */}
      <span
        style={{
          fontSize: 18,
          lineHeight: "22px",
          flexShrink: 0,
          filter:
            notification.type === "agent"
              ? "none"
              : `drop-shadow(0 0 4px ${borderColor})`,
        }}
      >
        {icon}
      </span>

      {/* Content */}
      <div style={{ flex: 1, minWidth: 0 }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 6,
            marginBottom: notification.message ? 2 : 0,
          }}
        >
          <span
            style={{
              fontWeight: 600,
              fontSize: 13,
              color: "#eee",
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
            }}
          >
            {notification.title}
          </span>
          {notification.agentName && (
            <span
              style={{
                fontSize: 10,
                color: borderColor,
                background: `rgba(${borderColor}, 0.1)`,
                padding: "1px 6px",
                borderRadius: 4,
              }}
            >
              {notification.agentName}
            </span>
          )}
        </div>
        {notification.message && (
          <div
            style={{
              fontSize: 11,
              color: "#999",
              lineHeight: "16px",
              overflow: "hidden",
              display: "-webkit-box",
              WebkitLineClamp: 2,
              WebkitBoxOrient: "vertical",
            }}
          >
            {notification.message}
          </div>
        )}
      </div>

      {/* Close hint */}
      <span
        style={{
          fontSize: 12,
          color: "#555",
          lineHeight: "22px",
          flexShrink: 0,
        }}
      >
        {"\u2715"}
      </span>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Container (renders toast stack)
// ---------------------------------------------------------------------------

export function NotificationContainer({
  notifications,
  onDismiss,
}: {
  notifications: AppNotification[];
  onDismiss: (id: string) => void;
}) {
  if (notifications.length === 0) return null;

  return (
    <div
      aria-live="polite"
      style={{
        position: "fixed",
        bottom: 20,
        right: 20,
        zIndex: 9999,
        display: "flex",
        flexDirection: "column",
        gap: 8,
        pointerEvents: "none",
      }}
    >
      {notifications.map((n) => (
        <ToastItem key={n.id} notification={n} onDismiss={onDismiss} />
      ))}
    </div>
  );
}

"use client";

/**
 * DynamicGreeting â€” Personally engaging landing greeting (Claude-style).
 *
 * Behavior:
 *  - Reads first name from localStorage.user_profile (set by profile-modal).
 *  - Time-aware salutation (morning / afternoon / evening / late-night).
 *  - Day-of-week flavor (Monday / Friday get a tweak).
 *  - First-visit detection ("Welcome to chatGBP" with sparkle).
 *  - Rotating subtitle from a banking-themed pool, deterministic per hour
 *    so the same user sees a stable line that refreshes hourly.
 *  - Fade-in stagger via framer-motion.
 *
 * No dependencies beyond what's already in the project.
 */

import { motion, AnimatePresence } from "framer-motion";
import { Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { brandingConfig } from "@/config/branding";
import { useDeviceId } from "@/hooks/use-device-id";

// â”€â”€ Subtitle pool â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
const SUBTITLES = [
  "What can I help you crunch today?",
  "Numbers, narratives, or nudges — your call.",
  "Compliance, customers, or cash flow — pick a thread.",
  "Ready when you are.",
  "Ask me anything about banking operations, customers, or transactions.",
  "What's the first move?",
  "Pull a report, run a check, or just chat — I'm here.",
  "Let's make sense of the numbers.",
  "Surface anomalies, draft a memo, or query the ledger.",
  "Exposure, performance, risk — what's on your desk?",
];

// â”€â”€ Helpers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

function readFirstName(): string {
  if (typeof window === "undefined") return "";
  try {
    const stored = localStorage.getItem("user_profile");
    if (!stored) return "";
    const parsed = JSON.parse(stored);
    const name: string | undefined = parsed?.name;
    if (!name) return "";
    return name.trim().split(/\s+/)[0] || "";
  } catch {
    return "";
  }
}

function isFirstVisit(): boolean {
  if (typeof window === "undefined") return false;
  try {
    const seen = localStorage.getItem("greeting_seen");
    if (!seen) {
      localStorage.setItem("greeting_seen", "1");
      return true;
    }
    return false;
  } catch {
    return false;
  }
}

function buildGreeting(name: string, firstVisit: boolean): string {
  const appName = brandingConfig.appName;
  if (firstVisit) {
    return name ? `Welcome to ${appName}, ${name}` : `Welcome to ${appName}`;
  }

  const now = new Date();
  const hour = now.getHours();
  const day = now.getDay(); // 0=Sun, 1=Mon, ..., 5=Fri, 6=Sat

  const suffix = name ? `, ${name}` : "";

  // Late night
  if (hour >= 22 || hour < 5) {
    const lateLines = [
      `Burning the midnight oil${suffix}?`,
      `Still up${suffix}?`,
      `Late shift${suffix}?`,
    ];
    return lateLines[Math.floor(Math.random() * lateLines.length)];
  }

  // Day-specific (only at reasonable hours)
  if (hour >= 5 && hour < 12) {
    if (day === 1) return `Happy Monday${suffix}`;
    if (day === 5) return `Friday already${suffix}?`;
    if (day === 6 || day === 0) return `Weekend grind${suffix}?`;
    return `Good morning${suffix}`;
  }

  if (hour >= 12 && hour < 17) {
    return `Good afternoon${suffix}`;
  }

  // 17-22
  if (day === 5) return `TGIF${suffix}`;
  return `Good evening${suffix}`;
}

/**
 * Pick a subtitle deterministically per (date + hour) so a user's session
 * shows a stable line that rotates hourly. Avoids flicker on re-render.
 */
function pickSubtitle(): string {
  const now = new Date();
  const seed = now.getFullYear() * 10000 + (now.getMonth() + 1) * 100 + now.getDate() + now.getHours() * 31;
  return SUBTITLES[seed % SUBTITLES.length];
}

// â”€â”€ Component â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

export interface AIPrompt {
  title: string;
  prompt: string;
}

interface DynamicGreetingProps {
  /** Optional office context â€” when present, prompts/subtitle become room-aware. */
  officeSlug?: string;
  officeName?: string;
  officeDescription?: string;
  agentNames?: string[];
  /** Optional single-agent context â€” when set, prompts/subtitle are tailored
   *  to this agent's soul + skills (e.g. Cut-off Concierge â†’ cut-off prompts). */
  agentId?: string;
  /** Callback fired when the AI returns prompt cards. Parent renders them. */
  onPromptsReady?: (prompts: AIPrompt[]) => void;
}

export function DynamicGreeting({
  officeSlug = "",
  officeName = "",
  officeDescription = "",
  agentNames = [],
  agentId = "",
  onPromptsReady,
}: DynamicGreetingProps = {}) {
  // SSR-safe: defer all localStorage / Date / Math.random reads to after mount.
  // The server has no localStorage, no user, and no stable random; computing
  // the greeting in render causes hydration mismatch ("Weekend grind?" on the
  // server vs "Weekend grind, Subrato?" on the client). Render an invisible
  // placeholder during SSR / first paint, then populate via effect.
  const [computed, setComputed] = useState<{
    greeting: string;
    subtitle: string;
    firstVisit: boolean;
  } | null>(null);

  useEffect(() => {
    const firstVisit = isFirstVisit();
    const name = readFirstName();
    setComputed({
      greeting: buildGreeting(name, firstVisit),
      subtitle: pickSubtitle(),
      firstVisit,
    });
  }, []);

  // AI-generated greeting + subtitle + hint. Fetched async; if any field
  // comes back non-empty, we replace the template version with the AI one
  // (per-field fallback, so a partial response degrades gracefully).
  // Backend caches per (device_id, hour) â†’ cost negligible (~$0.001/user/hour).
  const { deviceId } = useDeviceId();
  const [ai, setAi] = useState<{ greeting?: string; subtitle?: string; hint?: string }>({});

  useEffect(() => {
    if (!deviceId) return;
    let cancelled = false;
    const controller = new AbortController();
    const t = setTimeout(() => controller.abort(), 5000);

    const params = new URLSearchParams({ device_id: deviceId });
    if (officeSlug) params.set("office_slug", officeSlug);
    if (officeName) params.set("office_name", officeName);
    if (officeDescription) params.set("office_description", officeDescription);
    if (agentNames.length) params.set("agent_names", agentNames.join(","));
    if (agentId) params.set("agent_id", agentId);

    fetch(`${API_URL}/api/greeting?${params.toString()}`, {
      signal: controller.signal,
    })
      .then((r) => (r.ok ? r.json() : {}))
      .then((data: { greeting?: string; subtitle?: string; hint?: string; prompts?: AIPrompt[] }) => {
        if (cancelled) return;
        setAi({
          greeting: (data?.greeting || "").trim(),
          subtitle: (data?.subtitle || "").trim(),
          hint: (data?.hint || "").trim(),
        });
        if (Array.isArray(data?.prompts) && data.prompts.length > 0 && onPromptsReady) {
          onPromptsReady(data.prompts);
        }
      })
      .catch(() => {
        /* network error or abort â€” silently keep template-only greeting */
      })
      .finally(() => clearTimeout(t));

    return () => {
      cancelled = true;
      controller.abort();
      clearTimeout(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deviceId, officeSlug, officeName, officeDescription, agentNames.join(","), agentId]);

  // SSR / pre-mount: render a height-reserving placeholder so layout doesn't
  // jump when the real greeting arrives a tick later.
  if (!computed) {
    return (
      <div className="text-center mb-8" aria-hidden>
        <h2 className="text-2xl font-semibold text-foreground mb-2 opacity-0">
          &nbsp;
        </h2>
        <p className="text-muted-foreground opacity-0">&nbsp;</p>
      </div>
    );
  }

  // Per-field merge: AI wins if non-empty, template fills the rest.
  const greeting = ai.greeting || computed.greeting;
  const subtitle = ai.subtitle || computed.subtitle;
  const hint = ai.hint || "";
  const { firstVisit } = computed;

  return (
    <div className="text-center mb-8">
      <motion.h2
        // Re-trigger fade when AI replaces template by keying on text.
        key={greeting}
        initial={{ opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.45, ease: "easeOut" }}
        className="text-2xl font-semibold text-foreground mb-2 flex items-center justify-center gap-2"
      >
        {firstVisit && (
          <motion.span
            initial={{ scale: 0, rotate: -45 }}
            animate={{ scale: 1, rotate: 0 }}
            transition={{ delay: 0.3, type: "spring", stiffness: 300 }}
          >
            <Sparkles className="size-5 text-warn" />
          </motion.span>
        )}
        <span>{greeting}</span>
      </motion.h2>
      <motion.p
        key={subtitle}
        initial={{ opacity: 0, y: 6 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.4, ease: "easeOut", delay: 0.25 }}
        className="text-muted-foreground"
      >
        {subtitle}
      </motion.p>
      <AnimatePresence>
        {hint && (
          <motion.p
            key="ai-hint"
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.45, ease: "easeOut" }}
            className="text-sm text-muted-foreground/80 mt-3 italic max-w-xl mx-auto"
          >
            {hint}
          </motion.p>
        )}
      </AnimatePresence>
    </div>
  );
}

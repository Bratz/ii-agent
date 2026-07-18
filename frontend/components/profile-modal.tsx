"use client";

/**
 * ProfileModal — USER.md management panel.
 *
 * Slide-in panel for editing user profile info that gets injected
 * into every agent's system prompt via bootstrap_user_md.
 */

import { useState, useEffect, useMemo } from "react";
import { X, User, Save, Globe, MessageSquare, StickyNote, Shield } from "lucide-react";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Textarea } from "./ui/textarea";
import { Label } from "./ui/label";
import { useDeviceId } from "@/hooks/use-device-id";
import { toast } from "sonner";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

interface ProfileModalProps {
  isOpen: boolean;
  onClose: () => void;
}

interface ProfileData {
  name: string;
  callMe: string;
  timezone: string;
  preferences: string;
  notes: string;
}

const DEFAULT_PROFILE: ProfileData = {
  name: "",
  callMe: "",
  timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
  preferences: "",
  notes: "",
};

// Generate USER.md markdown from profile fields
function generateUserMd(profile: ProfileData): string {
  const lines: string[] = ["# About Me", ""];
  if (profile.name) lines.push(`- **Name:** ${profile.name}`);
  if (profile.callMe) lines.push(`- **Call me:** ${profile.callMe}`);
  if (profile.timezone) lines.push(`- **Timezone:** ${profile.timezone}`);

  if (profile.preferences) {
    lines.push("", "## Preferences", "", profile.preferences);
  }
  if (profile.notes) {
    lines.push("", "## Notes", "", profile.notes);
  }
  return lines.join("\n");
}

// Common timezones (subset for quick selection)
const COMMON_TIMEZONES = [
  "UTC",
  "America/New_York",
  "America/Chicago",
  "America/Denver",
  "America/Los_Angeles",
  "America/Sao_Paulo",
  "Europe/London",
  "Europe/Paris",
  "Europe/Berlin",
  "Asia/Dubai",
  "Asia/Kolkata",
  "Asia/Shanghai",
  "Asia/Tokyo",
  "Asia/Singapore",
  "Australia/Sydney",
  "Pacific/Auckland",
];

// Get all timezones — use Intl API if available, fallback to common list
function getAllTimezones(): string[] {
  try {
    // @ts-ignore — supportedValuesOf may not be in all TS definitions
    return Intl.supportedValuesOf("timeZone");
  } catch {
    return COMMON_TIMEZONES;
  }
}

export function ProfileModal({ isOpen, onClose }: ProfileModalProps) {
  const { deviceId } = useDeviceId();
  const [profile, setProfile] = useState<ProfileData>(DEFAULT_PROFILE);
  const [soulText, setSoulText] = useState("");
  const [isSaving, setIsSaving] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const timezones = useMemo(() => getAllTimezones(), []);

  // Load profile from API on mount (falls back to localStorage)
  useEffect(() => {
    if (!isOpen) return;
    let cancelled = false;
    async function load() {
      setIsLoading(true);
      try {
        if (deviceId) {
          const res = await fetch(`${API_URL}/api/profile?device_id=${encodeURIComponent(deviceId)}`);
          if (res.ok) {
            const data = await res.json();
            if (!cancelled && data.profile?.profile_data) {
              setProfile({ ...DEFAULT_PROFILE, ...data.profile.profile_data });
              if (data.profile?.soul_text) {
                setSoulText(data.profile.soul_text);
              }
              setIsLoading(false);
              return;
            }
          }
        }
        // Fallback to localStorage (offline or first time)
        const stored = localStorage.getItem("user_profile");
        if (!cancelled && stored) {
          setProfile({ ...DEFAULT_PROFILE, ...JSON.parse(stored) });
        }
      } catch {
        // ignore
      } finally {
        if (!cancelled) setIsLoading(false);
      }
    }
    load();
    return () => { cancelled = true; };
  }, [isOpen, deviceId]);

  const handleSave = async () => {
    setIsSaving(true);
    try {
      const userMd = generateUserMd(profile);

      // Save to API (single upsert — no agent loop needed)
      if (deviceId) {
        const res = await fetch(`${API_URL}/api/profile`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            device_id: deviceId,
            user_md: userMd,
            profile_data: profile,
            soul_text: soulText,
          }),
        });
        if (res.ok) {
          toast.success("Profile saved — all agents will use it on next chat");
        } else {
          throw new Error("API save failed");
        }
      }

      // Also cache in localStorage (offline backup)
      localStorage.setItem("user_profile", JSON.stringify(profile));

      onClose();
    } catch (e) {
      toast.error("Failed to save profile");
    } finally {
      setIsSaving(false);
    }
  };

  if (!isOpen) return null;

  return (
    <>
      {/* Backdrop */}
      <div
        className="fixed inset-0 bg-black/40 z-[55]"
        onClick={onClose}
      />

      {/* Top edge mask — denser opacity strip over the header area so the
          app's top-bar controls (Traditional/Agentic toggle, settings)
          don't bleed through the panel chrome. Sibling to the panel,
          z-index just above (61 vs 60), pointer-events-none so the close
          button below stays clickable. */}
      <div
        // eslint-disable-next-line no-restricted-syntax -- edge mask, not a decorative gradient on chrome
        className="fixed top-0 right-0 w-full max-w-2xl h-20 z-[61] bg-gradient-to-b from-background/60 to-transparent pointer-events-none"
      />

      {/* Bottom edge mask — denser opacity above the chat input bar that
          lives behind the panel; reduces audio/send button bleed-through. */}
      <div
        // eslint-disable-next-line no-restricted-syntax -- edge mask, not a decorative gradient on chrome
        className="fixed bottom-0 right-0 w-full max-w-2xl h-32 z-[61] bg-gradient-to-t from-background/60 to-transparent pointer-events-none"
      />

      {/* Panel */}
      <div
        className="fixed right-0 top-0 h-full w-full max-w-2xl z-[60] overflow-y-auto surface-floating border-l border-border"
        style={{ animation: "slideInFromRight 0.3s ease-out" }}
      >
        <div className="p-6">
          {/* Header */}
          <div className="flex items-center justify-between mb-6">
            <div className="flex items-center gap-2">
              <User className="size-5 text-foreground" />
              <h2 className="text-xl font-semibold text-foreground">Profile</h2>
            </div>
            <Button
              variant="ghost"
              size="icon"
              onClick={onClose}
              className="rounded-full hover:bg-muted/50"
            >
              <X className="size-4" />
            </Button>
          </div>

          <p className="text-sm text-muted-foreground mb-6">
            This information is shared with all your agents so they can personalize responses.
          </p>

          {/* Form */}
          <div className="space-y-5">
            {/* Name */}
            <div className="space-y-2">
              <Label htmlFor="profile-name" className="flex items-center gap-1.5 text-sm font-medium">
                <User className="size-3.5 text-muted-foreground" />
                Name
              </Label>
              <Input
                id="profile-name"
                placeholder="Your full name"
                value={profile.name}
                onChange={(e) => setProfile({ ...profile, name: e.target.value })}
                className="bg-muted/60 border-border"
              />
            </div>

            {/* Call me */}
            <div className="space-y-2">
              <Label htmlFor="profile-callme" className="flex items-center gap-1.5 text-sm font-medium">
                <MessageSquare className="size-3.5 text-muted-foreground" />
                Call me
              </Label>
              <Input
                id="profile-callme"
                placeholder="Preferred name or nickname"
                value={profile.callMe}
                onChange={(e) => setProfile({ ...profile, callMe: e.target.value })}
                className="bg-muted/60 border-border"
              />
            </div>

            {/* Timezone */}
            <div className="space-y-2">
              <Label htmlFor="profile-tz" className="flex items-center gap-1.5 text-sm font-medium">
                <Globe className="size-3.5 text-muted-foreground" />
                Timezone
              </Label>
              <select
                id="profile-tz"
                value={profile.timezone}
                onChange={(e) => setProfile({ ...profile, timezone: e.target.value })}
                className="w-full h-10 px-3 rounded bg-muted/60 border border-border text-foreground text-sm focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none"
              >
                {timezones.map((tz) => (
                  <option key={tz} value={tz}>
                    {tz.replace(/_/g, " ")}
                  </option>
                ))}
              </select>
            </div>

            {/* Preferences */}
            <div className="space-y-2">
              <Label htmlFor="profile-prefs" className="flex items-center gap-1.5 text-sm font-medium">
                <StickyNote className="size-3.5 text-muted-foreground" />
                Preferences
              </Label>
              <Textarea
                id="profile-prefs"
                placeholder="Communication style, dos and don'ts, formatting preferences..."
                value={profile.preferences}
                onChange={(e) => setProfile({ ...profile, preferences: e.target.value })}
                className="bg-muted/60 border-border min-h-[80px] resize-y"
                rows={3}
              />
            </div>

            {/* Notes */}
            <div className="space-y-2">
              <Label htmlFor="profile-notes" className="flex items-center gap-1.5 text-sm font-medium">
                <StickyNote className="size-3.5 text-muted-foreground" />
                Notes
              </Label>
              <Textarea
                id="profile-notes"
                placeholder="Projects you're working on, interests, context the agent should know..."
                value={profile.notes}
                onChange={(e) => setProfile({ ...profile, notes: e.target.value })}
                className="bg-muted/60 border-border min-h-[100px] resize-y"
                rows={4}
              />
            </div>

            {/* SOUL.md — Workspace personality */}
            <div className="space-y-2">
              <Label htmlFor="profile-soul" className="flex items-center gap-1.5 text-sm font-medium">
                <Shield className="size-3.5 text-muted-foreground" />
                SOUL.md — Agent Personality
              </Label>
              <p className="text-xs text-muted-foreground">
                Defines tone and personality for all your agents. Skills override this for operational behavior.
              </p>
              <Textarea
                id="profile-soul"
                placeholder="You are a no-nonsense engineer. You report findings clearly as OK / WARN / CRITICAL. You confirm before destructive actions."
                value={soulText}
                onChange={(e) => setSoulText(e.target.value)}
                className="bg-muted/60 border-border min-h-[100px] resize-y font-mono text-xs"
                rows={4}
              />
            </div>

            {/* Preview */}
            <div className="space-y-2">
              <Label className="text-xs text-muted-foreground uppercase tracking-wider">
                Generated USER.md preview
              </Label>
              <pre className="text-xs text-muted-foreground bg-muted/30 border border-border rounded p-3 max-h-[120px] overflow-y-auto whitespace-pre-wrap font-mono">
                {generateUserMd(profile) || "(empty)"}
              </pre>
            </div>
          </div>

          {/* Footer */}
          <div className="flex items-center gap-3 mt-6 pt-4 border-t border-border">
            <Button
              variant="ghost"
              onClick={onClose}
              className="flex-1"
            >
              Cancel
            </Button>
            <Button
              onClick={handleSave}
              disabled={isSaving}
              className="flex-1 gap-2"
            >
              <Save className="size-4" />
              {isSaving ? "Saving..." : "Save Profile"}
            </Button>
          </div>
        </div>
      </div>
    </>
  );
}

"use client";

import {
  useState,
  useEffect,
  useRef,
  useCallback,
  forwardRef,
  useImperativeHandle,
} from "react";
import { Volume2, VolumeX } from "lucide-react";

/* ── Public handle exposed via ref ── */
export interface TTSHandle {
  speak: (text: string) => void;
  cancel: () => void;
}

interface TTSToggleProps {
  enabled: boolean;
  onToggle: (enabled: boolean) => void;
  /** Optional callback that receives the speak function after mount */
  onReady?: (speak: (text: string) => void) => void;
}

/* ── Component ── */
const TTSToggle = forwardRef<TTSHandle, TTSToggleProps>(function TTSToggle(
  { enabled, onToggle, onReady },
  ref
) {
  const [speaking, setSpeaking] = useState(false);
  const voiceRef = useRef<SpeechSynthesisVoice | null>(null);
  const synthRef = useRef<SpeechSynthesis | null>(null);

  /* Initialise synthesis + pick a voice */
  useEffect(() => {
    if (typeof window === "undefined" || !window.speechSynthesis) return;
    synthRef.current = window.speechSynthesis;

    const pickVoice = () => {
      const voices = synthRef.current?.getVoices() ?? [];
      // Prefer a female English voice
      const preferred = voices.find(
        (v) =>
          v.lang.startsWith("en") &&
          /female|samantha|zira|karen|victoria|fiona/i.test(v.name)
      );
      const englishFallback = voices.find((v) => v.lang.startsWith("en"));
      voiceRef.current = preferred ?? englishFallback ?? voices[0] ?? null;
    };

    pickVoice();
    // Voices may load asynchronously in some browsers
    synthRef.current.addEventListener("voiceschanged", pickVoice);
    return () => {
      synthRef.current?.removeEventListener("voiceschanged", pickVoice);
    };
  }, []);

  /* Speak function */
  const speak = useCallback(
    (text: string) => {
      if (!enabled || !synthRef.current) return;
      synthRef.current.cancel(); // stop anything in flight

      const utterance = new SpeechSynthesisUtterance(text);
      if (voiceRef.current) utterance.voice = voiceRef.current;
      utterance.rate = 1.1;
      utterance.pitch = 1.0;

      utterance.onstart = () => setSpeaking(true);
      utterance.onend = () => setSpeaking(false);
      utterance.onerror = () => setSpeaking(false);

      synthRef.current.speak(utterance);
    },
    [enabled]
  );

  const cancel = useCallback(() => {
    synthRef.current?.cancel();
    setSpeaking(false);
  }, []);

  /* Expose via ref */
  useImperativeHandle(ref, () => ({ speak, cancel }), [speak, cancel]);

  /* Notify parent via callback */
  useEffect(() => {
    onReady?.(speak);
  }, [speak, onReady]);

  /* Cancel speech when disabled */
  useEffect(() => {
    if (!enabled) cancel();
  }, [enabled, cancel]);

  /* ── Render ── */
  const Icon = enabled ? Volume2 : VolumeX;

  return (
    <>
      <style dangerouslySetInnerHTML={{ __html: `@keyframes tts-pulse{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.55;transform:scale(1.18)}}` }} />
      <button
        type="button"
        onClick={() => onToggle(!enabled)}
        aria-label={enabled ? "Disable text-to-speech" : "Enable text-to-speech"}
        className="relative inline-flex items-center justify-center w-9 h-9 rounded-lg transition-colors duration-200 hover:bg-slate-700/60 active:bg-slate-600/50"
        style={{
          background: enabled ? "rgba(59, 130, 246, 0.15)" : "transparent",
          border: `1px solid ${enabled ? "rgba(96, 165, 250, 0.30)" : "rgba(148, 163, 184, 0.15)"}`,
        }}
      >
        <Icon
          size={18}
          className={`transition-colors duration-200 ${enabled ? "text-primary" : "text-slate-500"}`}
          style={speaking ? { animation: "tts-pulse 1s ease-in-out infinite" } : undefined}
        />
      </button>
    </>
  );
});

export default TTSToggle;

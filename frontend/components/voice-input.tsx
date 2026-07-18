"use client";

import React, { useState, useRef, useEffect, useCallback } from "react";

// Minimal Web Speech API typings — SpeechRecognition is not in lib.dom
interface SpeechRecognition {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onstart: (() => void) | null;
  onresult: ((event: SpeechRecognitionEvent) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEvent) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

interface SpeechRecognitionEvent {
  results: SpeechRecognitionResultList;
}

interface SpeechRecognitionErrorEvent {
  error: string;
}

interface VoiceInputProps {
  onTranscript: (text: string) => void;
  disabled?: boolean;
  accentColor?: string;
}

type VoiceState = "idle" | "listening" | "processing";

const SILENCE_TIMEOUT_MS = 10000;

function hasSpeechSupport(): boolean {
  if (typeof window === "undefined") return false;
  return !!(
    (window as any).SpeechRecognition ||
    (window as any).webkitSpeechRecognition
  );
}

function createRecognition(): SpeechRecognition | null {
  if (typeof window === "undefined") return null;
  const SR =
    (window as any).SpeechRecognition ||
    (window as any).webkitSpeechRecognition;
  if (!SR) return null;
  return new SR() as SpeechRecognition;
}

export default function VoiceInput({
  onTranscript,
  disabled = false,
  accentColor = "#4ade80",
}: VoiceInputProps) {
  const [state, setState] = useState<VoiceState>("idle");
  const [supported, setSupported] = useState(true);
  const recognitionRef = useRef<SpeechRecognition | null>(null);
  const silenceTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const transcriptRef = useRef("");

  useEffect(() => {
    setSupported(hasSpeechSupport());
  }, []);

  const clearSilenceTimer = useCallback(() => {
    if (silenceTimerRef.current) {
      clearTimeout(silenceTimerRef.current);
      silenceTimerRef.current = null;
    }
  }, []);

  const resetSilenceTimer = useCallback(() => {
    clearSilenceTimer();
    silenceTimerRef.current = setTimeout(() => {
      if (recognitionRef.current) {
        recognitionRef.current.stop();
      }
    }, SILENCE_TIMEOUT_MS);
  }, [clearSilenceTimer]);

  const stopListening = useCallback(() => {
    clearSilenceTimer();
    if (recognitionRef.current) {
      recognitionRef.current.stop();
    }
  }, [clearSilenceTimer]);

  const startListening = useCallback(() => {
    const recognition = createRecognition();
    if (!recognition) return;

    recognitionRef.current = recognition;
    transcriptRef.current = "";

    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = "en-US";

    recognition.onstart = () => {
      setState("listening");
      resetSilenceTimer();
    };

    recognition.onresult = (event: SpeechRecognitionEvent) => {
      resetSilenceTimer();
      let finalTranscript = "";
      for (let i = 0; i < event.results.length; i++) {
        if (event.results[i].isFinal) {
          finalTranscript += event.results[i][0].transcript;
        }
      }
      if (finalTranscript) {
        transcriptRef.current = finalTranscript;
      }
    };

    recognition.onerror = (event: SpeechRecognitionErrorEvent) => {
      clearSilenceTimer();
      setState("idle");
      recognitionRef.current = null;
    };

    recognition.onend = () => {
      clearSilenceTimer();
      const transcript = transcriptRef.current.trim();
      if (transcript) {
        setState("processing");
        // Brief processing state then deliver
        setTimeout(() => {
          onTranscript(transcript);
          setState("idle");
        }, 300);
      } else {
        setState("idle");
      }
      recognitionRef.current = null;
    };

    try {
      recognition.start();
    } catch {
      setState("idle");
    }
  }, [onTranscript, resetSilenceTimer, clearSilenceTimer]);

  const handleClick = useCallback(() => {
    if (state === "listening") {
      stopListening();
    } else if (state === "idle") {
      startListening();
    }
  }, [state, startListening, stopListening]);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      clearSilenceTimer();
      if (recognitionRef.current) {
        recognitionRef.current.abort();
      }
    };
  }, [clearSilenceTimer]);

  const isDisabled = disabled || !supported;
  const isListening = state === "listening";
  const isProcessing = state === "processing";

  // Inline keyframes via style tag
  const animationStyles = `
    @keyframes voice-pulse-ring {
      0% { transform: scale(1); opacity: 0.6; }
      100% { transform: scale(2.2); opacity: 0; }
    }
    @keyframes voice-spin {
      0% { transform: rotate(0deg); }
      100% { transform: rotate(360deg); }
    }
  `;

  return (
    <div
      style={{
        position: "relative",
        display: "inline-flex",
        flexDirection: "column",
        alignItems: "center",
        gap: "6px",
      }}
    >
      <style dangerouslySetInnerHTML={{ __html: animationStyles }} />

      {/* Concentric pulse rings when listening */}
      {isListening && (
        <>
          {[0, 1, 2].map((i) => (
            <span
              key={i}
              style={{
                position: "absolute",
                top: "50%",
                left: "50%",
                width: "40px",
                height: "40px",
                marginTop: "-20px",
                marginLeft: "-20px",
                borderRadius: "50%",
                border: `2px solid ${accentColor}`,
                pointerEvents: "none",
                animation: `voice-pulse-ring 2s ease-out ${i * 0.5}s infinite`,
              }}
            />
          ))}
        </>
      )}

      {/* Main button */}
      <button
        type="button"
        role="button"
        aria-label={
          !supported
            ? "Voice not supported"
            : isListening
              ? "Stop listening"
              : "Start voice input"
        }
        title={!supported ? "Voice not supported" : undefined}
        disabled={isDisabled}
        onClick={handleClick}
        style={{
          position: "relative",
          width: "40px",
          height: "40px",
          borderRadius: "50%",
          border: "none",
          cursor: isDisabled ? "not-allowed" : "pointer",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          backgroundColor: isListening
            ? accentColor
            : isProcessing
              ? "rgba(255,255,255,0.15)"
              : "rgba(255,255,255,0.08)",
          boxShadow: isListening
            ? `0 0 16px ${accentColor}66, 0 0 4px ${accentColor}44`
            : "none",
          transition: "background-color 0.2s, box-shadow 0.2s",
          opacity: isDisabled ? 0.35 : 1,
          zIndex: 1,
        }}
      >
        {isProcessing ? (
          /* Spinner */
          <svg
            width="18"
            height="18"
            viewBox="0 0 18 18"
            fill="none"
            style={{
              animation: "voice-spin 0.8s linear infinite",
            }}
          >
            <circle
              cx="9"
              cy="9"
              r="7"
              stroke={accentColor}
              strokeWidth="2"
              strokeDasharray="30 14"
              strokeLinecap="round"
            />
          </svg>
        ) : (
          /* Microphone SVG icon */
          <svg
            width="18"
            height="18"
            viewBox="0 0 24 24"
            fill="none"
            stroke={isListening ? "#000" : "rgba(255,255,255,0.5)"}
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <rect x="9" y="1" width="6" height="12" rx="3" />
            <path d="M19 10v1a7 7 0 0 1-14 0v-1" />
            <line x1="12" y1="18" x2="12" y2="23" />
            <line x1="8" y1="23" x2="16" y2="23" />
          </svg>
        )}
      </button>

      {/* Listening label */}
      {isListening && (
        <span
          style={{
            fontSize: "10px",
            fontFamily: "monospace",
            color: accentColor,
            letterSpacing: "0.05em",
            textTransform: "uppercase",
            opacity: 0.9,
            whiteSpace: "nowrap",
          }}
        >
          Listening...
        </span>
      )}
    </div>
  );
}

"use client";

/**
 * ThoughtStream — React port of openclaw-jarvis-ui/src/components/thought-stream.js
 *
 * Animated typewriter console at the bottom of the screen showing
 * simulated agent thought process. Lines type out character by character,
 * scroll upward with a gradient mask, and fade away naturally.
 */

import React, { useEffect, useRef, useCallback } from "react";

/* ------------------------------------------------------------------ */
/*  Types                                                              */
/* ------------------------------------------------------------------ */

interface ThoughtStreamProps {
  /** When true, the stream is visible and running */
  active?: boolean;
  /** Optional custom thought lines (defaults to built-in set) */
  thoughts?: string[];
}

/* ------------------------------------------------------------------ */
/*  Default thoughts — mix of technical + agent reasoning              */
/* ------------------------------------------------------------------ */

const DEFAULT_THOUGHTS = [
  "PARSING CONTEXT WINDOW: 128K TOKENS LOADED",
  "Analyzing user intent... determining best response strategy",
  "EVALUATING RESPONSE CANDIDATES...",
  "Checking SOUL.md personality consistency...",
  "AUDIO FREQUENCY ANALYSIS: PEAK AT 440HZ",
  "Cross-referencing long-term memory with short-term context",
  "GSAP.TIMELINE({SMOOTHNESS: 0.85})",
  "Reasoning chain: premise → analysis → conclusion → verification",
  "SCANNING SKILL REGISTRY: 6 MODULES ACTIVE",
  "Semantic understanding... confidence 0.94",
  "THREE.VECTOR3 → ANOMALY.POSITION.UPDATE()",
  "Sentiment analysis: positive 0.7 / neutral 0.2 / negative 0.1",
  "HEARTBEAT.CHECK() — ALL SYSTEMS NOMINAL",
  "Organizing response structure... estimated 3 paragraphs",
  "CONTEXT.RELEVANCE.SCORE = 0.89",
  "Reviewing last 5 exchanges for coherence",
  "MODEL.INFERENCE({TEMP: 0.7, TOP_P: 0.95})",
  "Judgment: this question requires a technical answer",
  "LOADING AGENT.JSON — CONFIG PASSED",
  "Searching for optimal expression...",
  "NEURAL.PATHWAY(\"CREATIVE_REASONING\")",
  "Cross-validation: memory × context × instructions",
  "OPTIMIZER.RUN({BEAM_SEARCH, WIDTH: 4})",
  "This thought is interesting... expanding further",
  "SYSTEM.COHERENCE.CHECK — PASSED ✓",
  "Balancing efficiency vs completeness trade-off...",
  "TOKEN.BUDGET.REMAINING: 45,231",
  "Observed new pattern... logging to long-term memory",
  "ATTENTION.LAYER[32].REDISTRIBUTING...",
  "Memory search... memory/2026-03-27.md",
];

/* ------------------------------------------------------------------ */
/*  Component                                                          */
/* ------------------------------------------------------------------ */

export default function ThoughtStream({
  active = true,
  thoughts = DEFAULT_THOUGHTS,
}: ThoughtStreamProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const textAreaRef = useRef<HTMLDivElement>(null);
  const lineIndexRef = useRef(0);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const typeTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const currentLineRef = useRef<{
    el: HTMLDivElement;
    text: string;
    charIdx: number;
  } | null>(null);

  // Start a new line — exact port of original startNewLine()
  const startNewLine = useCallback(() => {
    const textArea = textAreaRef.current;
    if (!textArea) return;

    const text = thoughts[lineIndexRef.current % thoughts.length];
    lineIndexRef.current++;

    const line = document.createElement("div");
    line.style.cssText = `
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 12px;
      letter-spacing: 0.5px;
      line-height: 1.8;
      color: rgba(74, 222, 128, 0.4);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      text-align: center;
    `;
    line.textContent = "";
    textArea.appendChild(line);

    // Limit to 12 visible lines — remove oldest from top
    while (textArea.children.length > 12) {
      textArea.removeChild(textArea.firstChild!);
    }

    // Character-by-character typewriter at 40ms
    currentLineRef.current = { el: line, text, charIdx: 0 };
    if (typeTimerRef.current) clearInterval(typeTimerRef.current);
    typeTimerRef.current = setInterval(() => {
      const cl = currentLineRef.current;
      if (!cl) return;
      if (cl.charIdx < cl.text.length) {
        cl.el.textContent = cl.text.substring(0, cl.charIdx + 1);
        cl.charIdx++;
      } else {
        if (typeTimerRef.current) clearInterval(typeTimerRef.current);
        typeTimerRef.current = null;
        currentLineRef.current = null;
      }
    }, 40);
  }, [thoughts]);

  // Start/stop on active toggle
  useEffect(() => {
    if (active) {
      // Delay start by 4s (matching original)
      const startTimeout = setTimeout(() => {
        startNewLine();
        intervalRef.current = setInterval(startNewLine, 3500);
      }, 4000);

      return () => {
        clearTimeout(startTimeout);
        if (intervalRef.current) clearInterval(intervalRef.current);
        if (typeTimerRef.current) clearInterval(typeTimerRef.current);
      };
    } else {
      // Stop everything
      if (intervalRef.current) clearInterval(intervalRef.current);
      if (typeTimerRef.current) clearInterval(typeTimerRef.current);
      intervalRef.current = null;
      typeTimerRef.current = null;
      currentLineRef.current = null;
    }
  }, [active, startNewLine]);

  if (!active) return null;

  return (
    <div
      ref={containerRef}
      style={{
        position: "fixed",
        bottom: 30,
        left: "50%",
        transform: "translateX(-50%)",
        width: "45%",
        maxWidth: 600,
        height: 250,
        pointerEvents: "none",
        zIndex: 2,
        overflow: "hidden",
        WebkitMaskImage:
          "linear-gradient(to bottom, transparent 0%, rgba(0,0,0,0.3) 30%, rgba(0,0,0,0.8) 70%, rgba(0,0,0,1) 100%)",
        maskImage:
          "linear-gradient(to bottom, transparent 0%, rgba(0,0,0,0.3) 30%, rgba(0,0,0,0.8) 70%, rgba(0,0,0,1) 100%)",
      }}
    >
      <div
        ref={textAreaRef}
        style={{
          position: "absolute",
          bottom: 0,
          left: 0,
          width: "100%",
          display: "flex",
          flexDirection: "column",
          gap: 6,
          padding: "0 10px",
        }}
      />
    </div>
  );
}

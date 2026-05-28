"use client";

import React, { useCallback, useState } from "react";
import { useOfficeTheme, type OfficeTheme } from "./office-theme-provider";

export interface WorkbenchControlsProps {
  onOrbSettingsChange?: (settings: {
    distortion: number;
    speed: number;
    particles: number;
  }) => void;
  onAudioSettingsChange?: (settings: {
    sensitivity: number;
    reactivity: number;
  }) => void;
  onPowerSaveToggle?: (enabled: boolean) => void;
}

const THEME_SWATCHES: { key: OfficeTheme; label: string; color: string }[] = [
  { key: "cyan", label: "Cyan", color: "hsl(190, 90%, 60%)" },
  { key: "green", label: "Green", color: "hsl(145, 80%, 55%)" },
  { key: "red", label: "Red", color: "hsl(0, 85%, 55%)" },
  { key: "purple", label: "Purple", color: "hsl(270, 80%, 60%)" },
  { key: "gold", label: "Gold", color: "hsl(45, 90%, 55%)" },
];

interface SliderRowProps {
  label: string;
  min: number;
  max: number;
  step: number;
  value: number;
  onChange: (v: number) => void;
  accentColor: string;
}

function SliderRow({
  label,
  min,
  max,
  step,
  value,
  onChange,
  accentColor,
}: SliderRowProps) {
  return (
    <div style={{ marginBottom: 10 }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          fontSize: 11,
          color: "#aaa",
          marginBottom: 4,
        }}
      >
        <span>{label}</span>
        <span style={{ color: accentColor, fontFamily: "monospace" }}>
          {value.toFixed(1)}
        </span>
      </div>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(parseFloat(e.target.value))}
        style={{
          width: "100%",
          height: 4,
          appearance: "none",
          WebkitAppearance: "none",
          background: `linear-gradient(to right, ${accentColor} 0%, ${accentColor} ${((value - min) / (max - min)) * 100}%, #333 ${((value - min) / (max - min)) * 100}%, #333 100%)`,
          borderRadius: 2,
          outline: "none",
          cursor: "pointer",
          accentColor,
        }}
      />
    </div>
  );
}

export default function WorkbenchControls({
  onOrbSettingsChange,
  onAudioSettingsChange,
  onPowerSaveToggle,
}: WorkbenchControlsProps) {
  const { theme, setTheme, accentColor } = useOfficeTheme();

  // Orb settings
  const [distortion, setDistortion] = useState(1);
  const [speed, setSpeed] = useState(1);
  const [particles, setParticles] = useState(1);

  // Audio settings
  const [sensitivity, setSensitivity] = useState(5);
  const [reactivity, setReactivity] = useState(1);

  // Power save
  const [powerSave, setPowerSave] = useState(false);

  const emitOrb = useCallback(
    (d: number, s: number, p: number) => {
      onOrbSettingsChange?.({ distortion: d, speed: s, particles: p });
    },
    [onOrbSettingsChange],
  );

  const emitAudio = useCallback(
    (sens: number, react: number) => {
      onAudioSettingsChange?.({ sensitivity: sens, reactivity: react });
    },
    [onAudioSettingsChange],
  );

  const sectionTitle: React.CSSProperties = {
    fontSize: 10,
    fontWeight: 600,
    textTransform: "uppercase",
    letterSpacing: 1.5,
    color: accentColor,
    marginBottom: 8,
    marginTop: 16,
  };

  return (
    <div
      style={{
        width: 280,
        padding: "12px 14px",
        background: "rgba(10, 12, 18, 0.92)",
        borderRadius: 10,
        border: "1px solid rgba(255,255,255,0.06)",
        fontFamily: "'Inter', system-ui, sans-serif",
        color: "#ccc",
      }}
    >
      {/* ---- Theme Picker ---- */}
      <div style={sectionTitle}>Theme</div>
      <div
        style={{
          display: "flex",
          gap: 10,
          justifyContent: "center",
          marginBottom: 4,
        }}
      >
        {THEME_SWATCHES.map((s) => {
          const isActive = theme === s.key;
          return (
            <button
              key={s.key}
              title={s.label}
              onClick={() => setTheme(s.key)}
              style={{
                width: 26,
                height: 26,
                borderRadius: "50%",
                background: s.color,
                border: isActive
                  ? `2px solid ${s.color}`
                  : "2px solid transparent",
                boxShadow: isActive ? `0 0 10px ${s.color}` : "none",
                cursor: "pointer",
                transition: "box-shadow 0.2s, border 0.2s",
                outline: "none",
                padding: 0,
              }}
              aria-label={`Switch to ${s.label} theme`}
            />
          );
        })}
      </div>

      {/* ---- Orb Controls ---- */}
      <div style={sectionTitle}>Orb Controls</div>
      <SliderRow
        label="Distortion"
        min={0}
        max={2}
        step={0.1}
        value={distortion}
        accentColor={accentColor}
        onChange={(v) => {
          setDistortion(v);
          emitOrb(v, speed, particles);
        }}
      />
      <SliderRow
        label="Speed"
        min={0}
        max={3}
        step={0.1}
        value={speed}
        accentColor={accentColor}
        onChange={(v) => {
          setSpeed(v);
          emitOrb(distortion, v, particles);
        }}
      />
      <SliderRow
        label="Particle Density"
        min={0}
        max={2}
        step={0.1}
        value={particles}
        accentColor={accentColor}
        onChange={(v) => {
          setParticles(v);
          emitOrb(distortion, speed, v);
        }}
      />

      {/* ---- Audio Controls ---- */}
      <div style={sectionTitle}>Audio Controls</div>
      <SliderRow
        label="Sensitivity"
        min={1}
        max={10}
        step={0.5}
        value={sensitivity}
        accentColor={accentColor}
        onChange={(v) => {
          setSensitivity(v);
          emitAudio(v, reactivity);
        }}
      />
      <SliderRow
        label="Reactivity"
        min={0}
        max={2}
        step={0.1}
        value={reactivity}
        accentColor={accentColor}
        onChange={(v) => {
          setReactivity(v);
          emitAudio(sensitivity, v);
        }}
      />

      {/* ---- Power Save ---- */}
      <div style={sectionTitle}>Power Save</div>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
        }}
      >
        <span style={{ fontSize: 12, color: "#aaa" }}>
          {powerSave ? "Enabled" : "Disabled"}
        </span>
        <button
          onClick={() => {
            const next = !powerSave;
            setPowerSave(next);
            onPowerSaveToggle?.(next);
          }}
          style={{
            width: 42,
            height: 22,
            borderRadius: 11,
            border: "none",
            background: powerSave ? accentColor : "#333",
            position: "relative",
            cursor: "pointer",
            transition: "background 0.25s",
            outline: "none",
            padding: 0,
          }}
          aria-label="Toggle power save mode"
        >
          <span
            style={{
              position: "absolute",
              top: 2,
              left: powerSave ? 22 : 2,
              width: 18,
              height: 18,
              borderRadius: "50%",
              background: "#fff",
              transition: "left 0.25s",
              boxShadow: "0 1px 3px rgba(0,0,0,0.4)",
            }}
          />
        </button>
      </div>
    </div>
  );
}

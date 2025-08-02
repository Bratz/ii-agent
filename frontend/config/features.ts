// config/features.ts
export const features = {
  copilotEnabled: process.env.NEXT_PUBLIC_COPILOT_ENABLED === 'true',
  copilotDebug: process.env.NEXT_PUBLIC_COPILOT_DEBUG === 'true',
};

export const copilotConfig = {
  uiModel: process.env.NEXT_PUBLIC_UI_MODEL || 'google/gemini-2.5-flash-preview-05-20',
  reasoningModel: process.env.NEXT_PUBLIC_REASONING_MODEL || 'deepseek-ai/DeepSeek-R1-0528',
  maxUITokens: 1024,
  maxReasoningTokens: 4096,
  timeoutMs: 10000,
};
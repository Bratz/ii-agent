/**
 * read_skill tool — NEW for ii-agent.
 *
 * Lazy-loads skill instructions from the database.
 * The system prompt lists skills by name + description only.
 * The agent calls this tool to fetch the full skill_text on demand.
 */

import { Type } from "@sinclair/typebox";
import { readStringParam, textResult, errorResult } from "../common.js";
import type { IIAgentTool, AgentToolResult, SkillCatalogEntry } from "../types.js";
import type { ToolBridge } from "../tool-bridge.js";

export function createReadSkillTool(
  bridge: ToolBridge,
  skillCatalog: SkillCatalogEntry[],
): IIAgentTool {
  const catalogIndex = new Map(
    skillCatalog.map((s) => [s.name.toLowerCase(), s]),
  );

  return {
    name: "read_skill",
    label: "Read Skill",
    description:
      "Read the full instructions for a named skill. The system prompt lists " +
      "available skills (name + description). Call this tool BEFORE acting on " +
      "a user request that matches a skill. Returns complete skill instructions.",
    parameters: Type.Object({
      name: Type.String({
        description: "The skill name (from <available_skills> list)",
      }),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      const name = readStringParam(params, "name", { required: true });

      // Try database first
      const skillText = await bridge.readSkill(name);
      if (skillText) {
        return textResult(skillText);
      }

      // Not found — list available skills
      const available = Array.from(catalogIndex.keys()).join(", ");
      return errorResult(
        "read_skill",
        `Skill '${name}' not found. Available: ${available || "(none)"}`,
      );
    },
  };
}

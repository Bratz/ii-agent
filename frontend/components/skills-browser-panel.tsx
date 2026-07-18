"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Markdown from "@/components/markdown";
import { escapeUnknownTags } from "@/utils/content-cleaner";
import {
  BookOpen,
  ChevronRight,
  ChevronDown,
  Search,
  Zap,
} from "lucide-react";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

// Local escapeUnknownTags helper promoted to @/utils/content-cleaner.

interface SkillSummary {
  name: string;
  description: string;
}

interface AgentSkills {
  agentId: string;
  agentName: string;
  agentEmoji: string;
  skills: SkillSummary[];
}

interface SkillsBrowserPanelProps {
  officeAgentIds: string[];
  deviceId: string;
}

export default function SkillsBrowserPanel({
  officeAgentIds,
  deviceId,
}: SkillsBrowserPanelProps) {
  const [agentSkillsMap, setAgentSkillsMap] = useState<AgentSkills[]>([]);
  const [loading, setLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState("");
  const [expandedSkill, setExpandedSkill] = useState<string | null>(null);
  const [skillTexts, setSkillTexts] = useState<Record<string, string>>({});
  const [loadingText, setLoadingText] = useState<string | null>(null);
  const [collapsedAgents, setCollapsedAgents] = useState<Set<string>>(
    new Set()
  );

  // Fetch skills for all agents on mount
  useEffect(() => {
    if (!officeAgentIds.length) {
      setLoading(false);
      return;
    }

    let cancelled = false;

    async function fetchAllSkills() {
      setLoading(true);
      const results: AgentSkills[] = [];

      await Promise.all(
        officeAgentIds.map(async (agentId) => {
          try {
            // Fetch agent details (for name/emoji) and skills in parallel
            const [agentRes, skillsRes] = await Promise.all([
              fetch(`${API_URL}/api/agents/${agentId}`),
              fetch(`${API_URL}/api/agents/${agentId}/skills`),
            ]);
            const agentData = agentRes.ok ? await agentRes.json() : {};
            const skillsData = skillsRes.ok ? await skillsRes.json() : {};
            const rawSkills = skillsData.skills ?? skillsData ?? [];
            const skills: SkillSummary[] = (Array.isArray(rawSkills) ? rawSkills : []).map(
              (s: { name: string; description?: string }) => ({
                name: s.name,
                description: s.description ?? "",
              })
            );
            results.push({
              agentId,
              agentName: agentData.identity?.name ?? agentData.name ?? agentId.slice(0, 8),
              agentEmoji: agentData.identity?.emoji ?? "🤖",
              skills,
            });
          } catch {
            // silently skip failed agents
          }
        })
      );

      if (!cancelled) {
        results.sort((a, b) => a.agentName.localeCompare(b.agentName));
        setAgentSkillsMap(results);
        setLoading(false);
      }
    }

    fetchAllSkills();
    return () => {
      cancelled = true;
    };
  }, [officeAgentIds]);

  // Filter skills by search query
  const filtered = useMemo(() => {
    const q = searchQuery.toLowerCase().trim();
    if (!q) return agentSkillsMap;

    return agentSkillsMap
      .map((agent) => ({
        ...agent,
        skills: agent.skills.filter(
          (s) =>
            s.name.toLowerCase().includes(q) ||
            s.description.toLowerCase().includes(q)
        ),
      }))
      .filter((agent) => agent.skills.length > 0);
  }, [agentSkillsMap, searchQuery]);

  // Counts
  const totalSkills = useMemo(
    () => agentSkillsMap.reduce((sum, a) => sum + a.skills.length, 0),
    [agentSkillsMap]
  );
  const totalAgents = agentSkillsMap.length;

  // Toggle skill text expansion
  const toggleSkill = useCallback(
    async (agentId: string, skillName: string) => {
      const key = `${agentId}::${skillName}`;

      if (expandedSkill === key) {
        setExpandedSkill(null);
        return;
      }

      setExpandedSkill(key);

      // Fetch skill text if not cached
      if (!skillTexts[key]) {
        setLoadingText(key);
        try {
          const encodedName = encodeURIComponent(skillName);
          const res = await fetch(
            `${API_URL}/api/agents/${agentId}/skills/by-name/${encodedName}/text`
          );
          if (res.ok) {
            const data = await res.json();
            const text = data.skill_text ?? data.text ?? JSON.stringify(data);
            setSkillTexts((prev) => ({ ...prev, [key]: text }));
          } else {
            setSkillTexts((prev) => ({
              ...prev,
              [key]: "Failed to load skill text.",
            }));
          }
        } catch {
          setSkillTexts((prev) => ({
            ...prev,
            [key]: "Error fetching skill text.",
          }));
        } finally {
          setLoadingText(null);
        }
      }
    },
    [expandedSkill, skillTexts]
  );

  // Toggle agent section collapse
  const toggleAgent = useCallback((agentId: string) => {
    setCollapsedAgents((prev) => {
      const next = new Set(prev);
      if (next.has(agentId)) {
        next.delete(agentId);
      } else {
        next.add(agentId);
      }
      return next;
    });
  }, []);

  // Removed max-w-[280px] cap — Workbench panel is now 672px wide;
  // keeping the inner at 280 left huge dead space on the right.
  return (
    <div className="flex flex-col h-full w-full overflow-hidden">
      {/* Header */}
      <div className="flex items-center gap-2 px-3 py-2.5 border-b border-border/50">
        <BookOpen className="w-4 h-4 text-primary shrink-0" />
        <span className="text-sm font-semibold text-foreground truncate">
          Skills Browser
        </span>
        {!loading && totalSkills > 0 && (
          <span className="ml-auto text-[10px] text-muted-foreground bg-muted/50 rounded-full px-1.5 py-0.5 whitespace-nowrap">
            {totalSkills} skill{totalSkills !== 1 ? "s" : ""} across{" "}
            {totalAgents} agent{totalAgents !== 1 ? "s" : ""}
          </span>
        )}
      </div>

      {/* Search */}
      <div className="px-3 py-2 border-b border-border/30">
        <div className="relative">
          <Search className="absolute left-2 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-muted-foreground pointer-events-none" />
          <input
            type="text"
            placeholder="Filter skills..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full bg-card border border-border/50 rounded pl-7 pr-2 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary/50"
          />
        </div>
      </div>

      {/* Content */}
      <div className="flex-1 overflow-y-auto overflow-x-hidden scrollbar-thin">
        {loading ? (
          <div className="flex flex-col items-center justify-center py-10 text-muted-foreground gap-2">
            <Zap className="w-5 h-5 animate-pulse" />
            <span className="text-xs">Loading skills...</span>
          </div>
        ) : filtered.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-10 text-muted-foreground gap-2">
            <BookOpen className="w-5 h-5 opacity-50" />
            <span className="text-xs">
              {searchQuery ? "No matching skills" : "No skills found"}
            </span>
          </div>
        ) : (
          <div className="py-1">
            {filtered.map((agent) => {
              const isCollapsed = collapsedAgents.has(agent.agentId);

              return (
                <div key={agent.agentId} className="mb-0.5">
                  {/* Agent header */}
                  <button
                    onClick={() => toggleAgent(agent.agentId)}
                    className="w-full flex items-center gap-1.5 px-3 py-1.5 hover:bg-card/60 transition-colors text-left"
                  >
                    {isCollapsed ? (
                      <ChevronRight className="w-3 h-3 text-muted-foreground shrink-0" />
                    ) : (
                      <ChevronDown className="w-3 h-3 text-muted-foreground shrink-0" />
                    )}
                    <span className="text-sm leading-none">
                      {agent.agentEmoji}
                    </span>
                    <span className="text-xs font-medium text-foreground truncate">
                      {agent.agentName}
                    </span>
                    <span className="ml-auto text-[10px] text-muted-foreground">
                      {agent.skills.length}
                    </span>
                  </button>

                  {/* Skills list */}
                  {!isCollapsed && (
                    <div className="pl-3">
                      {agent.skills.map((skill) => {
                        const key = `${agent.agentId}::${skill.name}`;
                        const isExpanded = expandedSkill === key;
                        const isLoadingThis = loadingText === key;

                        return (
                          <div key={skill.name}>
                            <button
                              onClick={() =>
                                toggleSkill(agent.agentId, skill.name)
                              }
                              className="w-full flex items-start gap-1.5 px-2 py-1.5 rounded hover:bg-card transition-colors text-left group"
                            >
                              <Zap className="w-3 h-3 mt-0.5 text-primary/60 shrink-0 group-hover:text-primary transition-colors" />
                              <div className="flex-1 min-w-0">
                                <div className="text-xs font-semibold text-foreground truncate">
                                  {skill.name}
                                </div>
                                {skill.description && (
                                  <div className="text-[10px] text-muted-foreground leading-tight line-clamp-2 mt-0.5">
                                    {skill.description}
                                  </div>
                                )}
                              </div>
                              {isExpanded ? (
                                <ChevronDown className="w-3 h-3 mt-0.5 text-muted-foreground shrink-0" />
                              ) : (
                                <ChevronRight className="w-3 h-3 mt-0.5 text-muted-foreground shrink-0" />
                              )}
                            </button>

                            {/* Expanded skill text */}
                            {isExpanded && (
                              <div className="mx-2 mb-1.5 rounded bg-card border border-border/50 overflow-hidden">
                                {isLoadingThis ? (
                                  <div className="px-2 py-3 text-center">
                                    <Zap className="w-3.5 h-3.5 animate-pulse text-primary/60 mx-auto" />
                                    <span className="text-[10px] text-muted-foreground mt-1 block">
                                      Loading...
                                    </span>
                                  </div>
                                ) : (
                                  <div className="px-3 py-2 max-h-72 overflow-y-auto scrollbar-thin">
                                    <div className="prose prose-xs dark:prose-invert max-w-none text-xs leading-relaxed">
                                      <Markdown>{escapeUnknownTags(skillTexts[key] ?? "")}</Markdown>
                                    </div>
                                  </div>
                                )}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

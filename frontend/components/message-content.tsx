// components/message-content.tsx
import React, { useMemo } from 'react';
import Markdown from '@/components/markdown';
import { ChartMessage, detectChartData } from '@/components/chart-message';
import { getTool } from '@/agentic-ui/ag-ui-client';
import { FallbackComponent } from '@/components/fallback-component';
import { getCurrentUIMode } from '@/utils/ui-mode';

interface MessageContentProps {
  children: string | any;
  isCopilot?: boolean;
}

interface AGUIComponentSpec {
  type: string;
  props: any;
}

// Type definitions for content
type ContentType = 
  | { type: 'empty' }
  | { type: 'agui'; components: AGUIComponentSpec[] }
  | { type: 'mixed'; parts: Array<{ type: 'text'; content: string } | { type: 'component'; component: AGUIComponentSpec }> }
  | { type: 'chart'; content: string; chartData: any }
  | { type: 'markdown'; content: string };

function isAGUIComponentSpec(obj: any): obj is AGUIComponentSpec {
  return obj && typeof obj === 'object' && 'type' in obj && 'props' in obj;
}

// Minimal content cleaner that only removes problematic elements
function minimalClean(content: string): string {
  if (!content || typeof content !== 'string') return '';

  // Remove thinking tags and their content FIRST
  let cleaned = content
    .replace(/<think>[\s\S]*?<\/think>/gi, '')
    .replace(/<thinking>[\s\S]*?<\/thinking>/gi, '');

  // Unwrap ```markdown ... ``` fences — some models (DeepSeek, etc.) wrap
  // their entire reply in a markdown code fence, which causes react-markdown
  // to render it as a syntax-highlighted code block instead of parsing it.
  // Strip when the fence is the entire message (allowing leading/trailing whitespace).
  const mdFenceMatch = cleaned.match(/^\s*```(?:markdown|md)\s*\n([\s\S]*?)\n```\s*$/i);
  if (mdFenceMatch) {
    cleaned = mdFenceMatch[1];
  }

  // Strip placeholder ```chart fences that contain prose instead of JSON.
  // Models sometimes write "... (the pie chart output) ..." inside the fence
  // as a narrative reference to a tool result that already rendered above —
  // we don't want it shown as a code block. If the body doesn't start with
  // `{` or `[`, drop the whole fence (incl. the surrounding blank lines).
  cleaned = cleaned.replace(
    /\n*```chart\s*\n([\s\S]*?)```\n*/g,
    (match, body) => {
      const trimmed = (body || "").trim();
      if (!trimmed) return "\n\n";
      const c = trimmed[0];
      if (c !== "{" && c !== "[") return "\n\n";
      return match;
    }
  );

  cleaned = cleaned
    // Remove horizontal rules
    .replace(/^---+$/gm, '')
    // Remove debug info
    .replace(/\(Current token count: \d+\)/g, '')
    .replace(/---+ NEW TURN ---+/g, '')
    // Remove all variations of "Final Answer"
    .replace(/\*?\*?Final Answer:?\*?\*?/gi, '')
    // Remove "Task completed" and similar endings
    .replace(/Task completed\.?$/gmi, '')
    .replace(/Control returned to user.*$/gmi, '');

  // Normalize excessive newlines
  cleaned = cleaned
    // Remove lines that are only whitespace (prevents empty paragraphs)
    .replace(/^[ \t]+$/gm, '')
    // Collapse 3+ newlines to double (single paragraph break)
    .replace(/\n{3,}/g, '\n\n')
    // Convert loose lists to tight: collapse \n\n between list items to \n
    .replace(/^([ \t]*[-*+]\s+.+)\n\n(?=[ \t]*[-*+]\s)/gm, '$1\n')
    .replace(/^([ \t]*\d+[.)]\s+.+)\n\n(?=[ \t]*\d+[.)]\s)/gm, '$1\n')
    // Remove leading/trailing whitespace from each line (preserves 2-space hard breaks)
    .replace(/^[ \t]+/gm, '')
    .replace(/[ \t]+$/gm, '')
    .trim();

  return cleaned;
}

export const MessageContent: React.FC<MessageContentProps> = ({ 
  children,
  isCopilot = false 
}) => {
  const uiMode = getCurrentUIMode(isCopilot);


  // Parse content once and memoize with proper typing
  const content = useMemo((): ContentType => {
    // Handle empty content
    if (!children) {
      return { type: 'empty' };
    }

    // AG-UI mode parsing
    if (uiMode === 'agentic') {
      // If children is already an object, check if it's an AG-UI component
      if (typeof children === 'object') {
        if (isAGUIComponentSpec(children)) {
          return { type: 'agui', components: [children] };
        }
        if (Array.isArray(children) && children.every(isAGUIComponentSpec)) {
          return { type: 'agui', components: children };
        }
        
        // If it's an object but not AG-UI, stringify it
        const stringified = JSON.stringify(children, null, 2);
        return { type: 'markdown', content: stringified };
      }
      
      // Handle string content
      if (typeof children === 'string') {
        const rawcontent = children;
        
        // Check for mixed content (text + JSON)
        const jsonBlockRegex = /```json\s*\n?([\s\S]*?)\n?```/g;
        const standaloneJsonRegex = /^\s*(\{[\s\S]*\}|\[[\s\S]*\])\s*$/;
        
        // Check if content might contain JSON
        if (jsonBlockRegex.test(rawcontent) || standaloneJsonRegex.test(rawcontent)) {
          const components = [];
          const textParts = [];
          let lastIndex = 0;
          
          // Reset regex
          jsonBlockRegex.lastIndex = 0;
          
          // Find all JSON blocks
          let match;
          while ((match = jsonBlockRegex.exec(rawcontent)) !== null) {
            // Capture text before this JSON block
            if (match.index > lastIndex) {
              const textBefore = rawcontent.substring(lastIndex, match.index).trim();
              if (textBefore) {
                textParts.push({ type: 'text' as const, content: textBefore });
              }
            }
            
            try {
              const parsed = JSON.parse(match[1]);
              if (isAGUIComponentSpec(parsed)) {
                textParts.push({ type: 'component' as const, component: parsed });
                components.push(parsed);
              } else if (Array.isArray(parsed)) {
                parsed.filter(isAGUIComponentSpec).forEach(comp => {
                  textParts.push({ type: 'component' as const, component: comp });
                  components.push(comp);
                });
              }
            } catch (e) {
              // JSON parse failure - not a valid AG-UI component
            }
            
            lastIndex = match.index + match[0].length;
          }
          
          // Capture any remaining text
          if (lastIndex < rawcontent.length) {
            const remainingText = rawcontent.substring(lastIndex).trim();
            if (remainingText) {
              textParts.push({ type: 'text' as const, content: remainingText });
            }
          }
          
          // If no JSON blocks found but content looks like standalone JSON
          if (components.length === 0 && standaloneJsonRegex.test(rawcontent)) {
            try {
              const parsed = JSON.parse(rawcontent);
              if (isAGUIComponentSpec(parsed)) {
                return { type: 'agui', components: [parsed] };
              } else if (Array.isArray(parsed)) {
                const validComponents = parsed.filter(isAGUIComponentSpec);
                if (validComponents.length > 0) {
                  return { type: 'agui', components: validComponents };
                }
              }
            } catch (e) {
              // Not valid JSON, treat as text
            }
          }
          
          // Return mixed content if we have both text and components
          if (textParts.length > 0 && components.length > 0) {
            return { type: 'mixed', parts: textParts };
          } else if (components.length > 0) {
            return { type: 'agui', components };
          }
        }
        
        // Try parsing as standalone JSON (backwards compatibility)
        try {
          const parsed = JSON.parse(rawcontent);
          if (isAGUIComponentSpec(parsed)) {
            return { type: 'agui', components: [parsed] };
          }
          if (Array.isArray(parsed) && parsed.every(isAGUIComponentSpec)) {
            return { type: 'agui', components: parsed };
          }
        } catch {
          // Not JSON, continue to traditional rendering
        }
        
        // Traditional rendering for strings - use minimal cleaning
        const cleanedContent = minimalClean(rawcontent);
        const chartData = detectChartData(rawcontent);
        
        if (chartData) {
          return { type: 'chart', content: rawcontent, chartData };
        }
        
        return { type: 'markdown', content: cleanedContent };
      }
    } else {
      // Traditional mode - only handle strings
      if (typeof children === 'string') {
        // Use minimal cleaning instead of aggressive cleaning
        const cleanedContent = minimalClean(children);
        const chartData = detectChartData(children);
        
        if (chartData) {
          return { type: 'chart', content: children, chartData };
        }
        
        return { type: 'markdown', content: cleanedContent };
      }
    }

    // Fallback
    return { type: 'markdown', content: String(children) };
  }, [children, uiMode]);

  // Render based on content type
  switch (content.type) {
    case 'empty':
      return null;

    case 'agui':
      return (
        <div className="agui-components space-y-4">
          {content.components.map((spec, index) => {
            const Component = getTool(spec.type.toLowerCase());
            
            if (Component) {
              return (
                <Component 
                  key={`${spec.type}-${index}`} 
                  {...spec.props} 
                />
              );
            }
            return (
              <FallbackComponent
                key={`fallback-${index}`}
                componentType={spec.type}
                props={spec.props}
                error={`Component "${spec.type}" not found`}
              />
            );
          })}
        </div>
      );

    case 'mixed':
      return (
        <div className="space-y-4">
          {content.parts.map((part, index) => {
            if (part.type === 'text') {
              return <Markdown key={`text-${index}`}>{part.content}</Markdown>;
            } else if (part.type === 'component') {
              const Component = getTool(part.component.type.toLowerCase());
              if (Component) {
                return (
                  <Component 
                    key={`component-${index}`} 
                    {...part.component.props} 
                  />
                );
              }
              return (
                <FallbackComponent
                  key={`fallback-${index}`}
                  componentType={part.component.type}
                  props={part.component.props}
                  error={`Component "${part.component.type}" not found`}
                />
              );
            }
            return null;
          })}
        </div>
      );

    case 'chart':
      // Chart rendering logic
      const parts = content.content.split(/(```(?:chart|piechart)[\s\S]*?```)/);
      return (
        <div className="message-content">
          {parts.map((part, index) => {
            const partChartData = detectChartData(part);
            if (partChartData) {
              return <ChartMessage key={`chart-${index}`} chartData={partChartData} />;
            }
            const cleanPart = minimalClean(part);
            if (cleanPart && cleanPart.length > 0) {
              return <Markdown key={`text-${index}`}>{cleanPart}</Markdown>;
            }
            return null;
          })}
        </div>
      );

    case 'markdown':
    default:
      return <Markdown>{content.content}</Markdown>;
  }
};
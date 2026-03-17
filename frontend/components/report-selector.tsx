// components/report-selector.tsx
// Renders ```report_selector blocks as interactive checkboxes
// User picks conversation outputs → sends selection as chat message

"use client";

import { useState } from "react";
import { FileText, Table, BarChart3, MessageSquare, Database, CheckCircle2, Circle } from "lucide-react";
import { motion, AnimatePresence } from "framer-motion";

interface ReportItem {
  id: string;
  title: string;
  type: "table" | "chart" | "summary" | "data";
  preview: string;
  item_count?: number;
}

interface ReportSelectorProps {
  items: ReportItem[];
  onGenerate: (selectedIds: string[]) => void;
  disabled?: boolean;
}

const TYPE_ICONS: Record<string, React.ReactNode> = {
  table: <Table className="w-4 h-4" />,
  chart: <BarChart3 className="w-4 h-4" />,
  summary: <MessageSquare className="w-4 h-4" />,
  data: <Database className="w-4 h-4" />,
};

const TYPE_LABELS: Record<string, string> = {
  table: "Table",
  chart: "Chart",
  summary: "Summary",
  data: "Data",
};

const TYPE_COLORS: Record<string, string> = {
  table: "bg-blue-500/10 text-blue-600 border-blue-200 dark:bg-blue-500/20 dark:text-blue-400 dark:border-blue-800",
  chart: "bg-emerald-500/10 text-emerald-600 border-emerald-200 dark:bg-emerald-500/20 dark:text-emerald-400 dark:border-emerald-800",
  summary: "bg-amber-500/10 text-amber-600 border-amber-200 dark:bg-amber-500/20 dark:text-amber-400 dark:border-amber-800",
  data: "bg-purple-500/10 text-purple-600 border-purple-200 dark:bg-purple-500/20 dark:text-purple-400 dark:border-purple-800",
};

export function ReportSelector({ items, onGenerate, disabled = false }: ReportSelectorProps) {
  const [selected, setSelected] = useState<Set<string>>(new Set(items.map(i => i.id)));
  const [isGenerating, setIsGenerating] = useState(false);

  const toggleItem = (id: string) => {
    if (disabled || isGenerating) return;
    setSelected(prev => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  };

  const toggleAll = () => {
    if (disabled || isGenerating) return;
    if (selected.size === items.length) {
      setSelected(new Set());
    } else {
      setSelected(new Set(items.map(i => i.id)));
    }
  };

  const handleGenerate = () => {
    if (selected.size === 0) return;
    setIsGenerating(true);
    onGenerate(Array.from(selected));
  };

  const allSelected = selected.size === items.length;

  return (
    <div className="rounded-xl glass-medium border border-white/[0.06] overflow-hidden shadow-sm my-3 max-w-lg">
      {/* Header */}
      <div className="px-4 py-3 glass-medium border-b border-white/[0.06]">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <FileText className="w-4 h-4 text-muted-foreground" />
            <span className="text-sm font-semibold text-foreground">
              Select items for report
            </span>
          </div>
          <button
            onClick={toggleAll}
            className="text-xs text-primary hover:text-primary/80 font-medium transition-colors"
            disabled={disabled || isGenerating}
          >
            {allSelected ? "Deselect all" : "Select all"}
          </button>
        </div>
        <p className="text-xs text-muted-foreground mt-1">
          {selected.size} of {items.length} selected
        </p>
      </div>

      {/* Items */}
      <div className="divide-y divide-white/[0.06] max-h-72 overflow-y-auto">
        {items.map((item, idx) => {
          const isSelected = selected.has(item.id);
          const typeColor = TYPE_COLORS[item.type] || TYPE_COLORS.data;

          return (
            <motion.div
              key={item.id}
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: idx * 0.03 }}
              onClick={() => toggleItem(item.id)}
              className={`
                flex items-start gap-3 px-4 py-2.5 cursor-pointer transition-all duration-150
                ${isSelected
                  ? "bg-primary/10"
                  : "hover:bg-white/[0.04]"
                }
                ${(disabled || isGenerating) ? "opacity-60 cursor-not-allowed" : ""}
              `}
            >
              {/* Checkbox */}
              <div className="mt-0.5 flex-shrink-0">
                {isSelected ? (
                  <CheckCircle2 className="w-4.5 h-4.5 text-primary" />
                ) : (
                  <Circle className="w-4.5 h-4.5 text-muted-foreground" />
                )}
              </div>

              {/* Content */}
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-medium text-foreground truncate">
                    {item.title}
                  </span>
                  <span className={`inline-flex items-center gap-1 text-[10px] font-medium px-1.5 py-0.5 rounded-full border ${typeColor}`}>
                    {TYPE_ICONS[item.type]}
                    {TYPE_LABELS[item.type]}
                  </span>
                </div>
                <p className="text-xs text-muted-foreground mt-0.5 truncate">
                  {item.preview}
                  {item.item_count && (
                    <span className="ml-1 text-muted-foreground/70">
                      · {item.item_count} items
                    </span>
                  )}
                </p>
              </div>
            </motion.div>
          );
        })}
      </div>

      {/* Footer */}
      <div className="px-4 py-3 glass-subtle border-t border-white/[0.06]">
        <button
          onClick={handleGenerate}
          disabled={selected.size === 0 || isGenerating || disabled}
          className={`
            w-full py-2 px-4 rounded-lg text-sm font-semibold transition-all duration-200
            flex items-center justify-center gap-2
            ${selected.size === 0 || isGenerating
              ? "bg-muted text-muted-foreground cursor-not-allowed"
              : "bg-primary text-white hover:bg-primary/90 active:bg-primary/80 shadow-sm hover:shadow"
            }
          `}
        >
          {isGenerating ? (
            <>
              <motion.div
                animate={{ rotate: 360 }}
                transition={{ duration: 1, repeat: Infinity, ease: "linear" }}
                className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full"
              />
              Generating PDF...
            </>
          ) : (
            <>
              <FileText className="w-4 h-4" />
              Generate Report ({selected.size} item{selected.size !== 1 ? "s" : ""})
            </>
          )}
        </button>
      </div>
    </div>
  );
}

/**
 * Parse a ```report_selector block and return the items array.
 * Returns null if the content is not a valid report_selector block.
 */
export function parseReportSelectorBlock(content: string): ReportItem[] | null {
  const match = content.match(/```report_selector\n([\s\S]*?)\n```/);
  if (!match) return null;
  try {
    const items = JSON.parse(match[1]);
    if (Array.isArray(items) && items.length > 0 && items[0].id && items[0].title) {
      return items;
    }
  } catch (e) {
    console.error("Failed to parse report_selector block:", e);
  }
  return null;
}
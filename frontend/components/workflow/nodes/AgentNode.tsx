// components/workflow/nodes/AgentNode.tsx
import React, { memo } from 'react';
import { Handle, Position, NodeProps } from 'reactflow';
import { Brain, Zap, AlertCircle, CheckCircle } from 'lucide-react';
import { cn } from '@/lib/utils';

type NodeStatus = 'idle' | 'thinking' | 'executing' | 'error' | 'complete';

const statusIcons: Record<NodeStatus, React.ReactElement | null> = {
  idle: null,
  thinking: <Brain className="w-4 h-4 animate-pulse" />,
  executing: <Zap className="w-4 h-4 animate-spin" />,
  error: <AlertCircle className="w-4 h-4" />,
  complete: <CheckCircle className="w-4 h-4" />,
};

const statusColors: Record<NodeStatus, string> = {
  idle: 'border-border bg-card',
  thinking: 'border-yellow-500 bg-yellow-500/10',
  executing: 'border-blue-500 bg-blue-500/10',
  error: 'border-red-500 bg-red-500/10',
  complete: 'border-green-500 bg-green-500/10',
};

export const AgentNode = memo(({ data, selected }: NodeProps) => {
  const status = (data.status as NodeStatus) || 'idle';

  return (
    <div
      className={cn(
        'px-4 py-3 rounded-lg border-2 min-w-[200px] transition-all',
        statusColors[status],
        selected && 'ring-2 ring-blue-500 ring-offset-2'
      )}
    >
      <Handle
        type="target"
        position={Position.Top}
        className="w-3 h-3 !bg-muted-foreground"
      />
      
      <div className="flex items-center justify-between gap-2">
        <div className="flex-1">
          <div className="flex items-center gap-2">
            <h3 className="font-semibold text-sm">{data.label}</h3>
            {statusIcons[status]}
          </div>
          {data.role && (
            <p className="text-xs text-muted-foreground mt-1">Role: {data.role}</p>
          )}
          {data.tools && data.tools.length > 0 ? (
            <div className="flex gap-1 mt-2 flex-wrap">
              {data.tools.slice(0, 3).map((tool: string, idx: number) => (
                <span
                  key={idx}
                  className="text-xs bg-muted px-1.5 py-0.5 rounded"
                >
                  {tool}
                </span>
              ))}
              {data.tools.length > 3 && (
                <span className="text-xs text-muted-foreground">
                  +{data.tools.length - 3}
                </span>
              )}
            </div>
          ) : (
            <p className="text-xs text-muted-foreground italic mt-2 opacity-60">
              No APIs
            </p>
          )}
        </div>
      </div>

      <Handle
        type="source"
        position={Position.Bottom}
        className="w-3 h-3 !bg-muted-foreground"
      />
    </div>
  );
});

AgentNode.displayName = 'AgentNode';
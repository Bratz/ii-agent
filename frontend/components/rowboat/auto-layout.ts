// =====================================================
// FILE 1: components/rowboat/auto-layout.ts (NEW FILE)
// =====================================================

import { Node, Edge } from 'reactflow';

interface LayoutConfig {
  horizontalSpacing: number;
  verticalSpacing: number;
  nodeWidth: number;
  nodeHeight: number;
  startX: number;
  startY: number;
}

const DEFAULT_LAYOUT_CONFIG: LayoutConfig = {
  horizontalSpacing: 350,
  verticalSpacing: 200,
  nodeWidth: 240,
  nodeHeight: 140,
  startX: 250,
  startY: 150,
};

export function autoLayoutAgents(
  nodes: Node[],
  edges: Edge[],
  config: Partial<LayoutConfig> = {}
): Node[] {
  const layoutConfig = { ...DEFAULT_LAYOUT_CONFIG, ...config };
  
  if (nodes.length === 0) return nodes;

  // Build adjacency list
  const graph = new Map<string, string[]>();
  nodes.forEach(node => graph.set(node.id, []));
  edges.forEach(edge => {
    const connections = graph.get(edge.source) || [];
    connections.push(edge.target);
    graph.set(edge.source, connections);
  });
  
  // Find entry nodes
  const nodesWithIncoming = new Set(edges.map(edge => edge.target));
  const entryNodes = nodes
    .filter(node => !nodesWithIncoming.has(node.id))
    .map(node => node.id);
  
    // If no entry nodes found, use the first node
  if (entryNodes.length === 0 && nodes.length > 0) {
    entryNodes.push(nodes[0].id);
  }

  // Calculate levels using BFS
  const levels = new Map<string, number>();
  const visited = new Set<string>();
  const queue: { nodeId: string; level: number }[] = [];
  
  entryNodes.forEach(nodeId => {
    queue.push({ nodeId, level: 0 });
    visited.add(nodeId);
    levels.set(nodeId, 0);
  });
  
  while (queue.length > 0) {
    const { nodeId, level } = queue.shift()!;
    const connections = graph.get(nodeId) || [];
    
    connections.forEach(targetId => {
      if (!visited.has(targetId)) {
        visited.add(targetId);
        levels.set(targetId, level + 1);
        queue.push({ nodeId: targetId, level: level + 1 });
      } else {
        // Update level if we found a longer path
        const currentLevel = levels.get(targetId) || 0;
        if (level + 1 > currentLevel) {
          levels.set(targetId, level + 1);
        }
      }
    });
  }
  
    // Handle unvisited nodes (disconnected components)
  nodes.forEach(node => {
    if (!levels.has(node.id)) {
      levels.set(node.id, 0);
    }
  });
  // Group by level
  const levelGroups = new Map<number, Node[]>();
  nodes.forEach(node => {
    const level = levels.get(node.id) || 0;
    const group = levelGroups.get(level) || [];
    group.push(node);
    levelGroups.set(level, group);
  });
  
  // Position nodes
  const positionedNodes = new Map<string, { x: number; y: number }>();
  const sortedLevels = Array.from(levelGroups.keys()).sort((a, b) => a - b);
  
  sortedLevels.forEach(level => {
    const nodesInLevel = levelGroups.get(level) || [];
    const totalHeight = Math.max(0, (nodesInLevel.length - 1) * layoutConfig.verticalSpacing);
    const startY = layoutConfig.startY + (totalHeight / 2);
    
    nodesInLevel.forEach((node, index) => {
      const x = layoutConfig.startX + (level * layoutConfig.horizontalSpacing);
      const y = startY - (index * layoutConfig.verticalSpacing);
      positionedNodes.set(node.id, { x, y });
    });
  });
  
  return nodes.map(node => ({
    ...node,
    position: positionedNodes.get(node.id) || node.position
  }));
}


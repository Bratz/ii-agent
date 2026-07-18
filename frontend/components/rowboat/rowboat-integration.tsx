import React, { useState, useCallback, useEffect, useMemo, useRef } from 'react';
import ReactFlow, {
  Node,
  Edge,
  Controls,
  Background,
  BackgroundVariant,
  MiniMap,
  addEdge,
  useNodesState,
  useEdgesState,
  Connection,
  ReactFlowProvider,
  Panel,
  Handle,
  Position,
  MarkerType,
  NodeProps,
  getBezierPath,
  getSmoothStepPath,
  getStraightPath,
  BaseEdge,
  EdgeProps,
  EdgeLabelRenderer,
} from 'reactflow';
import 'reactflow/dist/style.css';
import { autoLayoutAgents } from './auto-layout';
import { 
  Activity, 
  Brain, 
  Zap, 
  TrendingUp, 
  Clock, 
  CheckCircle,
  XCircle,
  BarChart3,
  FileText,
  Globe,
  Terminal,
  Code,
  AlertCircle,
  RefreshCw,
  X,
  Send,
  Loader2,
  Play,
  Pause,
  Plus,
  Settings,
  Save,
  Upload,
  Download,
  Copy,
  Eye,
  EyeOff,
  MessageSquare,
  Network,
  Cpu,
  HelpCircle,
  ChevronDown,
  ChevronUp,
  ChevronRight,
  Sparkles,
  Wifi,
  WifiOff,
  Server,
  GitBranch,
  Layers
} from 'lucide-react';


import { StructuredWorkflowBuilder } from './structured-workflow-builder';
// import { StreamingWorkflowBuilder } from './streaming-workflow-builder';

// Add custom scrollbar styles
const scrollbarStyles = `
  .scrollbar-thin::-webkit-scrollbar {
    width: 6px;
    height: 6px;
  }
  
  .scrollbar-thin::-webkit-scrollbar-track {
    background: transparent;
  }
  
  .scrollbar-thin::-webkit-scrollbar-thumb {
    background-color: rgba(156, 163, 175, 0.5);
    border-radius: 3px;
  }
  
  .scrollbar-thin::-webkit-scrollbar-thumb:hover {
    background-color: rgba(156, 163, 175, 0.7);
  }
  
  /* Firefox */
  .scrollbar-thin {
    scrollbar-width: thin;
    scrollbar-color: rgba(156, 163, 175, 0.5) transparent;
  }
`;

const controlsAndMinimapStyles = `
  /* Fix ReactFlow Controls for Dark Theme */
  .react-flow__controls {
    background: rgba(30, 30, 30, 0.95) !important;
    border: 1px solid rgba(255, 255, 255, 0.2) !important;
    border-radius: 8px !important;
    box-shadow: 0 4px 6px rgba(0, 0, 0, 0.3) !important;
  }
  
  .react-flow__controls-button {
    background: rgba(55, 55, 55, 0.9) !important;
    border: 1px solid rgba(255, 255, 255, 0.1) !important;
    color: #ffffff !important;
    width: 28px !important;
    height: 28px !important;
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
    transition: all 0.2s !important;
  }
  
  .react-flow__controls-button:hover {
    background: rgba(75, 75, 75, 1) !important;
    border-color: rgba(255, 255, 255, 0.3) !important;
    transform: scale(1.1) !important;
  }
  
  .react-flow__controls-button svg {
    fill: #ffffff !important;
    max-width: 14px !important;
    max-height: 14px !important;
  }
  
  /* Fix MiniMap for Dark Theme - Light background with dark nodes */
  .react-flow__minimap {
    background: rgba(248, 248, 248, 0.95) !important;  /* Light gray background */
    border: 2px solid rgba(255, 255, 255, 0.3) !important;
    border-radius: 8px !important;
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.5) !important;
  }
  
  .react-flow__minimap-mask {
    fill: rgba(0, 0, 0, 0.2) !important;  /* Dark mask on light background */
    stroke: rgba(59, 130, 246, 0.5) !important;  /* Blue outline for viewport */
    stroke-width: 2px !important;
  }
  
  .react-flow__minimap-node {
    fill: currentColor !important;  /* Use the node color */
    stroke: rgba(0, 0, 0, 0.3) !important;  /* Dark border for contrast */
    stroke-width: 2px !important;
  }
`;
// Inject styles
if (typeof document !== 'undefined') {
  const styleElement = document.createElement('style');
  styleElement.innerHTML = scrollbarStyles + controlsAndMinimapStyles;
  document.head.appendChild(styleElement);
}

interface Workflow {
  name: string;
  agents: WorkflowAgent[];
  tools: WorkflowTool[];
  prompts: WorkflowPrompt[];
  startAgent: string;
}

interface WorkflowAgent {
  name: string;
  type: 'conversation' | 'post_process' | 'escalation';
  description: string;
  instructions: string;
  model: string;
  tools?: string[];
  connectedAgents?: string[];
  outputVisibility?: 'user_facing' | 'internal';
  controlType?: 'retain' | 'relinquish_to_parent' | 'relinquish_to_start';
}

interface WorkflowTool {
  name: string;
  description: string;
  parameters: any;
}

interface WorkflowPrompt {
  name: string;
  type: string;
  prompt: string;
}

// ===== Enhanced TypeScript Interfaces =====
interface WorkflowDefinition {
  id?: string;
  name: string;
  description: string;
  agents: AgentConfig[];
  edges: WorkflowEdge[];
  entry_point: string;
  metadata: Record<string, any>;
  version?: string;
  created_at?: string;
  updated_at?: string;
}

interface AgentConfig {
  name: string;
  role: string;
  instructions: string;
  tools?: string[];
  temperature?: number;
  model?: string;
  outputVisibility?: 'user_facing' | 'internal';
  controlType?: 'retain' | 'relinquish_to_parent' | 'relinquish_to_start';
  connected_agents?: string[];
  examples?: { input: string; output: string }[];
  metadata?: Record<string, any>;
  mcp_servers?: string[];
  description?: string;
  max_tokens?: number;
}

interface WorkflowEdge {
  from_agent: string;
  to_agent: string;
  condition?: string;
  isMentionBased?: boolean;
}

interface WorkflowVisualization {
  nodes: Array<{
    id: string;
    type: string;
    data: {
      label: string;
      role: string;
      hasInstructions: boolean;
      connectedAgents: string[];
      tools?: string[];
      model?: string;
      status?: 'idle' | 'thinking' | 'executing' | 'error' | 'complete';
      metrics?: AgentMetrics;
      outputVisibility?: 'user_facing' | 'internal';
      name?: string;
      instructions?: string;
      visibility?: 'user_facing' | 'internal';
      controlType?: string;
    };
    position: { x: number; y: number };
    style?: {
      backgroundColor?: string;
      [key: string]: any;
    };
  }>;
  edges: Array<{
    id: string;
    source: string;
    target: string;
    type: string;
    animated: boolean;
    label?: string;
    data?: WorkflowEdge;
  }>;
  metadata: Record<string, any>;
}

interface AgentMetrics {
  totalTokens: number;
  totalDuration: number;
  toolCallCount: number;
  thoughtSteps: number;
  errorCount: number;
  successRate: number;
}

interface WorkflowExecution {
  workflow_id: string;
  execution_id: string;
  status: string;
  current_agent?: string;
  messages: ExecutionMessage[];
  metrics?: Record<string, AgentMetrics>;
}

interface ExecutionMessage {
  id?: string;
  agent: string;
  content: string;
  timestamp: string;
  type: 'thinking' | 'response' | 'handoff' | 'tool_call' | 'tool_result' | 'error';
  metadata?: Record<string, any>;
  visibility?: 'internal' | 'external';
}

interface MCPServer {
  name: string;
  url: string;
  tools: string[];
  status: 'connected' | 'disconnected' | 'error' | 'available' | 'unknown';
  error?: string;
}

interface StreamEvent {
  type: 'agent' | 'tool' | 'prompt' | 'edge' | 'progress' | 'complete' | 'error' | 'message' | 'done';
  data: any;
  timestamp?: number;
}

// Enhanced Node Data Interface
interface ROWBOATNodeData {
  name: string;
  role: string;
  model?: string;
  tools: string[];
  mcpServers?: string[];
  instructions: string;
  examples?: string[];
  isParallel?: boolean;
  isSubworkflow?: boolean;
  hasApproval?: boolean;
  suggestedTools?: string[];
  mentionedAgents?: string[];
  status?: 'idle' | 'thinking' | 'executing' | 'error' | 'complete';
  metrics?: AgentMetrics;
  outputVisibility?: 'user_facing' | 'internal';
  label?: string;
  hasInstructions?: boolean;
  connectedAgents?: string[];
  description?: string;
  temperature?: number;
  max_tokens?: number;
  controlType?: string;
  metadata?: Record<string, any>;
}

interface ROWBOATEdgeData {
  condition?: string | null;
  isMentionBased?: boolean;
}

type ROWBOATNode = Node<ROWBOATNodeData>;
type ROWBOATEdge = Edge<ROWBOATEdgeData>;

interface AgentPropertyPanelProps {
  node: ROWBOATNode;
  onUpdate: (data: Partial<ROWBOATNodeData>) => void;
  onClose: () => void;
  mcpServers: MCPServer[];
}



// ===== Enhanced WebSocket Service =====
class EnhancedROWBOATWebSocket {
  private ws: WebSocket | null = null;
  private reconnectAttempts = 0;
  private maxReconnectAttempts = 5;
  private reconnectDelay = 1000;
  private listeners: Map<string, Set<Function>> = new Map();
  private authToken: string | null = null;
  private workflowId: string | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private intentionalClose = false;

  constructor(private baseUrl: string = '') {
    this.baseUrl = baseUrl || process.env.NEXT_PUBLIC_ROWBOAT_API_URL || 'ws://localhost:9000';
    console.log('WebSocket service initialized with baseUrl:', this.baseUrl);
  }

  setAuthToken(token: string) {
    this.authToken = token;
    console.log('Auth token set');
  }

  connect(workflowId: string) {
    // Cancel any pending reconnect from a previous connection
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.intentionalClose = false;

    // Close existing connection if any
    if (this.ws && this.ws.readyState < 2) {
      this.intentionalClose = true;
      this.ws.close();
    }

    const wsUrl = `${this.baseUrl.replace('http', 'ws')}/rowboat/ws/${workflowId}`;

    console.log('Attempting WebSocket connection to:', wsUrl);

    try {
      const urlWithAuth = this.authToken
        ? `${wsUrl}?token=${encodeURIComponent(this.authToken)}`
        : wsUrl;

      this.ws = new WebSocket(urlWithAuth);

      this.ws.onopen = () => {
        console.log('TCS BaNCS Swarm WebSocket connected');
        this.reconnectAttempts = 0;
        this.emit('connected', {});
      };

      this.ws.onmessage = (event) => {
        console.log('WebSocket message received:', event.data);
        try {
          const data = JSON.parse(event.data);
          this.handleMessage(data);
        } catch (error) {
          console.error('Failed to parse WebSocket message:', error);
        }
      };

      this.ws.onerror = (error) => {
        if (this.intentionalClose) return; // Suppress errors from intentional close
        console.error('WebSocket error details:', {
          error,
          readyState: this.ws?.readyState,
          url: wsUrl,
          hasToken: !!this.authToken
        });
        this.emit('error', error);
      };

      this.ws.onclose = (event) => {
        console.log('WebSocket disconnected:', {
          code: event.code,
          reason: event.reason,
          wasClean: event.wasClean
        });
        if (this.intentionalClose) {
          this.intentionalClose = false;
          return; // Don't reconnect or emit for intentional closes
        }
        this.emit('disconnected', {});
        if (!event.wasClean && event.code !== 1000) {
          this.attemptReconnect(workflowId);
        }
      };
    } catch (error) {
      console.error('Failed to create WebSocket:', error);
      this.emit('error', error);
    }
  }

  private handleMessage(data: any) {
    const { type, ...restData } = data;
    
    switch (type) {
      case 'agent_message':
        this.emit('agent_message', restData);
        break;
      case 'agent_status':
        this.emit('agent_status', restData);
        break;
      case 'execution_complete':
        this.emit('execution_complete', restData);
        break;
      case 'error':
        this.emit('error', restData);
        break;
      default:
        this.emit(type, restData);
    }
  }

  private attemptReconnect(workflowId: string) {
    if (this.reconnectAttempts < this.maxReconnectAttempts) {
      this.reconnectAttempts++;
      this.reconnectTimer = setTimeout(() => {
        this.reconnectTimer = null;
        console.log(`Attempting to reconnect... (${this.reconnectAttempts}/${this.maxReconnectAttempts})`);
        this.connect(workflowId);
      }, this.reconnectDelay * this.reconnectAttempts);
    }
  }

  send(data: any) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(data));
    } else {
      console.error('WebSocket is not connected, readyState:', this.ws?.readyState);
    }
  }

  disconnect() {
    // Cancel any pending reconnect
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.intentionalClose = true;
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
  }

  on(event: string, callback: Function) {
    if (!this.listeners.has(event)) {
      this.listeners.set(event, new Set());
    }
    this.listeners.get(event)?.add(callback);
  }

  off(event: string, callback: Function) {
    this.listeners.get(event)?.delete(callback);
  }

  removeAllListeners() {
    this.listeners.clear();
  }

  private emit(event: string, data: any) {
    this.listeners.get(event)?.forEach(callback => callback(data));
  }
}

// ===== Enhanced API Service =====
class EnhancedROWBOATApiService {
  public baseUrl: string;
  private apiKey?: string;

  constructor(baseUrl?: string, apiKey?: string) {
    this.baseUrl = baseUrl || process.env.NEXT_PUBLIC_ROWBOAT_API_URL || process.env.NEXT_PUBLIC_API_URL || 'http://localhost:9000';
    this.apiKey = apiKey || process.env.NEXT_PUBLIC_ROWBOAT_API_KEY;
  }

  public getHeaders() {
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
    };
    if (this.apiKey) {
      headers['Authorization'] = `Bearer ${this.apiKey}`;
    }
    return headers;
  }

  async *createWorkflowFromDescriptionStream(
    description: string,
    context?: Record<string, any>
  ): AsyncGenerator<StreamEvent> {
    try {
      const response = await fetch(`${this.baseUrl}/rowboat/workflows/from-description/stream`, {
        method: 'POST',
        headers: this.getHeaders(),
        body: JSON.stringify({ description, context }),
      });

      if (!response.ok) {
        console.warn('Streaming endpoint not available, falling back to standard creation');
        const workflow = await this.createWorkflowFromDescription(description);
        yield { 
          type: 'progress', 
          data: { 
            message: 'Creating workflow (non-streaming mode)...', 
            progress: 50 
          } 
        };
        yield { 
          type: 'complete', 
          data: { 
            workflow_id: workflow.name || workflow.metadata?.workflow_id || 'unknown',
            summary: {
              agents: workflow.agents.length,
              tools: 0,
              edges: workflow.edges.length
            }
          } 
        };
        return;
      }

      const reader = response.body?.getReader();
      if (!reader) throw new Error('No reader available');

      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            try {
              const event = JSON.parse(line.slice(6));
              yield event;
            } catch (e) {
              console.error('Failed to parse SSE event:', e);
            }
          } else if (line.startsWith('event: ')) {
            const eventType = line.slice(7);
            const dataLine = lines.shift();
            if (dataLine?.startsWith('data: ')) {
              try {
                const data = JSON.parse(dataLine.slice(6));
                yield { type: eventType as any, data };
              } catch (e) {
                console.error('Failed to parse named event data:', e);
              }
            }
          }
        }
      }
    } catch (error) {
      console.error('Stream creation error:', error);
      yield* this.mockStreamingCreation(description);
    }
  }

  private async *mockStreamingCreation(description: string): AsyncGenerator<StreamEvent> {
    yield { type: 'progress', data: { message: 'Analyzing requirements...', progress: 20 } };
    await new Promise(resolve => setTimeout(resolve, 500));
    
    yield { type: 'agent', data: { name: 'coordinator', role: 'coordinator', instructions: 'Coordinate the workflow' } };
    yield { type: 'progress', data: { message: 'Creating coordinator agent...', progress: 40 } };
    await new Promise(resolve => setTimeout(resolve, 500));
    
    yield { type: 'agent', data: { name: 'specialist', role: 'specialist', instructions: 'Process specialized tasks' } };
    yield { type: 'progress', data: { message: 'Creating specialist agent...', progress: 60 } };
    await new Promise(resolve => setTimeout(resolve, 500));
    
    yield { type: 'tool', data: { name: 'data_processor', agent: 'specialist' } };
    yield { type: 'progress', data: { message: 'Adding tools...', progress: 80 } };
    await new Promise(resolve => setTimeout(resolve, 500));
    
    yield { type: 'edge', data: { from_agent: 'coordinator', to_agent: 'specialist', isMentionBased: true } };
    yield { type: 'progress', data: { message: 'Connecting agents...', progress: 90 } };
    await new Promise(resolve => setTimeout(resolve, 500));
    
    yield { 
      type: 'complete', 
      data: { 
        workflow_id: `workflow-${Date.now()}`,
        summary: { agents: 2, tools: 3, edges: 1 }
      } 
    };
  }

  async callCopilotStructured(description: string, workflow: any): Promise<any> {
    const response = await fetch(`${this.baseUrl}/rowboat/copilot/structured`, {
      method: 'POST',
      headers: this.getHeaders(),
      body: JSON.stringify({ description, workflow }),
    });
    
    if (!response.ok) {
      throw new Error('Failed to call copilot structured API');
    }
    
    return response.json();
  }

  async createWorkflowFromDescription(description: string, context?: Record<string, any>): Promise<WorkflowDefinition> {
    try {
      const response = await fetch(`${this.baseUrl}/rowboat/workflows/from-description`, {
        method: 'POST',
        headers: this.getHeaders(),
        body: JSON.stringify({ description, context }),
      });
      if (!response.ok) throw new Error('Failed to create workflow');
      return response.json();
    } catch (error) {
      return {
        name: 'Mock Workflow',
        description: description,
        agents: [
          { name: 'coordinator', role: 'coordinator', instructions: 'Coordinate tasks' },
          { name: 'worker', role: 'specialist', instructions: 'Execute tasks' }
        ],
        edges: [{ from_agent: 'coordinator', to_agent: 'worker' }],
        entry_point: 'coordinator',
        metadata: {}
      };
    }
  }

  async listWorkflows(): Promise<WorkflowDefinition[]> {
    try {
      const response = await fetch(`${this.baseUrl}/rowboat/workflows`, {
        headers: this.getHeaders(),
      });
      if (!response.ok) {
        console.warn('Failed to list workflows, returning empty array');
        return [];
      }
      
      const data = await response.json();
      return data.workflows || [];
    } catch (error) {
      console.error('Failed to list workflows:', error);
      return [];
    }
  }

  async getWorkflow(workflowId: string): Promise<WorkflowDefinition> {
    try {
      const response = await fetch(`${this.baseUrl}/rowboat/workflows/${workflowId}`, {
        headers: this.getHeaders(),
      });
      if (!response.ok) {
        console.warn('Failed to get workflow details, using basic structure');
        return {
          name: workflowId,
          description: 'Workflow created via TCS BaNCS Swarm Studio',
          agents: [],
          edges: [],
          entry_point: '',
          metadata: { workflow_id: workflowId }
        };
      }
      return response.json();
    } catch (error) {
      console.error('Failed to get workflow:', error);
      return {
        name: workflowId,
        description: 'Workflow created via TCS BaNCS Swarm Studio',
        agents: [],
        edges: [],
        entry_point: '',
        metadata: { workflow_id: workflowId }
      };
    }
  }

  async createWorkflow(workflow: WorkflowDefinition): Promise<WorkflowDefinition> {
    const response = await fetch(`${this.baseUrl}/rowboat/workflows`, {
      method: 'POST',
      headers: this.getHeaders(),
      body: JSON.stringify(workflow),
    });

    if (!response.ok) {
      throw new Error('Failed to create workflow');
    }
    return response.json();
  }

  async updateWorkflow(workflowId: string, workflow: WorkflowDefinition): Promise<void> {
    const response = await fetch(`${this.baseUrl}/rowboat/workflows/${encodeURIComponent(workflowId)}`, {
      method: 'PUT',
      headers: this.getHeaders(),
      body: JSON.stringify(workflow),
    });
    
    if (!response.ok) {
      throw new Error('Failed to update workflow');
    }
  }

  async executeWorkflow(workflowId: string, input: string): Promise<any> {
    const response = await fetch(`${this.baseUrl}/rowboat/workflows/${workflowId}/execute`, {
      method: 'POST',
      headers: this.getHeaders(),
      body: JSON.stringify({ input, stream: false }),
    });
    if (!response.ok) throw new Error('Failed to execute workflow');
    return response.json();
  }

  async *executeWorkflowStream(workflowId: string, input: string): AsyncGenerator<any> {
    try {
      const response = await fetch(`${this.baseUrl}/rowboat/workflows/${workflowId}/execute`, {
        method: 'POST',
        headers: this.getHeaders(),
        body: JSON.stringify({ input, stream: true }),
      });

      if (!response.ok || !response.body) {
        throw new Error('Failed to execute workflow');
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            try {
              const event = JSON.parse(line.slice(6));
              yield event;
            } catch (e) {
              console.error('Failed to parse execution event:', e);
            }
          }
        }
      }
    } catch (error) {
      console.error('Execution stream error:', error);
      throw error;
    }
  }

  async testWorkflow(workflowId: string, testInput: string): Promise<any> {
    try {
      const response = await fetch(`${this.baseUrl}/rowboat/workflows/${workflowId}/test`, {
        method: 'POST',
        headers: this.getHeaders(),
        body: JSON.stringify({ test_input: testInput }),
      });
      if (!response.ok) throw new Error('Failed to test workflow');
      return response.json();
    } catch (error) {
      return {
        success: true,
        trace: [
          { agent: 'coordinator', action: 'Received input', output: 'Processing request...' },
          { agent: 'specialist', action: 'Executing task', output: 'Task completed successfully' },
        ],
      };
    }
  }

  async getVisualization(workflowId: string): Promise<WorkflowVisualization> {
    try {
      console.log(`Fetching visualization for workflow: ${workflowId}`);
      const encodedWorkflowId = encodeURIComponent(workflowId);
      const url = `${this.baseUrl}/rowboat/workflows/${encodedWorkflowId}/visualization`;
      console.log('Visualization URL:', url);
      
      const response = await fetch(url, {
        headers: this.getHeaders(),
      });
      
      console.log('Visualization response status:', response.status);
      
      const text = await response.text();
      console.log('Raw response:', text);
      
      let data;
      try {
        data = JSON.parse(text);
      } catch (e) {
        console.error('Failed to parse visualization response:', e);
        throw new Error('Invalid JSON response from visualization endpoint');
      }
      
      if (data.error) {
        console.error('Backend error:', data.error);
        
        if (data.error === 'Workflow not found') {
          console.log('Workflow not found, returning empty visualization');
          return { nodes: [], edges: [], metadata: {} };
        }
        
        throw new Error(data.error);
      }
      
      console.log('Parsed visualization data:', data);
      
      if (!data || typeof data !== 'object') {
        console.error('Invalid visualization data structure:', data);
        return { nodes: [], edges: [], metadata: {} };
      }
      
      if (data.visualization) {
        data = data.visualization;
      }
      
      const visualization: WorkflowVisualization = {
        nodes: Array.isArray(data.nodes) ? data.nodes : [],
        edges: Array.isArray(data.edges) ? data.edges : [],
        metadata: data.metadata || {}
      };
      
      console.log('Final visualization object:', visualization);
      
      return visualization;
    } catch (error) {
      console.error('Failed to get visualization:', error);
      return { nodes: [], edges: [], metadata: {} };
    }
  }

  async getWorkflowMetrics(workflowId: string, startDate?: Date, endDate?: Date): Promise<any> {
    try {
      const params = new URLSearchParams();
      if (startDate) params.append('start_date', startDate.toISOString());
      if (endDate) params.append('end_date', endDate.toISOString());
      
      const response = await fetch(`${this.baseUrl}/rowboat/workflows/${workflowId}/metrics?${params}`, {
        headers: this.getHeaders(),
      });
      
      if (!response.ok) {
        console.warn('Metrics endpoint not available, returning default metrics');
        return {
          workflow_id: workflowId,
          total_executions: 0,
          successful_executions: 0,
          failed_executions: 0,
          avg_duration: 0,
          success_rate: 0,
          execution_history: [],
          agent_metrics: {},
          time_range: {
            start: startDate?.toISOString() || null,
            end: endDate?.toISOString() || null
          }
        };
      }
      
      return response.json();
    } catch (error) {
      console.error('Failed to get metrics:', error);
      return {
        workflow_id: workflowId,
        total_executions: 0,
        successful_executions: 0,
        failed_executions: 0,
        avg_duration: 0,
        success_rate: 0,
        error: (error as Error).message
      };
    }
  }

  async getMCPServers(): Promise<MCPServer[]> {
    try {
      const response = await fetch(`${this.baseUrl}/rowboat/mcp/servers`, {
        headers: this.getHeaders(),
      });
      
      if (response.ok) {
        const data = await response.json();
        return data.servers || [];
      }
      
      console.warn('Failed to get MCP servers from backend, checking directly...');
      return this.checkMCPServersDirectly();
      
    } catch (error) {
      console.error('Failed to get MCP servers:', error);
      return this.checkMCPServersDirectly();
    }
  }

  private async checkMCPServersDirectly(): Promise<MCPServer[]> {
    const servers: MCPServer[] = [];
    
    if (process.env.NEXT_PUBLIC_MCP_BASE_URL) {
      try {
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 2000);
        
        const response = await fetch(`${process.env.NEXT_PUBLIC_MCP_BASE_URL}/health`, {
          headers: {
            'Authorization': `Bearer ${process.env.NEXT_PUBLIC_MCP_API_KEY}`,
          },
          signal: controller.signal
        });
        
        clearTimeout(timeoutId);
        
        servers.push({
          name: 'mcp_base_server',
          url: process.env.NEXT_PUBLIC_MCP_BASE_URL,
          tools: ['list_banking_apis', 'get_api_structure', 'invoke_banking_api'],
          status: response.ok ? 'connected' : 'disconnected'
        });
      } catch (error) {
        servers.push({
          name: 'mcp_base_server',
          url: process.env.NEXT_PUBLIC_MCP_BASE_URL,
          tools: ['list_banking_apis', 'get_api_structure', 'invoke_banking_api'],
          status: 'error',
          error: (error as Error).message
        });
      }
    }
    
    if (process.env.NEXT_PUBLIC_MCP_SSE_ENDPOINT) {
      servers.push({
        name: 'mcp_sse_server',
        url: process.env.NEXT_PUBLIC_MCP_SSE_ENDPOINT,
        tools: ['event_stream', 'real_time_updates'],
        status: 'connected'
      });
    }
    
    return servers;
  }

  async getMCPStatus(): Promise<any> {
    try {
      const response = await fetch(`${this.baseUrl}/rowboat/mcp/status`, {
        headers: this.getHeaders(),
      });
      
      if (!response.ok) {
        return {
          mcp_enabled: false,
          connection_status: 'disconnected',
          available_tools: [],
          error: 'Failed to get MCP status'
        };
      }
      
      return response.json();
    } catch (error) {
      return {
        mcp_enabled: false,
        connection_status: 'disconnected',
        available_tools: [],
        error: (error as Error).message
      };
    }
  }

  async suggestTools(agentRole: string, instructions: string): Promise<string[]> {
    const suggestions: Record<string, string[]> = {
      researcher: ['web_search', 'document_parser', 'mcp:research_server:deep_search'],
      analyzer: ['data_analyzer', 'chart_generator', 'mcp:analytics_server:analyze'],
      writer: ['markdown_formatter', 'grammar_checker', 'mcp:writing_server:enhance'],
      coordinator: ['task_router', 'status_tracker', 'mcp:workflow_server:coordinate'],
      specialist: ['data_processor', 'api_caller', 'database_query'],
      reviewer: ['quality_checker', 'approval_tool', 'feedback_generator'],
    };
    return suggestions[agentRole] || ['generic_tool'];
  }
}

// 2. Create custom edge components with better styling (add around line 1960, before your component)
const CustomEdge: React.FC<EdgeProps> = ({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  style = {},
  data,
  markerEnd,
}) => {
  // Use smooth step for better routing around nodes
  const [edgePath, labelX, labelY] = getSmoothStepPath({
    sourceX,
    sourceY,
    sourcePosition,
    targetX,
    targetY,
    targetPosition,
    borderRadius: 20,
    offset: 30, // Add offset to avoid overlapping with nodes
  });

  // Determine edge color based on type
  const edgeColor = data?.isMentionBased 
    ? '#10b981' // Green for mentions
    : data?.condition 
    ? '#f59e0b' // Orange for conditional
    : '#9ca3af'; // Light gray for normal (visible on dark background)

  return (
    <>
      <BaseEdge 
        path={edgePath} 
        markerEnd={markerEnd}
        style={{
          ...style,
          stroke: edgeColor,
          strokeWidth: 2,
          strokeDasharray: data?.isMentionBased ? '5,5' : '0',
        }}
      />
      {data?.label && (
        <EdgeLabelRenderer>
          <div
            style={{
              position: 'absolute',
              transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
              fontSize: 11,
              fontWeight: 500,
              background: '#1e1e1e',
              color: '#fff',
              padding: '2px 6px',
              borderRadius: '4px',
              border: `1px solid ${edgeColor}`,
            }}
            className="nodrag nopan"
          >
            {data.label}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  );
};


// ===== Enhanced Agent Node Component =====
const EnhancedAgentNode: React.FC<NodeProps> = ({ data, isConnectable, selected }) => {
  
  // Add null checks and default values
  const nodeData = {
    name: data?.name || 'Unnamed',
    label: data?.label || data?.name || 'Unnamed',
    role: data?.role || 'custom',
    status: data?.status || 'idle',
    model: data?.model || '',
    outputVisibility: data?.outputVisibility || 'user_facing',
    tools: data?.tools || [],
    connectedAgents: data?.connectedAgents || [],
    instructions: data?.instructions || '',
    ...data // Spread to preserve any additional properties
  };

  console.log('AgentNode data:', nodeData);
  
  const roleColors: Record<string, string> = {
    coordinator: '#3b82f6',
    researcher: '#10b981',
    analyzer: '#f59e0b',
    writer: '#8b5cf6',
    specialist: '#ef4444',
    reviewer: '#6366f1',
    customer_support: '#ec4899',
    generic: '#6b7280',
    custom: '#6b7280',
  };

  const bgColor = roleColors[nodeData.role] || '#6b7280';
  const status = nodeData.status || 'idle';

  const statusIcons: Record<string, React.ReactNode> = {
    idle: null,
    thinking: <Brain className="animate-pulse" size={14} />,
    executing: <Zap className="animate-spin" size={14} />,
    error: <XCircle size={14} />,
    complete: <CheckCircle size={14} />,
  };

  const statusColors: Record<string, string> = {
    idle: 'transparent',
    thinking: '#f59e0b',
    executing: '#3b82f6',
    error: '#ef4444',
    complete: '#10b981',
  };

  const controlTypeBadges: Record<string, { color: string; text: string }> = {
    retain: { color: 'rgba(59, 130, 246, 0.2)', text: 'Retain' },
    relinquish_to_parent: { color: 'rgba(239, 68, 68, 0.2)', text: 'Relinquish' },
    relinquish_to_start: { color: 'rgba(16, 185, 129, 0.2)', text: 'Start Agent' },
  };

  const roleIcons: Record<string, React.ReactNode> = {
    coordinator: <Network size={16} />,
    researcher: <Globe size={16} />,
    analyzer: <BarChart3 size={16} />,
    writer: <FileText size={16} />,
    specialist: <Code size={16} />,
    reviewer: <CheckCircle size={16} />,
    custom: <Cpu size={16} />,
  };

  const isExecuting = status === 'executing' || status === 'thinking';

  return (
    <div
      style={{
        background: '#1e1e1e',
        border: `2px solid ${selected ? '#0b57d0' : bgColor}`,
        borderRadius: '12px',
        minWidth: '180px',
        maxWidth: '220px',
        boxShadow: selected 
          ? '0 0 0 2px rgba(11, 87, 208, 0.3), 0 4px 12px rgba(0, 0, 0, 0.3)' 
          : '0 2px 8px rgba(0, 0, 0, 0.2)',
        transition: 'all 0.2s ease',
        position: 'relative',
        overflow: 'visible',
      }}
    >
      {isExecuting && (
        <div
          style={{
            position: 'absolute',
            top: -8,
            right: -8,
            width: 16,
            height: 16,
            background: '#0b57d0',
            borderRadius: '50%',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            boxShadow: '0 2px 8px rgba(11, 87, 208, 0.4)',
          }}
        >
          <div
            style={{
              width: 8,
              height: 8,
              background: 'white',
              borderRadius: '50%',
              animation: 'pulse 1.5s ease-in-out infinite',
            }}
          />
        </div>
      )}

      <Handle
        type="target"
        position={Position.Left}
        style={{
          background: bgColor,
          width: 12,
          height: 12,
          border: '2px solid #1e1e1e',
          left: -6,
        }}
        isConnectable={isConnectable}
      />

      <div
        style={{
          background: bgColor,
          padding: '8px 12px',
          borderRadius: '10px 10px 0 0',
          display: 'flex',
          alignItems: 'center',
          gap: '8px',
        }}
      >
        <div style={{ color: 'white', opacity: 0.9 }}>
          {roleIcons[nodeData.role] || roleIcons.custom}
        </div>
        <span
          style={{
            color: 'white',
            fontSize: '13px',
            fontWeight: 600,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {nodeData.name || nodeData.label || 'Unnamed'}
        </span>
      </div>

      <div style={{ padding: '10px 12px' }}>
        {nodeData.model && (
          <div
            style={{
              fontSize: '11px',
              color: '#9aa0a6',
              marginBottom: '8px',
              display: 'flex',
              alignItems: 'center',
              gap: '4px',
            }}
          >
            <Cpu size={10} />
            <span>{nodeData.model.split('/').pop()}</span>
          </div>
        )}

        {nodeData.outputVisibility && (
          <div
            style={{
              fontSize: '10px',
              padding: '3px 8px',
              backgroundColor: nodeData.outputVisibility === 'internal' ? '#2e2e2e' : bgColor + '20',
              color: nodeData.outputVisibility === 'internal' ? '#9aa0a6' : bgColor,
              borderRadius: '4px',
              display: 'inline-flex',
              alignItems: 'center',
              gap: '4px',
              marginBottom: '8px',
              border: `1px solid ${bgColor}30`,
            }}
          >
            {nodeData.outputVisibility === 'internal' ? <EyeOff size={10} /> : <Eye size={10} />}
            {nodeData.outputVisibility}
          </div>
        )}

        {nodeData.tools && nodeData.tools.length > 0 && (
          <div
            style={{
              fontSize: '11px',
              color: '#9aa0a6',
              display: 'flex',
              alignItems: 'center',
              gap: '4px',
            }}
          >
            <Terminal size={10} />
            <span>{nodeData.tools.length} tools</span>
          </div>
        )}

        {nodeData.connectedAgents && nodeData.connectedAgents.length > 0 && (
          <div
            style={{
              fontSize: '11px',
              color: '#9aa0a6',
              marginTop: '4px',
              display: 'flex',
              alignItems: 'center',
              gap: '4px',
            }}
          >
            <Network size={10} />
            <span>{nodeData.connectedAgents.length} connections</span>
          </div>
        )}
      </div>

      <Handle
        type="source"
        position={Position.Right}
        style={{
          background: bgColor,
          width: 12,
          height: 12,
          border: '2px solid #1e1e1e',
          right: -6,
        }}
        isConnectable={isConnectable}
      />
    </div>
  );
};

// ===== MCP Status Indicator Component =====
const MCPStatusIndicator: React.FC = () => {
  const [mcpStatus, setMcpStatus] = useState<'checking' | 'connected' | 'partial' | 'disconnected'>('checking');
  const [showDetails, setShowDetails] = useState(false);
  const [mcpServers, setMcpServers] = useState<MCPServer[]>([]);
  const api = useMemo(() => new EnhancedROWBOATApiService(), []);

  useEffect(() => {
    const checkMCPStatus = async () => {
      try {
        const [status, servers] = await Promise.all([
          api.getMCPStatus(),
          api.getMCPServers()
        ]);
        
        setMcpServers(servers);
        
        if (status.connection_status === 'connected') {
          setMcpStatus('connected');
        } else if (status.mcp_enabled) {
          setMcpStatus('partial');
        } else {
          setMcpStatus('disconnected');
        }
      } catch (error) {
        console.error('Failed to check MCP status:', error);
        setMcpStatus('disconnected');
      }
    };

    checkMCPStatus();
    const interval = setInterval(checkMCPStatus, 30000);

    return () => clearInterval(interval);
  }, [api]);

  const statusColors = {
    connected: 'bg-green-500',
    partial: 'bg-yellow-500',
    disconnected: 'bg-red-500',
    checking: 'bg-muted-foreground'
  };

  const statusIcons = {
    connected: <Wifi className="size-4" />,
    partial: <WifiOff className="size-4" />,
    disconnected: <WifiOff className="size-4" />,
    checking: <Loader2 className="size-4 animate-spin" />
  };

  return (
    <div className="relative">
      <button
        onClick={() => setShowDetails(!showDetails)}
        className="flex items-center gap-2 px-3 py-1.5 bg-muted rounded-lg hover:bg-white/[0.08] transition-colors"
      >
        <div className={`w-2 h-2 rounded-full ${statusColors[mcpStatus]}`} />
        <span className="text-sm font-medium">MCP</span>
        {statusIcons[mcpStatus]}
        <ChevronDown className={`size-3 transition-transform ${showDetails ? 'rotate-180' : ''}`} />
      </button>

      {showDetails && (
        <div className="absolute top-full right-0 mt-2 w-80 bg-card rounded-lg shadow-lg border border-border p-4 z-50">
          <h4 className="font-semibold mb-3 flex items-center gap-2">
            <Server className="size-4" />
            MCP Server Status
          </h4>
          
          <div className="space-y-2">
            {mcpServers.length > 0 ? (
              mcpServers.map((server) => (
                <div key={server.name} className="flex items-center justify-between p-2 bg-muted rounded">
                  <div className="flex items-center gap-2">
                    <div className={`w-2 h-2 rounded-full ${
                      server.status === 'connected' ? 'bg-green-500' :
                      server.status === 'available' ? 'bg-yellow-500' :
                      server.status === 'error' ? 'bg-red-500' : 'bg-muted-foreground'
                    }`} />
                    <span className="text-sm font-medium">{server.name}</span>
                  </div>
                  <div className="flex items-center gap-1">
                    <span className="text-xs text-muted-foreground">{server.tools.length} tools</span>
                    {server.error && (
                      <span className="text-xs text-red-500" title={server.error}>
                        <AlertCircle className="size-3" />
                      </span>
                    )}
                  </div>
                </div>
              ))
            ) : (
              <p className="text-sm text-muted-foreground">No MCP servers configured</p>
            )}
          </div>

          <div className="mt-3 pt-3 border-t border-border">
            <p className="text-xs text-muted-foreground">
              Status: {mcpStatus === 'connected' ? 'All systems operational' :
                       mcpStatus === 'partial' ? 'Some servers unavailable' :
                       mcpStatus === 'disconnected' ? 'No connection' : 'Checking...'}
            </p>
          </div>
        </div>
      )}
    </div>
  );
};

// ===== MCP Tool Selector Component =====
const MCPToolSelector: React.FC<{ 
  selectedTools: string[], 
  onToolsChange: (tools: string[]) => void 
}> = ({ selectedTools, onToolsChange }) => {
  const [mcpServers, setMcpServers] = useState<MCPServer[]>([]);
  const [loading, setLoading] = useState(true);
  const api = useMemo(() => new EnhancedROWBOATApiService(), []);

  useEffect(() => {
    const loadMCPServers = async () => {
      try {
        const servers = await api.getMCPServers();
        setMcpServers(servers);
      } catch (error) {
        console.error('Failed to load MCP servers:', error);
      } finally {
        setLoading(false);
      }
    };
    loadMCPServers();
  }, [api]);

  if (loading) {
    return (
      <div className="flex items-center justify-center p-4">
        <Loader2 className="size-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 mb-2">
        <Server className="size-4 text-muted-foreground" />
        <span className="font-medium">MCP Tools</span>
      </div>
      
      {mcpServers.length === 0 ? (
        <p className="text-sm text-muted-foreground italic">No MCP servers available</p>
      ) : (
        mcpServers.map(server => (
          <div key={server.name} className="border rounded-lg p-3 bg-muted">
            <div className="flex items-center gap-2 mb-2">
              <div className={`w-2 h-2 rounded-full ${
                server.status === 'connected' ? 'bg-green-500' : 
                server.status === 'error' ? 'bg-red-500' : 'bg-muted-foreground'
              }`} />
              <span className="font-medium text-sm">{server.name}</span>
              <span className="text-xs text-muted-foreground">({server.status})</span>
            </div>
            
            {server.status === 'connected' ? (
              <div className="grid grid-cols-2 gap-2">
                {server.tools.map(tool => {
                  const toolId = `mcp:${server.name}:${tool}`;
                  return (
                    <label key={tool} className="flex items-center gap-2 text-sm cursor-pointer hover:bg-background p-1 rounded">
                      <input
                        type="checkbox"
                        checked={selectedTools.includes(toolId)}
                        onChange={(e) => {
                          if (e.target.checked) {
                            onToolsChange([...selectedTools, toolId]);
                          } else {
                            onToolsChange(selectedTools.filter(t => t !== toolId));
                          }
                        }}
                        className="rounded border-input"
                      />
                      <span>{tool}</span>
                    </label>
                  );
                })}
              </div>
            ) : (
              <p className="text-xs text-muted-foreground italic">
                {server.error || 'Server not available'}
              </p>
            )}
          </div>
        ))
      )}
    </div>
  );
};

// ===== Workflow Test Panel Component =====
const WorkflowTestPanel: React.FC<{ workflowId: string }> = ({ workflowId }) => {
  const [testInput, setTestInput] = useState('');
  const [testResults, setTestResults] = useState<any>(null);
  const [isRunning, setIsRunning] = useState(false);
  const [showTrace, setShowTrace] = useState(false);
  const api = useMemo(() => new EnhancedROWBOATApiService(), []);

  const runTest = async () => {
    if (!testInput.trim()) return;
    
    setIsRunning(true);
    setTestResults(null);
    
    try {
      const results = await api.testWorkflow(workflowId, testInput);
      setTestResults(results);
      setShowTrace(true);
    } catch (error) {
      setTestResults({
        success: false,
        error: (error as Error).message
      });
    } finally {
      setIsRunning(false);
    }
  };

  return (
    <div className="bg-background p-4 rounded-lg">
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-white font-semibold flex items-center gap-2">
          <Play className="size-4" />
          Test Workflow
        </h3>
        {testResults && (
          <button
            onClick={() => setShowTrace(!showTrace)}
            className="text-sm text-muted-foreground hover:text-white transition-colors"
          >
            {showTrace ? 'Hide' : 'Show'} Trace
          </button>
        )}
      </div>
      
      <div className="flex gap-2">
        <input 
          value={testInput}
          onChange={(e) => setTestInput(e.target.value)}
          onKeyPress={(e) => e.key === 'Enter' && runTest()}
          placeholder="Enter test input..."
          className="flex-1 p-2 bg-secondary text-white rounded border border-white/[0.06] focus:border-blue-500 focus:outline-none"
          disabled={isRunning}
        />
        <button 
          onClick={runTest} 
          disabled={isRunning || !testInput.trim()}
          className="px-4 py-2 bg-blue-500 text-white rounded hover:bg-blue-600 disabled:bg-secondary disabled:cursor-not-allowed transition-colors flex items-center gap-2"
        >
          {isRunning ? (
            <>
              <Loader2 className="size-4 animate-spin" />
              Running...
            </>
          ) : (
            <>
              <Play className="size-4" />
              Run Test
            </>
          )}
        </button>
      </div>
      
      {testResults && (
        <div className="mt-4">
          <div className="flex items-center gap-2 mb-2">
            {testResults.success ? (
              <CheckCircle className="text-green-500 size-5" />
            ) : (
              <XCircle className="text-red-500 size-5" />
            )}
            <span className="text-white font-medium">
              Test {testResults.success ? 'Passed' : 'Failed'}
            </span>
          </div>
          
          {showTrace && testResults.trace && (
            <div className="space-y-2 max-h-60 overflow-y-auto scrollbar-thin">
              {testResults.trace.map((step: any, i: number) => (
                <div key={i} className="bg-secondary p-3 rounded-lg">
                  <div className="flex items-center gap-2 mb-1">
                    <span className="text-blue-400 font-medium">{step.agent}</span>
                    <span className="text-muted-foreground text-sm">→</span>
                    <span className="text-muted-foreground text-sm">{step.action}</span>
                  </div>
                  <div className="text-muted-foreground text-sm pl-4">{step.output}</div>
                </div>
              ))}
            </div>
          )}
          
          {testResults.error && (
            <div className="bg-red-900/20 border border-red-500/50 rounded p-3 mt-2">
              <p className="text-red-400 text-sm">{testResults.error}</p>
            </div>
          )}
        </div>
      )}
    </div>
  );
};



// ===== Streaming Workflow Builder Component =====
interface StreamingWorkflowBuilderProps {
  onWorkflowCreated?: (workflow: WorkflowDefinition) => void;
  builderMode?: 'natural-language' | 'structured' | 'both';
  enableStructuredBuilder?: boolean;
}

const StreamingWorkflowBuilder: React.FC<StreamingWorkflowBuilderProps> = ({  
  onWorkflowCreated,
  builderMode = 'both',
  enableStructuredBuilder = true
}) => {
  const [description, setDescription] = useState('');
  const [isBuilding, setIsBuilding] = useState(false);
  const [createdWorkflow, setCreatedWorkflow] = useState<WorkflowDefinition | null>(null);
  const [streamEvents, setStreamEvents] = useState<StreamEvent[]>([]);
  const [buildProgress, setBuildProgress] = useState(0);
  const api = useMemo(() => new EnhancedROWBOATApiService(), []);
  const [activeBuilder, setActiveBuilder] = useState<'natural-language' | 'structured'>('natural-language');
  const buildWorkflow = async () => {
    if (!description.trim()) return;
    
    setIsBuilding(true);
    setStreamEvents([]);
    setBuildProgress(0);
    setCreatedWorkflow(null);
    
    try {
      const events: StreamEvent[] = [];
      
      for await (const event of api.createWorkflowFromDescriptionStream(description)) {
        events.push({ ...event, timestamp: Date.now() });
        setStreamEvents([...events]);
        
        if (event.type === 'progress' && event.data.progress) {
          setBuildProgress(event.data.progress);
        }
        
        if (event.type === 'complete' && event.data.workflow_id) {
          const workflow = await api.getWorkflow(event.data.workflow_id);
          setCreatedWorkflow(workflow);
          onWorkflowCreated?.(workflow);
        }
      }
      
      setDescription('');
    } catch (error) {
      console.error('Failed to build workflow:', error);
      alert('Failed to build workflow. Please try again.');
    } finally {
      setIsBuilding(false);
      setBuildProgress(0);
    }
  };

    // Add copilot API handler
  const copilotApi = useCallback(async (
    description: string,
    workflow: any
  ): Promise<{ response: any[] }> => {
    return api.callCopilotStructured(description, workflow);
  }, [api]);

    // Add structured workflow complete handler
  // Create structured workflow with full agent config (tools, connected_agents, edges)
  const handleStructuredWorkflowComplete = useCallback(async (workflow: Workflow) => {
    // Generate edges from connectedAgents relationships
    const edges: Array<{ from_agent: string; to_agent: string; condition?: string }> = [];
    for (const agent of workflow.agents) {
      if (agent.connectedAgents) {
        for (const target of agent.connectedAgents) {
          edges.push({ from_agent: agent.name, to_agent: target });
        }
      }
    }

    const workflowDefinition: WorkflowDefinition = {
      name: workflow.name,
      description: `Structured workflow: ${workflow.name}`,
      agents: workflow.agents.map(agent => ({
        name: agent.name,
        role: agent.type === 'conversation' ? 'coordinator' :
              agent.type === 'post_process' ? 'specialist' :
              agent.type === 'escalation' ? 'reviewer' :
              'specialist',
        instructions: agent.instructions,
        tools: agent.tools || [],
        connected_agents: agent.connectedAgents || [],
        model: agent.model,
        output_visibility: agent.outputVisibility || 'user_facing',
        control_type: agent.controlType || 'retain',
      })),
      edges,
      entry_point: workflow.startAgent,
      metadata: {
        structured: true,
        prompts: workflow.prompts,
        tools: workflow.tools
      }
    };

    try {
      // Use createWorkflow (POST /workflows) — sends the full definition directly
      const createdWorkflow = await api.createWorkflow(workflowDefinition);

      // Now it exists in the backend
      onWorkflowCreated?.(createdWorkflow);
    } catch (error) {
      console.error('Failed to create workflow:', error);
    }
  }, [onWorkflowCreated, api]);

  return (
    <div className="rounded-lg border bg-card text-card-foreground shadow-sm p-6">
      <h2 className="text-2xl font-bold mb-4 flex items-center gap-2">
        <Sparkles className="text-yellow-500" />
        Describe Your Workflow
      </h2>
      
      <div className="space-y-4">
        <div>
          {builderMode === 'both' && enableStructuredBuilder && (
            <div className="flex gap-2 mb-4">
              <button
                onClick={() => setActiveBuilder('natural-language')}
                className={`px-4 py-2 rounded-lg transition-colors ${
                  activeBuilder === 'natural-language'
                    ? 'bg-blue-500 text-white'
                    : 'bg-secondary text-muted-foreground hover:bg-white/[0.08]'
                }`}
              >
                <div className="flex items-center gap-2">
                  <MessageSquare size={16} />
                  Natural Language
                </div>
              </button>
              <button
                onClick={() => setActiveBuilder('structured')}
                className={`px-4 py-2 rounded-lg transition-colors ${
                  activeBuilder === 'structured'
                    ? 'bg-blue-500 text-white'
                    : 'bg-secondary text-muted-foreground hover:bg-white/[0.08]'
                }`}
              >
                <div className="flex items-center gap-2">
                <Settings size={16} />
                  Step-by-Step
                </div>
              </button>
            </div>
          )}
          
          {(!enableStructuredBuilder || builderMode === 'natural-language' || 
            (builderMode === 'both' && activeBuilder === 'natural-language')) ? (
            <>
              <textarea
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Example: Create a customer support workflow that classifies incoming requests and routes them to billing or technical support agents based on the content..."
                className="flex min-h-[120px] w-full rounded border border-input bg-background px-3 py-2 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50 resize-none"
                rows={4}
              />
              
              <button
                onClick={buildWorkflow}
                disabled={isBuilding || !description.trim()}
                className="inline-flex items-center justify-center rounded text-sm font-medium ring-offset-background transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50 bg-primary text-primary-foreground hover:bg-primary/90 h-10 px-4 py-2 mt-4"
              >
                {isBuilding ? (
                  <>
                    <Loader2 className="mr-2 animate-spin" size={20} />
                    Building Workflow...
                  </>
                ) : (
                  <>
                    <Zap className="mr-2" size={20} />
                    Build Workflow
                  </>
                )}
              </button>

              {buildProgress > 0 && buildProgress < 100 && (
                <div className="w-full h-2 bg-muted rounded-full overflow-hidden mt-4">
                  <div 
                    className="h-full bg-primary transition-all duration-300"
                    style={{ width: `${buildProgress}%` }}
                  />
                </div>
              )}

              {streamEvents.length > 0 && (
                <div className="mt-4 bg-muted rounded-lg p-4 max-h-40 overflow-y-auto scrollbar-thin">
                  <h4 className="font-semibold mb-2 flex items-center gap-2">
                    <Activity size={16} />
                    Build Events
                  </h4>
                  <div className="space-y-1 text-sm">
                    {streamEvents.map((event, i) => (
                      <div key={i} className="flex items-start gap-2">
                        <span className="text-muted-foreground text-xs">
                          {event.timestamp ? new Date(event.timestamp).toLocaleTimeString() : ''}
                        </span>
                        <div className="flex-1">
                          {event.type === 'progress' && (
                            <span className="text-blue-400">
                              {event.data.message}
                            </span>
                          )}
                          {event.type === 'agent' && (
                            <span className="text-green-400">
                              Created agent: <strong>{event.data.name}</strong> ({event.data.role})
                            </span>
                          )}
                          {event.type === 'tool' && (
                            <span className="text-purple-400">
                              Added tool: {event.data.name} to {event.data.agent}
                            </span>
                          )}
                          {event.type === 'edge' && (
                            <span className="text-orange-400">
                              Connected: {event.data.from_agent} → {event.data.to_agent}
                            </span>
                          )}
                          {event.type === 'complete' && (
                            <span className="text-green-400 font-semibold">
                              Workflow created successfully!
                            </span>
                          )}
                          {event.type === 'error' && (
                            <span className="text-red-400">
                              Error: {event.data.error}
                            </span>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          ) : (
            <div className="bg-background rounded-lg p-6">
              <StructuredWorkflowBuilder
                onComplete={handleStructuredWorkflowComplete}
                onCancel={() => setActiveBuilder('natural-language')}
                copilotApi={copilotApi}
                defaultModel="gpt-4o"
              />
            </div>
          )}
        </div>
        
        {createdWorkflow && (
          <div className="mt-6 p-4 bg-green-50 dark:bg-green-900/20 rounded-lg">
            <h3 className="font-semibold mb-2 text-green-800 dark:text-green-400">
              ✓ Created Workflow: {createdWorkflow.name}
            </h3>
            <p className="text-muted-foreground mb-4">{createdWorkflow.description}</p>
            <div className="space-y-2">
              <h4 className="font-medium">Agents ({createdWorkflow.agents.length}):</h4>
              {createdWorkflow.agents.map((agent, index) => (
                <div key={index} className="pl-4 text-sm flex items-center gap-2">
                  <Brain size={14} className="text-blue-500" />
                  <span className="font-medium">{agent.name}</span> - {agent.role}
                  {agent.tools && agent.tools.length > 0 && (
                    <span className="text-muted-foreground">({agent.tools.length} tools)</span>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
// ===== Error Boundary for ReactFlow =====
class ReactFlowErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { hasError: boolean }
> {
  constructor(props: any) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError(error: any) {
    return { hasError: true };
  }

  componentDidCatch(error: any, errorInfo: any) {
    console.error('ReactFlow Error:', error, errorInfo);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex items-center justify-center h-96 bg-muted rounded-lg">
          <div className="text-center">
            <AlertCircle className="mx-auto text-red-500 mb-4" size={48} />
            <p className="text-muted-foreground">Failed to load workflow editor</p>
            <button
              onClick={() => this.setState({ hasError: false })}
              className="mt-4 inline-flex items-center justify-center rounded text-sm font-medium ring-offset-background transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 bg-primary text-primary-foreground hover:bg-primary/90 h-10 px-4 py-2"
            >
              Try Again
            </button>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}

// ===== Enhanced Workflow Visual Editor Component =====
const EnhancedWorkflowVisualEditor: React.FC<{ workflowId?: string }> = ({ workflowId }) => {
  const [nodes, setNodes, onNodesChange] = useNodesState([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState([]);
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [mcpServers, setMcpServers] = useState<MCPServer[]>([]);
  const [showEnhancements, setShowEnhancements] = useState(false);
  const [enhancements, setEnhancements] = useState<any>(null);
  const [showTestPanel, setShowTestPanel] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const api = useMemo(() => new EnhancedROWBOATApiService(), []);

  // Memoize nodeTypes and edgeTypes to prevent React Flow warnings
  const nodeTypes = useMemo(() => ({
    agent: EnhancedAgentNode,
  }), []);

  const edgeTypes = useMemo(() => ({
    custom: CustomEdge,
    smoothstep: CustomEdge,
    default: CustomEdge,
  }), []);

  useEffect(() => {
    const initializeEditor = async () => {
      setIsLoading(true);
      
      if (workflowId) {
        await loadWorkflowVisualization();
      } else if (nodes.length === 0) {
        const defaultNodes: ROWBOATNode[] = [
          {
            id: '1',
            type: 'agent',
            position: { x: 250, y: 50 },
            data: {
              name: 'coordinator',
              role: 'coordinator',
              hasInstructions: false,
              connectedAgents: [],
              tools: [],
              status: 'idle',
              label: 'Coordinator Agent',
              instructions: 'Coordinate workflow tasks and delegate to appropriate agents',
              outputVisibility: 'user_facing',
              model: 'claude-3-opus-20240229'
            }
          },
          {
            id: '2',
            type: 'agent',
            position: { x: 250, y: 200 },
            data: {
              name: 'worker',
              role: 'specialist',
              hasInstructions: false,
              connectedAgents: [],
              tools: [],
              status: 'idle',
              label: 'Worker Agent',
              instructions: 'Execute specialized tasks as assigned by the coordinator',
              outputVisibility: 'user_facing',
              model: 'claude-3-opus-20240229'
            }
          }
        ];
        
        const defaultEdges: ROWBOATEdge[] = [
          {
            id: 'e1-2',
            source: '1',
            target: '2',
            type: 'smoothstep',
            animated: true,
            markerEnd: {
              type: MarkerType.ArrowClosed,
            }
          }
        ];
        
        setNodes(defaultNodes);
        setEdges(defaultEdges);
      }
      
      await loadMCPServers();
      setIsLoading(false);
    };
    
    initializeEditor();
  }, [workflowId]);

  const loadWorkflowVisualization = async () => {
    if (!workflowId) return;
    
    try {
      const viz = await api.getVisualization(workflowId);
      
      console.log('Visualization response:', viz);
      
      // If empty visualization, create a default workflow first
      if (!viz.nodes || viz.nodes.length === 0) {
        console.warn('Empty visualization received, creating default workflow');
        
        // Create a basic workflow structure
        const defaultWorkflow: WorkflowDefinition = {
          id: workflowId,
          name: workflowId,
          description: 'New workflow',
          agents: [{
            name: 'coordinator',
            role: 'coordinator',
            instructions: 'Coordinate workflow tasks',
            tools: [],
            model: 'claude-3-opus-20240229',
            outputVisibility: 'user_facing'
          }],
          edges: [],
          entry_point: 'coordinator',
          metadata: {}
        };
        
        // Save the default workflow
        try {
          await api.updateWorkflow(workflowId, defaultWorkflow);
        } catch (saveError) {
          console.error('Failed to save default workflow:', saveError);
        }
        
        // Set default nodes
        const defaultNodes: ROWBOATNode[] = [
          {
            id: '1',
            type: 'agent',
            position: { x: 250, y: 50 },
            data: {
              name: 'coordinator',
              role: 'coordinator',
              hasInstructions: true,
              connectedAgents: [],
              tools: [],
              status: 'idle',
              label: 'Coordinator Agent',
              instructions: 'Coordinate workflow tasks',
              outputVisibility: 'user_facing',
              model: 'claude-3-opus-20240229'
            }
          }
        ];
        setNodes(defaultNodes);
        return;
      }
      
      let agentDetails: Record<string, AgentConfig> = {};
      try {
        const workflow = await api.getWorkflow(workflowId);
        agentDetails = workflow.agents.reduce((acc, agent) => {
          acc[agent.name] = agent;
          return acc;
        }, {} as Record<string, AgentConfig>);
      } catch (workflowError) {
        console.error('Failed to get workflow details, using visualization data only:', workflowError);
      }
      
      const processedNodes = viz.nodes.map((n, index) => {
        const agentDetail = agentDetails[n.data.label] || agentDetails[n.data.name || ''] || {};
        
        const processedNode: ROWBOATNode = {
          id: n.id,
          type: 'agent',
          position: n.position,
          style: n.style,
          data: {
            name: n.data.name || n.data.label || `agent_${index}`,
            label: n.data.label || n.data.name,
            role: n.data.role || agentDetail.role || 'custom',
            hasInstructions: n.data.hasInstructions || !!agentDetail.instructions,
            connectedAgents: n.data.connectedAgents || [],
            instructions: agentDetail.instructions || n.data.instructions || '',
            tools: agentDetail.tools || n.data.tools || [],
            model: agentDetail.model || n.data.model || 'claude-3-opus-20240229',
            outputVisibility: n.data.outputVisibility || n.data.visibility || agentDetail.outputVisibility || 'user_facing',
            description: agentDetail.description || '',
            temperature: agentDetail.temperature,
            max_tokens: agentDetail.max_tokens,
            controlType: n.data.controlType || agentDetail.controlType,
            status: 'idle',
            metrics: undefined,
            metadata: {
              ...agentDetail.metadata,
              style: n.style
            }
          }
        };
        
        console.log(`Processed node ${index}:`, processedNode);
        return processedNode;
      });
      
      setNodes(processedNodes);
      setEdges(viz.edges || []);
    } catch (error) {
      console.error('Failed to load visualization:', error);
      
      const errorNodes: ROWBOATNode[] = [
        {
          id: 'error',
          type: 'agent',
          position: { x: 250, y: 150 },
          data: {
            name: 'Error',
            label: 'Error Loading Workflow',
            role: 'generic',
            hasInstructions: false,
            connectedAgents: [],
            tools: [],
            status: 'error',
            instructions: 'Failed to load workflow visualization',
            outputVisibility: 'user_facing',
            model: ''
          }
        }
      ];
      setNodes(errorNodes);
    }
  };

  const loadMCPServers = async () => {
    try {
      const servers = await api.getMCPServers();
      setMcpServers(servers);
    } catch (error) {
      console.error('Failed to load MCP servers:', error);
    }
  };

  // Add auto-save effect
  useEffect(() => {
    // Don't auto-save if loading or if no nodes
    if (isLoading || nodes.length === 0 || !workflowId) return;
    
    // Debounce the save
    const timeoutId = setTimeout(async () => {
      try {
        const workflow: WorkflowDefinition = {
          id: workflowId,
          name: workflowId,
          description: 'Visual workflow created with TCS BaNCS Swarm Studio',
          agents: nodes.filter(n => n.type === 'agent').map(node => ({
            name: node.data.name,
            role: node.data.role,
            instructions: node.data.instructions || '',
            tools: node.data.tools || [],
            model: node.data.model,
            outputVisibility: node.data.outputVisibility,
            mcp_servers: node.data.mcpServers,
            description: node.data.description
          })),
          edges: edges.map(edge => ({
            from_agent: nodes.find(n => n.id === edge.source)?.data.name || '',
            to_agent: nodes.find(n => n.id === edge.target)?.data.name || '',
            condition: edge.data?.condition,
            isMentionBased: edge.data?.isMentionBased
          })),
          entry_point: nodes[0]?.data.name || 'coordinator',
          metadata: {
            visualization: { 
              nodes: nodes.map(n => ({
                id: n.id,
                type: n.type,
                position: n.position,
                data: n.data,
                style: n.style
              })),
              edges 
            }
          }
        };
        
        await api.updateWorkflow(workflowId, workflow);
        console.log('Workflow auto-saved successfully');
      } catch (error) {
        console.error('Failed to auto-save workflow:', error);
      }
    }, 2000); // Save after 2 seconds of no changes
    
    return () => clearTimeout(timeoutId);
  }, [nodes, edges, workflowId, isLoading, api]);

  const addNewAgent = () => {
    const newNode: ROWBOATNode = {
      id: `agent-${Date.now()}`,
      type: 'agent',
      position: { x: 250, y: 100 + nodes.length * 150 },
      data: {
        name: `agent_${nodes.length + 1}`,
        role: 'specialist',
        instructions: '',
        tools: [],
        status: 'idle',
        label: `Agent ${nodes.length + 1}`,
        hasInstructions: false,
        connectedAgents: [],
        outputVisibility: 'user_facing',
        model: 'claude-3-opus-20240229'
      }
    };
    setNodes(nds => [...nds, newNode]);
  };

  const detectMentionsAndCreateEdges = useCallback(() => {
    const mentionRegex = /@(\w+)/g;
    const newMentionEdges: Edge[] = [];
    const seenEdgeIds = new Set<string>();

    nodes.forEach(node => {
      const matches = (node.data.instructions || '').matchAll(mentionRegex);
      for (const match of matches) {
        const targetAgentName = match[1];
        const targetNode = nodes.find(n => n.data.name === targetAgentName);

        if (targetNode) {
          const edgeId = `mention-${node.id}-${targetNode.id}`;
          if (seenEdgeIds.has(edgeId)) continue;
          seenEdgeIds.add(edgeId);
          newMentionEdges.push({
            id: edgeId,
            source: node.id,
            target: targetNode.id,
            type: 'custom',
            animated: true,
            style: { stroke: '#00a67e', strokeWidth: 2 },
            markerEnd: {
              type: MarkerType.ArrowClosed,
              color: '#00a67e',
            },
            data: { isMentionBased: true, label: '@mention' }
          });
        }
      }
    });

    // Use setEdges callback to get current edges (avoids stale closure + dependency cycle)
    setEdges((eds) => {
      const nonMentionEdges = eds.filter(e => !e.data?.isMentionBased);
      return [...nonMentionEdges, ...newMentionEdges];
    });
  }, [nodes, setEdges]);

  useEffect(() => {
    detectMentionsAndCreateEdges();
  }, [nodes, detectMentionsAndCreateEdges]);

  const onConnect = useCallback(
    (params: Connection) => {
      setEdges((eds) =>
        addEdge(
          {
            ...params,
            type: 'custom',  // Use custom type
            animated: false,
            style: {
              stroke: '#9ca3af',
              strokeWidth: 2,
            },
            markerEnd: {
              type: MarkerType.ArrowClosed,
              color: '#9ca3af',
            },
          },
          eds
        )
      );
    },
    [setEdges]
  );

  const onNodeClick = useCallback((event: any, node: any) => {
    setSelectedNode(node.id);
  }, []);

  const updateNodeData = (nodeId: string, data: Partial<ROWBOATNodeData>) => {
    setNodes((nds) =>
      nds.map((node) => {
        if (node.id === nodeId) {
          return {
            ...node,
            data: {
              ...node.data,
              ...data,
            },
          };
        }
        return node;
      })
    );
  };

  const saveWorkflow = async () => {
    const workflow: WorkflowDefinition = {
      name: workflowId || `workflow-${Date.now()}`,
      description: 'Visual workflow created with TCS BaNCS Swarm Studio',
      agents: nodes.map(node => ({
        name: node.data.name,
        role: node.data.role,
        instructions: node.data.instructions || '',
        tools: node.data.tools || [],
        model: node.data.model,
        outputVisibility: node.data.outputVisibility,
        mcp_servers: node.data.mcpServers
      })),
      edges: edges.map(edge => ({
        from_agent: nodes.find(n => n.id === edge.source)?.data.name || '',
        to_agent: nodes.find(n => n.id === edge.target)?.data.name || '',
        condition: edge.data?.condition,
        isMentionBased: edge.data?.isMentionBased
      })),
      entry_point: nodes[0]?.data.name || 'coordinator',
      metadata: {
        visualization: { nodes, edges }
      }
    };

    console.log('Saving workflow:', workflow);
    // TODO: Implement actual save API call
  };

  const [isLayouting, setIsLayouting] = useState(false);
  const handleAutoLayout = useCallback(() => {
    setIsLayouting(true);
    
    const layoutedNodes = autoLayoutAgents(nodes, edges, {
      horizontalSpacing: 450,  // Increased spacing
      verticalSpacing: 200,
      startX: 300,
      startY: 200
    });
    
    // Enhance edges with better routing
    const enhancedEdges = edges.map((edge) => ({
      ...edge,
      type: 'custom',  // Use custom edge type
      animated: edge.data?.isMentionBased || false,
      style: {
        stroke: edge.data?.isMentionBased ? '#10b981' : '#6b7280',
        strokeWidth: 2,
      },
      data: {
        ...edge.data,
        label: edge.data?.isMentionBased ? '@mention' : edge.data?.condition ? `if: ${edge.data.condition}` : null,
      },
    }));
    
    // Apply with animation
    const animatedNodes = layoutedNodes.map(node => ({
      ...node,
      style: {
        ...node.style,
        transition: 'all 0.5s cubic-bezier(0.4, 0, 0.2, 1)'
      }
    }));
    
    setNodes(animatedNodes);
    setEdges(enhancedEdges);  // Update edges too
    
    setTimeout(() => {
      setIsLayouting(false);
    }, 600);
  }, [nodes, edges, setNodes, setEdges]);

  const handleSmartLayout = useCallback(() => {
    setIsLayouting(true);
    
    // Group nodes by type
    const hubNodes = nodes.filter(n => 
      n.data.label?.toLowerCase().includes('hub') || 
      n.data.role === 'coordinator'
    );
    const primaryNodes = nodes.filter(n => 
      n.data.outputVisibility === 'user_facing' && 
      !hubNodes.includes(n)
    );
    const internalNodes = nodes.filter(n => 
      n.data.outputVisibility === 'internal' || 
      (!hubNodes.includes(n) && !primaryNodes.includes(n))
    );
    
    const layoutedNodes: Node[] = [];
    
    // Position hub nodes at top
    hubNodes.forEach((node, i) => {
      layoutedNodes.push({
        ...node,
        position: { x: 600 + (i * 300), y: 100 }
      });
    });
    
    // Position primary nodes in middle
    primaryNodes.forEach((node, i) => {
      layoutedNodes.push({
        ...node,
        position: { x: 300 + (i * 350), y: 300 }
      });
    });
    
    // Position internal nodes at bottom
    internalNodes.forEach((node, i) => {
      layoutedNodes.push({
        ...node,
        position: { x: 200 + (i * 300), y: 500 }
      });
    });
    
    setNodes(layoutedNodes);
    
    setTimeout(() => {
      setIsLayouting(false);
    }, 600);
  }, [nodes, setNodes]);

  if (isLoading) {
    return (
      <div className="flex items-center justify-center h-full">
        <Loader2 className="w-8 h-8 animate-spin text-primary" />
      </div>
    );
  }

  return (
    <div className="h-full flex flex-col bg-background rounded-lg shadow-lg overflow-hidden">
      {/* Header Bar - Fixed height */}
      <div className="flex-shrink-0 p-4 border-b border-white/[0.06] bg-secondary flex items-center justify-between">
        <h3 className="text-lg font-semibold flex items-center gap-2 text-white">
          <GitBranch className="text-blue-400" />
          Visual Editor
        </h3>
        <div className="flex items-center gap-2">
          <MCPStatusIndicator />
          <button
            onClick={handleAutoLayout}
            disabled={isLayouting || nodes.length === 0}
            className="px-3 py-1.5 bg-purple-500 hover:bg-purple-600 text-white rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50"
            title="Auto-arrange nodes based on dependencies"
          >
            <GitBranch className="size-4" />
            Auto Layout
          </button>
          
          <button
            onClick={handleSmartLayout}
            disabled={isLayouting || nodes.length === 0}
            className="px-3 py-1.5 bg-indigo-500 hover:bg-indigo-600 text-white rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50"
            title="Smart layout based on node types"
          >
            <Layers className="size-4" />
            Smart Layout
          </button>
          
          {isLayouting && (
            <span className="flex items-center gap-2 text-muted-foreground">
              <Loader2 className="size-4 animate-spin" />
              Arranging...
            </span>
          )}
          <button
            onClick={addNewAgent}
            className="px-3 py-1.5 bg-blue-500 hover:bg-blue-600 text-white rounded-lg transition-colors flex items-center gap-2"
          >
            <Plus className="size-4" />
            Add Node
          </button>
          <button
            onClick={() => setShowTestPanel(!showTestPanel)}
            className="px-3 py-1.5 bg-secondary hover:bg-white/[0.08] text-white rounded-lg transition-colors flex items-center gap-2"
          >
            <Play className="size-4" />
            Test
          </button>
          <button
            onClick={saveWorkflow}
            className="px-3 py-1.5 bg-green-500 hover:bg-green-600 text-white rounded-lg transition-colors flex items-center gap-2"
          >
            <Save className="size-4" />
            Save
          </button>
        </div>
      </div>

      {/* Main Content Area - Takes remaining space */}
      <div className="flex-1 flex overflow-hidden">
        {/* ReactFlow Canvas */}
        <div className={`${selectedNode ? 'flex-1' : 'w-full'} relative overflow-hidden`}>
          <ReactFlowErrorBoundary>
            <ReactFlow
              nodes={nodes}
              edges={edges}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onConnect={onConnect}
              onNodeClick={onNodeClick}
              nodeTypes={nodeTypes}
              edgeTypes={edgeTypes}
              fitView={true}
              fitViewOptions={{ 
                padding: 0.3,
                includeHiddenNodes: false,
                minZoom: 0.3,
                maxZoom: 2
              }}
              defaultViewport={{ x: 0, y: 0, zoom: 0.6 }}
              minZoom={0.1}
              maxZoom={2}
              defaultEdgeOptions={{
                type: 'custom',
                animated: false,
                style: {
                  stroke: '#9ca3af',
                  strokeWidth: 2,
                  opacity: 1,
                },
                markerEnd: {
                  type: MarkerType.ArrowClosed,
                  color: '#9ca3af',
                  width: 20,
                  height: 20,
                },
              }}
              elevateEdgesOnSelect={true}
              connectionLineStyle={{
                stroke: '#6b7280',
                strokeWidth: 2,
                strokeDasharray: '5,5',
              }}
              proOptions={{ hideAttribution: true }}
              className="react-flow-n8n-style"
            >
              <Background 
                variant={BackgroundVariant.Dots} 
                gap={12} 
                size={1} 
                color="#374151"
              />
              <Controls 
                className="react-flow-controls-n8n"
                showZoom={true}
                showFitView={true}
                showInteractive={false}
              />

              <MiniMap 
                style={{
                  position: 'absolute',
                  right: 10,
                  top: 10,
                  width: 150,
                  height: 100,
                  backgroundColor: '#f8f8f8',  // Light background
                  border: '2px solid #4b5563',  // Gray border
                  borderRadius: '8px',
                  boxShadow: '0 4px 12px rgba(0,0,0,0.4)',
                }}
                nodeColor={(node) => {
                  // Return colors that will be visible on light background
                  const roleColors: Record<string, string> = {
                    coordinator: '#2563eb',    // Darker blue
                    researcher: '#059669',      // Darker green
                    analyzer: '#d97706',        // Darker orange
                    writer: '#7c3aed',          // Darker purple
                    specialist: '#dc2626',      // Darker red
                    reviewer: '#4f46e5',        // Darker indigo
                    customer_support: '#db2777', // Darker pink
                    custom: '#6b21a8',          // Dark purple
                    generic: '#374151',         // Dark gray
                  };
                  return roleColors[node.data?.role] || '#374151';
                }}
                nodeStrokeColor={() => '#1f2937'}  // Dark gray stroke
                nodeStrokeWidth={2}
                maskColor="rgba(0, 0, 0, 0.15)"    // Semi-transparent dark mask
                pannable
                zoomable
              />
            </ReactFlow>
          </ReactFlowErrorBoundary>
        </div>

        {/* Agent Properties Panel */}
        {selectedNode && (
          <div className="w-96 bg-card border-l border-border shadow-lg flex flex-col h-full">
            <AgentPropertyPanel
              node={nodes.find(n => n.id === selectedNode)!}
              onUpdate={(data: Partial<ROWBOATNodeData>) => updateNodeData(selectedNode, data)}
              onClose={() => setSelectedNode(null)}
              mcpServers={mcpServers}
            />
          </div>
        )}
      </div>

      {/* Test Panel - Floating overlay */}
      {showTestPanel && workflowId && (
        <div className="absolute bottom-4 right-4 w-96 z-50">
          <WorkflowTestPanel workflowId={workflowId} />
        </div>
      )}
    </div>
  );
};

// Fixed AgentPropertyPanel with collapsible sections and proper scrolling
const AgentPropertyPanel: React.FC<AgentPropertyPanelProps> = ({ 
  node, 
  onUpdate, 
  onClose,
  mcpServers 
}) => {
  const [localData, setLocalData] = useState(node.data);
  const [showToolSelector, setShowToolSelector] = useState(false);
  const [expandedSections, setExpandedSections] = useState({
    basic: true,
    model: true,
    tools: true,
    advanced: false
  });
  const api = useMemo(() => new EnhancedROWBOATApiService(), []);

  useEffect(() => {
    setLocalData(node.data);
  }, [node]);

  const handleChange = (field: keyof ROWBOATNodeData, value: any) => {
    const newData = { ...localData, [field]: value };
    setLocalData(newData);
    onUpdate({ [field]: value });
  };

  const suggestTools = async () => {
    const suggested = await api.suggestTools(localData.role, localData.instructions);
    const currentTools = localData.tools || [];
    const newTools = [...new Set([...currentTools, ...suggested])];
    handleChange('tools', newTools);
  };

  // For the expanded sections, define a proper type:
  type SectionKey = 'basic' | 'model' | 'tools' | 'advanced';

  const toggleSection = (section: SectionKey) => {
    setExpandedSections(prev => ({
      ...prev,
      [section]: !prev[section]
    }));
  };

  const modelOptions = [
    { value: 'claude-3-opus-20240229', label: 'Claude 3 Opus' },
    { value: 'claude-3-sonnet-20240229', label: 'Claude 3 Sonnet' },
    { value: 'claude-3-haiku-20240307', label: 'Claude 3 Haiku' },
    { value: 'deepseek-ai/DeepSeek-V3-0324', label: 'DeepSeek V3' },
    { value: 'gpt-4', label: 'GPT-4' },
    { value: 'gpt-3.5-turbo', label: 'GPT-3.5 Turbo' },
  ];
  
  const currentModel = localData.model || '';
  const isCustomModel = !modelOptions.find(opt => opt.value === currentModel);
  
  return (
    <>
      {/* Fixed Header */}
      <div className="flex-shrink-0 flex items-center justify-between p-4 border-b border-border bg-card">
        <h3 className="text-lg font-semibold">Agent Properties</h3>
        <button
          onClick={onClose}
          className="p-1 hover:bg-muted rounded transition-colors"
        >
          <X className="size-5" />
        </button>
      </div>

      {/* Scrollable Content */}
      <div className="flex-1 overflow-y-auto p-4 space-y-4 scrollbar-thin scrollbar-thumb-gray-300 scrollbar-track-transparent">
        {/* Basic Information Section */}
        <div className="border border-border rounded-lg bg-background">
          <button
            onClick={() => toggleSection('basic')}
            className="w-full p-3 flex items-center justify-between hover:bg-muted/50 transition-colors rounded-t-lg"
          >
            <span className="font-medium flex items-center gap-2">
              <ChevronDown className={`size-4 transition-transform ${expandedSections.basic ? '' : '-rotate-90'}`} />
              Basic Information
            </span>
          </button>
          {expandedSections.basic && (
            <div className="p-3 space-y-3 border-t border-border">
              <div>
                <label className="block text-sm font-medium mb-1">Agent Name</label>
                <input
                  type="text"
                  value={localData.name}
                  onChange={(e) => handleChange('name', e.target.value)}
                  className="flex h-10 w-full rounded border border-input bg-background px-3 py-2 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
                />
              </div>

              <div>
                <label className="block text-sm font-medium mb-1">Role</label>
                <select
                  value={localData.role}
                  onChange={(e) => handleChange('role', e.target.value)}
                  className="flex h-10 w-full items-center justify-between rounded border border-input bg-background px-3 py-2 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none"
                >
                  <option value="coordinator">Coordinator</option>
                  <option value="researcher">Researcher</option>
                  <option value="analyzer">Analyzer</option>
                  <option value="writer">Writer</option>
                  <option value="specialist">Specialist</option>
                  <option value="reviewer">Reviewer</option>
                  <option value="custom">Custom</option>
                </select>
              </div>

              <div>
                <label className="block text-sm font-medium mb-1">Instructions</label>
                <textarea
                  value={localData.instructions || ''}
                  onChange={(e) => handleChange('instructions', e.target.value)}
                  rows={4}
                  className="flex min-h-[80px] w-full rounded border border-input bg-background px-3 py-2 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 resize-none"
                  placeholder="Enter agent instructions... Use @agentname to mention other agents"
                />
                <p className="text-xs text-muted-foreground mt-1">
                  Tip: Use @agentname to create connections to other agents
                </p>
              </div>
            </div>
          )}
        </div>

        {/* Model Configuration Section */}
        <div className="border border-border rounded-lg bg-background">
          <button
            onClick={() => toggleSection('model')}
            className="w-full p-3 flex items-center justify-between hover:bg-muted/50 transition-colors rounded-t-lg"
          >
            <span className="font-medium flex items-center gap-2">
              <ChevronDown className={`size-4 transition-transform ${expandedSections.model ? '' : '-rotate-90'}`} />
              Model Configuration
            </span>
          </button>
          {expandedSections.model && (
            <div className="p-3 space-y-3 border-t border-border">
              <div>
                <label className="block text-sm font-medium mb-1">Model</label>
                <select
                  value={localData.model || 'claude-3-opus-20240229'}
                  onChange={(e) => handleChange('model', e.target.value)}
                  className="flex h-10 w-full items-center justify-between rounded border border-input bg-background px-3 py-2 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none"
                >
                  {isCustomModel && currentModel && (
                    <option value={currentModel}>{currentModel}</option>
                  )}
                  
                  {modelOptions.map(opt => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                  
                  <option value="custom">Custom Model...</option>
                </select>
                
                {localData.model === 'custom' && (
                  <input
                    type="text"
                    placeholder="Enter custom model name"
                    className="w-full mt-2 flex h-10 rounded border border-input bg-background px-3 py-2 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
                    onChange={(e) => handleChange('model', e.target.value)}
                  />
                )}
              </div>

              {(localData.temperature !== undefined || localData.max_tokens !== undefined) && (
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-sm font-medium mb-1">Temperature</label>
                    <input
                      type="number"
                      value={localData.temperature || 0.7}
                      onChange={(e) => handleChange('temperature', parseFloat(e.target.value))}
                      min="0"
                      max="2"
                      step="0.1"
                      className="flex h-10 w-full rounded border border-input bg-background px-3 py-2 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium mb-1">Max Tokens</label>
                    <input
                      type="number"
                      value={localData.max_tokens || 4096}
                      onChange={(e) => handleChange('max_tokens', parseInt(e.target.value))}
                      min="1"
                      max="32000"
                      className="flex h-10 w-full rounded border border-input bg-background px-3 py-2 text-sm"
                    />
                  </div>
                </div>
              )}

              <div>
                <label className="block text-sm font-medium mb-1">Output Visibility</label>
                <select
                  value={localData.outputVisibility || 'user_facing'}
                  onChange={(e) => handleChange('outputVisibility', e.target.value as 'user_facing' | 'internal')}
                  className="flex h-10 w-full items-center justify-between rounded border border-input bg-background px-3 py-2 text-sm"
                >
                  <option value="user_facing">User Facing</option>
                  <option value="internal">Internal Only</option>
                </select>
              </div>
            </div>
          )}
        </div>

        {/* Tools Section */}
        <div className="border border-border rounded-lg bg-background">
          <button
            onClick={() => toggleSection('tools')}
            className="w-full p-3 flex items-center justify-between hover:bg-muted/50 transition-colors rounded-t-lg"
          >
            <span className="font-medium flex items-center gap-2">
              <ChevronDown className={`size-4 transition-transform ${expandedSections.tools ? '' : '-rotate-90'}`} />
              Tools ({localData.tools?.length || 0})
            </span>
          </button>
          {expandedSections.tools && (
            <div className="p-3 space-y-3 border-t border-border">
              <div className="flex items-center justify-between">
                <label className="block text-sm font-medium">Available Tools</label>
                <div className="flex gap-2">
                  <button
                    onClick={suggestTools}
                    className="text-xs px-2 py-1 bg-purple-100 hover:bg-purple-200 text-purple-700 rounded transition-colors flex items-center gap-1"
                  >
                    <Sparkles className="size-3" />
                    Suggest
                  </button>
                  <button
                    onClick={() => setShowToolSelector(!showToolSelector)}
                    className="text-xs px-2 py-1 bg-blue-100 hover:bg-blue-200 text-blue-700 rounded transition-colors"
                  >
                    {showToolSelector ? 'Hide' : 'Add'} Tools
                  </button>
                </div>
              </div>

              {/* Scrollable Tools List */}
              {(localData.tools || []).length > 0 && (
                <div className="max-h-48 overflow-y-auto space-y-2 border border-border rounded p-2 bg-muted/20">
                  {(localData.tools || []).map((tool, index) => {
                    const isMCPTool = tool.startsWith('mcp:');
                    return (
                      <div
                        key={index}
                        className="flex items-center justify-between p-2 bg-background rounded hover:bg-muted/50 transition-colors"
                      >
                        <div className="flex items-center gap-2">
                          {isMCPTool && <Server className="size-3 text-green-600" />}
                          <span className="text-sm">{tool}</span>
                        </div>
                        <button
                          onClick={() => {
                            const newTools = [...(localData.tools || [])];
                            newTools.splice(index, 1);
                            handleChange('tools', newTools);
                          }}
                          className="text-red-500 hover:text-red-700 p-1"
                        >
                          <X className="size-3" />
                        </button>
                      </div>
                    );
                  })}
                </div>
              )}

              {(localData.tools || []).length === 0 && (
                <div className="text-sm text-muted-foreground text-center py-4 border border-dashed border-border rounded">
                  No tools selected. Click "Add Tools" to add tools.
                </div>
              )}

              {showToolSelector && (
                <div className="p-3 border border-border rounded-lg bg-muted/30">
                  <MCPToolSelector
                    selectedTools={localData.tools || []}
                    onToolsChange={(tools) => handleChange('tools', tools)}
                  />
                </div>
              )}
            </div>
          )}
        </div>

        {/* Advanced Settings Section */}
        {localData.controlType && (
          <div className="border border-border rounded-lg bg-background">
            <button
              onClick={() => toggleSection('advanced')}
              className="w-full p-3 flex items-center justify-between hover:bg-muted/50 transition-colors rounded-t-lg"
            >
              <span className="font-medium flex items-center gap-2">
                <ChevronDown className={`size-4 transition-transform ${expandedSections.advanced ? '' : '-rotate-90'}`} />
                Advanced Settings
              </span>
            </button>
            {expandedSections.advanced && (
              <div className="p-3 space-y-3 border-t border-border">
                <div>
                  <label className="block text-sm font-medium mb-1">Control Type</label>
                  <select
                    value={localData.controlType || 'retain'}
                    onChange={(e) => handleChange('controlType', e.target.value)}
                    className="flex h-10 w-full items-center justify-between rounded border border-input bg-background px-3 py-2 text-sm"
                  >
                    <option value="retain">Retain</option>
                    <option value="relinquish_to_parent">Relinquish to Parent</option>
                    <option value="relinquish_to_start">Start Agent</option>
                  </select>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </>
  );
};


// ===== Workflow Execution Panel Component =====
interface WorkflowExecutionPanelProps {
  workflowId: string;
  onClose?: () => void;
}

const WorkflowExecutionPanel: React.FC<WorkflowExecutionPanelProps> = ({ 
  workflowId, 
  onClose 
}) => {
  const [input, setInput] = useState('');
  const [messages, setMessages] = useState<ExecutionMessage[]>([]);
  const [isExecuting, setIsExecuting] = useState(false);
  const [showInternalMessages, setShowInternalMessages] = useState(false);
  const [currentAgent, setCurrentAgent] = useState<string | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const wsRef = useRef<EnhancedROWBOATWebSocket | null>(null);
  const apiRef = useRef<EnhancedROWBOATApiService | null>(null);
  const isConnectedRef = useRef(false);
  const messageIdCounter = useRef(0);
  
  const generateMessageId = (prefix: string) => {
    messageIdCounter.current += 1;
    return `${prefix}-${Date.now()}-${messageIdCounter.current}-${Math.random().toString(36).substr(2, 9)}`;
  };
  
  useEffect(() => {
    let cleanup = false;
    
    if (!apiRef.current) {
      apiRef.current = new EnhancedROWBOATApiService();
    }
    
    if (!wsRef.current) {
      wsRef.current = new EnhancedROWBOATWebSocket();
      
      const apiKey = process.env.NEXT_PUBLIC_ROWBOAT_API_KEY;
      if (apiKey) {
        wsRef.current.setAuthToken(apiKey);
        console.log('Auth token set on WebSocket instance');
      }
    }
    
    if (isConnectedRef.current || cleanup) return;
    
    const ws = wsRef.current;
    
    ws.removeAllListeners();
    
    ws.connect(workflowId);
    isConnectedRef.current = true;
    
    ws.on('execution_started', (data: any) => {
      if (cleanup) return;
      console.log('Workflow execution started:', data);
      setIsExecuting(true);
    });

    ws.on('execution_result', (data: any) => {
      if (cleanup) return;
      console.log('Workflow execution result:', data);

      const responseData = data.data;
      if (!responseData) return;

      // Handle failed executions — show error to the user
      if (!responseData.success) {
        const errorContent = responseData.error || responseData.response || 'Workflow execution failed (unknown error)';
        const errorMessage: ExecutionMessage = {
          id: generateMessageId('error'),
          agent: 'System',
          content: `Error: ${errorContent}`,
          timestamp: new Date().toISOString(),
          type: 'error',
          visibility: 'external'
        };
        setMessages(prev => [...prev, errorMessage]);
        setIsExecuting(false);
        return;
      }

      const response = responseData.response || '';
      const agentsUsed = responseData.agents_used || [];
      const messageContent = response || responseData.result?.last_external_message || '';

      // Skip if there's genuinely no content
      if (!messageContent) {
        console.warn('Empty response content, skipping message');
        return;
      }

      let agentName = 'System';
      if (agentsUsed.length > 0) {
        agentName = agentsUsed[agentsUsed.length - 1];
      } else if (responseData.result?.current_agent) {
        agentName = responseData.result.current_agent;
      }

      const message: ExecutionMessage = {
        id: generateMessageId('msg'),
        agent: agentName,
        content: messageContent,
        timestamp: new Date().toISOString(),
        type: 'response',
        visibility: 'external',
        metadata: responseData.metadata
      };

      setMessages(prev => {
        const recentMessage = prev[prev.length - 1];
        if (recentMessage &&
            recentMessage.content === messageContent &&
            recentMessage.agent === agentName) {
          const recentTime = new Date(recentMessage.timestamp).getTime();
          const currentTime = new Date().getTime();

          if (currentTime - recentTime < 100) {
            console.warn('Duplicate message detected, skipping');
            return prev;
          }
        }
        return [...prev, message];
      });
    });

    ws.on('complete', (data: any) => {
      if (cleanup) return;
      console.log('Workflow execution complete:', data);
      setIsExecuting(false);
      setCurrentAgent(null);
    });

    ws.on('error', (data: any) => {
      if (cleanup) return;
      console.error('WebSocket error:', data);
      setIsExecuting(false);
      
      const errorMessage: ExecutionMessage = {
        id: generateMessageId('error'),
        agent: 'System',
        content: `Error: ${data.error || 'Unknown error occurred'}`,
        timestamp: new Date().toISOString(),
        type: 'error',
        visibility: 'external'
      };
      
      setMessages(prev => [...prev, errorMessage]);
    });
    
    return () => {
      cleanup = true;
      if (wsRef.current && isConnectedRef.current) {
        wsRef.current.removeAllListeners();
        wsRef.current.disconnect();
        isConnectedRef.current = false;
      }
    };
  }, [workflowId]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const executeWorkflow = async () => {
    if (!input.trim() || isExecuting || !wsRef.current) return;

    const userMessage: ExecutionMessage = {
      id: generateMessageId('user'),
      agent: 'User',
      content: input,
      timestamp: new Date().toISOString(),
      type: 'response',
      visibility: 'external'
    };
    setMessages(prev => [...prev, userMessage]);

    wsRef.current.send({
      message: input,
      context: {},
      session_id: `session-${Date.now()}`
    });

    setInput('');
  };

  const filteredMessages = showInternalMessages 
    ? messages 
    : messages.filter(m => m.visibility !== 'internal');

  const getMessageIcon = (type: ExecutionMessage['type']) => {
    switch (type) {
      case 'thinking': return <Brain className="size-4 text-yellow-500" />;
      case 'tool_call': return <Terminal className="size-4 text-purple-500" />;
      case 'handoff': return <GitBranch className="size-4 text-blue-500" />;
      case 'error': return <AlertCircle className="size-4 text-red-500" />;
      default: return <MessageSquare className="size-4 text-green-500" />;
    }
  };

  return (
    <div className="rounded-lg border bg-card text-card-foreground shadow-sm flex flex-col h-full">
      <div className="p-4 border-b flex items-center justify-between">
        <h3 className="text-lg font-semibold flex items-center gap-2">
          <Activity className="text-primary" />
          Workflow Execution
        </h3>
        <div className="flex items-center gap-2">
          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={showInternalMessages}
              onChange={(e) => setShowInternalMessages(e.target.checked)}
              className="rounded"
            />
            <span className="text-sm text-muted-foreground">Show Internal</span>
          </label>
          {onClose && (
            <button
              onClick={onClose}
              className="p-1 hover:bg-muted rounded transition-colors"
            >
              <X className="size-5" />
            </button>
          )}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-4 space-y-3 scrollbar-thin scrollbar-thumb-gray-300 scrollbar-track-transparent">
        {filteredMessages.map((message) => (
          <div
            key={message.id}
            className={`flex gap-3 ${
              message.visibility === 'internal' ? 'opacity-60' : ''
            }`}
          >
            <div className="flex-shrink-0 mt-1">
              {getMessageIcon(message.type)}
            </div>
            <div className="flex-1">
              <div className="flex items-center gap-2 mb-1">
                <span className="font-medium text-sm">{message.agent}</span>
                <span className="text-xs text-muted-foreground">
                  {new Date(message.timestamp).toLocaleTimeString()}
                </span>
                {message.visibility === 'internal' && (
                  <span className="text-xs px-2 py-0.5 bg-muted rounded">Internal</span>
                )}
              </div>
              <div className="whitespace-pre-wrap">{message.content}</div>
            </div>
          </div>
        ))}
        {currentAgent && isExecuting && (
          <div className="flex items-center gap-2 text-primary animate-pulse">
            <Loader2 className="size-4 animate-spin" />
            <span className="text-sm">{currentAgent} is processing...</span>
          </div>
        )}
        <div ref={messagesEndRef} />
      </div>

      <div className="p-4 border-t">
        <div className="flex gap-2">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyPress={(e) => e.key === 'Enter' && executeWorkflow()}
            placeholder="Enter your message..."
            className="flex-1 h-10 rounded border border-input bg-background px-3 py-2 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
            disabled={isExecuting}
          />
          <button
            onClick={executeWorkflow}
            disabled={isExecuting || !input.trim()}
            className="inline-flex items-center justify-center rounded text-sm font-medium ring-offset-background transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50 bg-primary text-primary-foreground hover:bg-primary/90 h-10 px-4"
          >
            {isExecuting ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <Send className="size-4" />
            )}
            <span className="ml-2">Send</span>
          </button>
        </div>
      </div>
    </div>
  );
};

// ===== Main ROWBOAT Component =====
export interface ROWBOATProps {
  workflowId?: string;
  mode?: 'builder' | 'editor' | 'execution' | 'full';
  onWorkflowCreated?: (workflow: WorkflowDefinition) => void;
  apiUrl?: string;
  apiKey?: string;
  builderMode?: 'natural-language' | 'structured' | 'both'; // Add this
  enableStructuredBuilder?: boolean; // Add this
}

export const ROWBOAT: React.FC<ROWBOATProps> = ({ 
  workflowId,
  mode = 'full',
  onWorkflowCreated,
  apiUrl,
  apiKey,
  builderMode = 'both',              // Add this
  enableStructuredBuilder = true      // Add this
}) => {
  const [activeTab, setActiveTab] = useState<'builder' | 'editor' | 'execution'>('builder');
  const [currentWorkflowId, setCurrentWorkflowId] = useState(workflowId);
  const [workflows, setWorkflows] = useState<WorkflowDefinition[]>([]);
  const api = useMemo(() => new EnhancedROWBOATApiService(apiUrl, apiKey), [apiUrl, apiKey]);

  useEffect(() => {
    loadWorkflows();
  }, []);

  const loadWorkflows = async () => {
    try {
      const workflowList = await api.listWorkflows();
      setWorkflows(workflowList);
    } catch (error) {
      console.error('Failed to load workflows:', error);
    }
  };

  const handleWorkflowCreated = (workflow: WorkflowDefinition) => {
    const workflowId = (workflow as any).id || workflow.name;
    setCurrentWorkflowId(workflowId);
    setActiveTab('editor');
    loadWorkflows();
    onWorkflowCreated?.(workflow);
  };

  if (mode !== 'full') {
    switch (mode) {
      case 'builder':
          return <StreamingWorkflowBuilder 
              onWorkflowCreated={handleWorkflowCreated}
              builderMode={builderMode}
              enableStructuredBuilder={enableStructuredBuilder} 
              />;
      case 'editor':
        return <EnhancedWorkflowVisualEditor workflowId={currentWorkflowId} />;
      case 'execution':
        return currentWorkflowId ? (
          <WorkflowExecutionPanel workflowId={currentWorkflowId} />
          ) : (
          <div className="text-center p-8 text-muted-foreground">
            No workflow selected for execution
          </div>
        );
    }
  }

  return (
    <div className="fixed inset-0 bg-background overflow-hidden flex flex-col">
      <div className="w-full h-full flex flex-col p-6">
        {/* Header - flex-shrink-0 to prevent compression */}
        <div className="flex-shrink-0 mb-4">
          <h1 className="text-3xl font-bold flex items-center gap-3">
            <Network className="text-primary" />
            Workflow Studio
          </h1>
          <p className="text-muted-foreground mt-2">
            Build, visualize, and execute agent workflows.
          </p>
        </div>

        {/* Workflow Selector - flex-shrink-0 */}
        {workflows.length > 0 && (
          <div className="flex-shrink-0 mb-4 flex items-center gap-4">
            <label className="text-sm font-medium">Active Workflow:</label>
            <select
              value={currentWorkflowId || ''}
              onChange={(e) => setCurrentWorkflowId(e.target.value)}
              className="flex h-10 items-center justify-between rounded border border-input bg-background px-3 py-2 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none"
            >
              <option value="">Select a workflow...</option>
              {workflows.map((wf) => (
                <option key={wf.id} value={wf.id}>
                  {wf.name} - {wf.description}
                </option>
              ))}
            </select>
          </div>
        )}

        {/* Tabs - flex-shrink-0 */}
        <div className="flex-shrink-0 border-b border-border mb-4">
          <nav className="-mb-px flex space-x-8">
            <button
              onClick={() => setActiveTab('builder')}
              className={`py-2 px-1 border-b-2 font-medium text-sm ${
                activeTab === 'builder'
                  ? 'border-primary text-primary'
                  : 'border-transparent text-muted-foreground hover:text-foreground hover:border-border'
              }`}
            >
              <div className="flex items-center gap-2">
                <Sparkles className="size-4" />
                Natural Language Builder
              </div>
            </button>
            <button
              onClick={() => setActiveTab('editor')}
              className={`py-2 px-1 border-b-2 font-medium text-sm ${
                activeTab === 'editor'
                  ? 'border-primary text-primary'
                  : 'border-transparent text-muted-foreground hover:text-foreground hover:border-border'
              }`}
            >
              <div className="flex items-center gap-2">
                <GitBranch className="size-4" />
                Visual Editor
              </div>
            </button>
            <button
              onClick={() => setActiveTab('execution')}
              className={`py-2 px-1 border-b-2 font-medium text-sm ${
                activeTab === 'execution'
                  ? 'border-primary text-primary'
                  : 'border-transparent text-muted-foreground hover:text-foreground hover:border-border'
              }`}
              disabled={!currentWorkflowId}
            >
              <div className="flex items-center gap-2">
                <Play className="size-4" />
                Execution
              </div>
            </button>
          </nav>
        </div>

        {/* Content Area - flex-1 to take remaining space */}
        <div className="flex-1 min-h-0 overflow-hidden">
          {activeTab === 'builder' && (
            <div className="h-full overflow-auto">
                <StreamingWorkflowBuilder 
                  onWorkflowCreated={handleWorkflowCreated}
                  builderMode={builderMode}
                  enableStructuredBuilder={enableStructuredBuilder}
                />
            </div>
          )}
          {activeTab === 'editor' && (
            <div className="h-full">
              <EnhancedWorkflowVisualEditor workflowId={currentWorkflowId} />
            </div>
          )}
          {activeTab === 'execution' && currentWorkflowId && (
            <div className="h-full">
              <WorkflowExecutionPanel workflowId={currentWorkflowId} />
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

// ===== Exports and Integration Components =====

export {
  StreamingWorkflowBuilder,
  EnhancedWorkflowVisualEditor,
  WorkflowExecutionPanel,
  WorkflowTestPanel,
  MCPStatusIndicator,
  MCPToolSelector,
  EnhancedROWBOATApiService,
  EnhancedROWBOATWebSocket,
  ReactFlowErrorBoundary
};

export type {
  WorkflowDefinition,
  AgentConfig,
  WorkflowEdge,
  WorkflowVisualization,
  AgentMetrics,
  WorkflowExecution,
  ExecutionMessage,
  MCPServer,
  StreamEvent,
  ROWBOATNodeData,
  ROWBOATEdgeData,
  ROWBOATNode,
  ROWBOATEdge
};

export const ROWBOATProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  return (
    <ReactFlowProvider>
      {children}
    </ReactFlowProvider>
  );
};

export default function ROWBOATWithProvider(props: ROWBOATProps) {
  return (
    <ROWBOATProvider>
      <ROWBOAT {...props} />
    </ROWBOATProvider>
  );
}

// Streaming Workflow Executor
export const StreamingWorkflowExecutor: React.FC<{ workflowId?: string }> = ({ workflowId }) => {
  if (!workflowId) {
    return (
      <div className="p-8 text-center text-muted-foreground">
        Please select a workflow to execute
      </div>
    );
  }
  
  return <WorkflowExecutionPanel workflowId={workflowId} />;
};

// Enhanced Workflow List
export const EnhancedWorkflowList: React.FC = () => {
  const [workflows, setWorkflows] = React.useState<WorkflowDefinition[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [selectedWorkflow, setSelectedWorkflow] = React.useState<string | null>(null);
  const api = React.useMemo(() => new EnhancedROWBOATApiService(), []);

  React.useEffect(() => {
    loadWorkflows();
  }, []);

  const loadWorkflows = async () => {
    try {
      const list = await api.listWorkflows();
      setWorkflows(list);
      
      console.log('=== WORKFLOWS LIST OUTPUT ===');
      console.log('Total workflows:', list.length);
      console.log('Full workflow list:', list);
      
      list.forEach((workflow, index) => {
        console.log(`Workflow ${index + 1}:`, {
          name: workflow.name,
          description: workflow.description,
          agentCount: workflow.agents?.length,
          edgeCount: workflow.edges?.length,
          metadata: workflow.metadata
        });
      });
    } catch (error) {
      console.error('Failed to load workflows:', error);
    } finally {
      setLoading(false);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center p-8">
        <Loader2 className="w-8 h-8 animate-spin text-primary" />
      </div>
    );
  }

  return (
    <div className="rounded-lg border bg-card text-card-foreground shadow-sm p-6">
      <h2 className="text-2xl font-bold mb-4">Workflows</h2>
      
      {workflows.length === 0 ? (
        <p className="text-muted-foreground text-center py-8">
          No workflows found. Create your first workflow!
        </p>
      ) : (
        <div className="space-y-3">
          {workflows.map((workflow) => (
            <div
              key={workflow.id || workflow.name}
              className={`p-4 border rounded-lg cursor-pointer transition-colors ${
                selectedWorkflow === (workflow.id || workflow.name)
                  ? 'border-primary bg-primary/5'
                  : 'border-border hover:border-muted-foreground'
              }`}
              onClick={() => setSelectedWorkflow(workflow.id || workflow.name)}
            >
              <h3 className="font-semibold">{workflow.name}</h3>
              <p className="text-sm text-muted-foreground mt-1">{workflow.description}</p>
              <div className="mt-2 flex items-center gap-4 text-xs text-muted-foreground">
                <span>ID: {workflow.id}</span>
                <span>{workflow.agents.length} agents</span>
                <span>{workflow.edges.length} connections</span>
                {workflow.created_at && (
                  <span>Created {new Date(workflow.created_at).toLocaleDateString()}</span>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

// Enhanced ROWBOAT Dashboard - Full screen wrapper
export const EnhancedROWBOATDashboard: React.FC = () => {
  // Add styles to ensure full viewport usage
  React.useEffect(() => {
    // Store original body styles
    const originalStyles = {
      margin: document.body.style.margin,
      padding: document.body.style.padding,
      overflow: document.body.style.overflow,
      height: document.body.style.height
    };

    // Apply full screen styles
    document.body.style.margin = '0';
    document.body.style.padding = '0';
    document.body.style.overflow = 'hidden';
    document.body.style.height = '100vh';
    
    // Also ensure html element is full height
    document.documentElement.style.height = '100%';
    document.documentElement.style.overflow = 'hidden';

    // Cleanup on unmount
    return () => {
      document.body.style.margin = originalStyles.margin;
      document.body.style.padding = originalStyles.padding;
      document.body.style.overflow = originalStyles.overflow;
      document.body.style.height = originalStyles.height;
      document.documentElement.style.height = '';
      document.documentElement.style.overflow = '';
    };
  }, []);

  return (
    <div className="w-screen h-screen overflow-hidden">
      <ROWBOATWithProvider mode="full" />
    </div>
  );
};
// agentic-ui/ag-ui-client-enhanced.ts
// ponytail: flattened from the ag-ui-client-v2 -> enhanced inheritance chain.
// v2's own transport (connect/reconnect/pendingRequests/messageQueue) was
// unreachable — initialize() here never called super.initialize() — so only
// the EventEmitter and the initialized flag survived the merge.
import { subscribe, emit } from './ag-ui-client';

declare global {
  interface Window {
    aguiClient?: AGUIClientEnhanced;
  }
}

// Simple EventEmitter implementation for browser
class EventEmitter {
  private events: { [key: string]: Function[] } = {};

  on(event: string, listener: Function): void {
    if (!this.events[event]) {
      this.events[event] = [];
    }
    this.events[event].push(listener);
  }

  off(event: string, listener: Function): void {
    if (!this.events[event]) return;
    this.events[event] = this.events[event].filter(l => l !== listener);
  }

  emit(event: string, ...args: any[]): void {
    if (!this.events[event]) return;
    this.events[event].forEach(listener => listener(...args));
  }

  removeAllListeners(event?: string): void {
    if (event) {
      delete this.events[event];
    } else {
      this.events = {};
    }
  }
}

export class AGUIClientEnhanced extends EventEmitter {
  private static instance: AGUIClientEnhanced;
  private existingWs: WebSocket | null = null;
  private isInitialized = false;
  private capabilities: Record<string, any> = {};

  private constructor() {
    super();

    // Subscribe to AG-UI events from components
    subscribe((event) => {
      if (event.type === 'toolCall') {
        this.handleComponentToolCall(event.payload);
      } else if (event.type === 'agentResponse') {
        this.handleComponentResponse(event.payload);
      }
    });
  }

  static getInstance(): AGUIClientEnhanced {
    if (!AGUIClientEnhanced.instance) {
      AGUIClientEnhanced.instance = new AGUIClientEnhanced();

      // Make available globally
      if (typeof window !== 'undefined') {
        window.aguiClient = AGUIClientEnhanced.instance;
      }
    }
    return AGUIClientEnhanced.instance;
  }

  public get initialized(): boolean {
    return this.isInitialized;
  }

  public get clientCapabilities(): Record<string, any> {
    return { ...this.capabilities };
  }

  // IMPORTANT: Never create a separate WebSocket — always wait for the
  // shared connection from useWebSocket via onWebSocketConnected().
  async initialize(_wsUrl?: string, _options?: { skipHandshake?: boolean }): Promise<void> {
    if (this.existingWs && this.existingWs.readyState === WebSocket.OPEN) {
      this.isInitialized = true;
      this.emit('initialized', {});
      return;
    }

    console.log('AG-UI: Waiting for shared WebSocket from useWebSocket hook');
    this.isInitialized = true;
    this.emit('initialized', {});
  }

  // Bridge methods for WebSocket integration
  onWebSocketConnected(ws: WebSocket): void {
    this.existingWs = ws;

    // Mark as initialized if not already
    if (!this.initialized) {
      this.isInitialized = true;
      this.emit('initialized', {});
    }

    this.emit('ws-connected', ws);
  }

  onWebSocketDisconnected(): void {
    this.existingWs = null;
    this.isInitialized = false;
    this.emit('ws-disconnected');
  }

  onWebSocketMessage(data: any): void {
    // Check if this is an AG-UI component response
    if (data.type === 'AGENT_RESPONSE' && data.content?.text) {
      try {
        const parsed = JSON.parse(data.content.text);
        if (this.isAGUIComponent(parsed)) {
          emit({
            type: 'renderComponent',
            payload: {
              componentName: parsed.type.toLowerCase(),
              props: parsed.props
            }
          });
        } else if (Array.isArray(parsed)) {
          parsed.forEach(comp => {
            if (this.isAGUIComponent(comp)) {
              emit({
                type: 'renderComponent',
                payload: {
                  componentName: comp.type.toLowerCase(),
                  props: comp.props
                }
              });
            }
          });
        }
      } catch (e) {
        // Not JSON, ignore
      }
    }
  }

  setWebSocket(ws: WebSocket | null): void {
    this.existingWs = ws;
    this.emit('ws-set', ws);
  }

  async sendRequest(method: string, params: Record<string, any>): Promise<any> {
    // For AG-UI protocol methods, return mock responses
    if (method === 'initialize') {
      return { capabilities: { tools: true, components: true } };
    }

    if (method === 'tools/list') {
      return { tools: [] };
    }

    // For tool calls, use the existing WebSocket format
    if (method === 'tools/call' && this.existingWs && this.existingWs.readyState === WebSocket.OPEN) {
      const message = {
        type: params.name,
        content: params.arguments
      };

      this.existingWs.send(JSON.stringify(message));

      // The shared WebSocket doesn't support request/response — resolve immediately
      return { success: true };
    }

    // ponytail: pre-connect requests fail fast (the old fallback queued them
    // into dead machinery and rejected after a guaranteed 30s timeout). Add a
    // real queue flushed in onWebSocketConnected() if components legitimately
    // need to call tools before the shared socket opens.
    throw new Error(`AG-UI: cannot send '${method}' — shared WebSocket not connected`);
  }

  async listTools(): Promise<any[]> {
    return this.sendRequest('tools/list', {});
  }

  async callTool(name: string, args: Record<string, any>): Promise<any> {
    if (!this.isInitialized) {
      throw new Error('Client not initialized');
    }

    try {
      const result = await this.sendRequest('tools/call', {
        name,
        arguments: args
      });

      emit({
        type: 'toolResult',
        payload: { tool: name, result }
      });

      return result;
    } catch (error) {
      emit({
        type: 'toolError',
        payload: {
          tool: name,
          error: error instanceof Error ? error.message : String(error)
        }
      });
      throw error;
    }
  }

  private isAGUIComponent(obj: any): boolean {
    return obj && typeof obj === 'object' && 'type' in obj && 'props' in obj;
  }

  private async handleComponentToolCall(payload: { tool: string; args: any }) {
    try {
      const result = await this.callTool(payload.tool, payload.args);

      emit({
        type: 'toolResult',
        payload: {
          tool: payload.tool,
          result
        }
      });
    } catch (error) {
      emit({
        type: 'toolError',
        payload: {
          tool: payload.tool,
          error: error instanceof Error ? error.message : String(error)
        }
      });
    }
  }

  private handleComponentResponse(payload: any) {
    // Handle responses from components
    this.emit('component-response', payload);
  }

  async close(): Promise<void> {
    if (this.existingWs) {
      this.existingWs.close();
      this.existingWs = null;
    }
    this.isInitialized = false;
  }
}

// Auto-initialize singleton
if (typeof window !== 'undefined') {
  AGUIClientEnhanced.getInstance();
}

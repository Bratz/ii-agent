// agentic-ui/ag-ui-client-enhanced.ts
import { EventEmitter } from 'events';
import { subscribe, emit } from './ag-ui-client';
import { AGUIClient } from './ag-ui-client-v2';

declare global {
  interface Window {
    aguiClient?: AGUIClientEnhanced;
  }
}

export class AGUIClientEnhanced extends AGUIClient {
  private static instance: AGUIClientEnhanced;
  private existingWs: WebSocket | null = null;
  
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
  
  // Override initialize to work with existing WebSocket
  async initialize(wsUrl: string, options?: { skipHandshake?: boolean }): Promise<void> {
    // If we already have a WebSocket from the main app, use it
    if (this.existingWs && this.existingWs.readyState === WebSocket.OPEN) {
      // Use the existing WebSocket instead of creating a new one
      (this as any).ws = this.existingWs;
      (this as any).isInitialized = true;
      this.emit('initialized', {});
      return;
    }
    
    // Otherwise, try parent implementation with skipHandshake
    try {
      await super.initialize(wsUrl, { skipHandshake: true, ...options });
    } catch (error) {
      console.warn('AG-UI initialization failed, marking as initialized anyway:', error);
      (this as any).isInitialized = true;
      this.emit('initialized', {});
    }
  }
  
  // Bridge methods for WebSocket integration
  onWebSocketConnected(ws: WebSocket): void {
    this.existingWs = ws;
    (this as any).ws = ws;
    
    // Mark as initialized if not already
    if (!this.initialized) {
      (this as any).isInitialized = true;
      this.emit('initialized', {});
    }
    
    this.emit('ws-connected', ws);
  }
  
  onWebSocketDisconnected(): void {
    this.existingWs = null;
    (this as any).ws = null;
    (this as any).isInitialized = false;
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
    (this as any).ws = ws;
    this.emit('ws-set', ws);
  }
  
  // Override sendRequest to work with the existing WebSocket format
  async sendRequest(method: string, params: Record<string, any>): Promise<any> {
    // For AG-UI protocol methods, return mock responses
    if (method === 'initialize') {
      return Promise.resolve({ 
        capabilities: { 
          tools: true,
          components: true 
        } 
      });
    }
    
    if (method === 'tools/list') {
      return Promise.resolve({ 
        tools: [] 
      });
    }
    
    // For tool calls, use the existing WebSocket format
    if (method === 'tools/call' && this.existingWs && this.existingWs.readyState === WebSocket.OPEN) {
      const message = {
        type: params.name,
        content: params.arguments
      };
      
      this.existingWs.send(JSON.stringify(message));
      
      // Since the current WebSocket doesn't support request/response,
      // just resolve immediately
      return Promise.resolve({ success: true });
    }
    
    // For other methods, try the parent implementation
    return super.sendRequest(method, params);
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
  
  // Override parent's callTool to add component notification
  async callTool(name: string, args: Record<string, any>): Promise<any> {
    try {
      const result = await super.callTool(name, args);
      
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
}

// Auto-initialize singleton
if (typeof window !== 'undefined') {
  AGUIClientEnhanced.getInstance();
}
// agentic-ui/ag-ui-client-v2.ts
// import { EventEmitter } from 'events';

interface AGUIRequest {
  id: string;
  method: string;
  params: Record<string, any>;
  timestamp: number;
}

interface AGUIResponse {
  id: string;
  result?: any;
  error?: {
    code: string;
    message: string;
    data?: any;
  };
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


export class AGUIClient extends EventEmitter {
  private ws: WebSocket | null = null;
  private pendingRequests = new Map<string, {
    resolve: (value: any) => void;
    reject: (error: any) => void;
    timeout: NodeJS.Timeout;
  }>();
  private capabilities: Record<string, any> = {};
  private messageQueue: AGUIRequest[] = [];
  private isInitialized = false;

  public get initialized(): boolean {
    return this.isInitialized;
  }

  public get clientCapabilities(): Record<string, any> {
    return { ...this.capabilities }; // Return a copy to prevent external modification
  }

    async initialize(wsUrl: string, options?: { skipHandshake?: boolean }): Promise<void> {
    await this.connect(wsUrl);
    
    // Skip the handshake if requested
    if (options?.skipHandshake) {
        this.isInitialized = true;
        this.emit('initialized', {});
        return;
    }
    
    try {
        // Send initialization request
        const initResponse = await this.sendRequest('initialize', {
        clientInfo: {
            name: 'ag-ui-client',
            version: '2.0.0'
        }
        });
        
        this.capabilities = initResponse.capabilities || {};
    } catch (error) {
        console.warn('Server does not support AG-UI protocol:', error);
        this.capabilities = {};
    }
    
    this.isInitialized = true;
    this.emit('initialized', this.capabilities);
    }

  
  private async connect(wsUrl: string): Promise<void> {
    return new Promise((resolve, reject) => {
      this.ws = new WebSocket(wsUrl);
      
      this.ws.onopen = () => {
        this.emit('connected');
        this.flushMessageQueue();
        resolve();
      };
      
      this.ws.onmessage = (event) => {
        this.handleMessage(JSON.parse(event.data));
      };
      
      this.ws.onerror = (error) => {
        this.emit('error', error);
        reject(error);
      };
      
      this.ws.onclose = () => {
        this.emit('disconnected');
        this.attemptReconnect(wsUrl);
      };
    });
  }

  async callTool(name: string, args: Record<string, any>): Promise<any> {
    if (!this.isInitialized) {
      throw new Error('Client not initialized');
    }
    
    return this.sendRequest('tools/call', {
      name,
      arguments: args
    });
  }

  async listTools(): Promise<any[]> {
    return this.sendRequest('tools/list', {});
  }

  async sendRequest(method: string, params: Record<string, any>): Promise<any> {
    const request: AGUIRequest = {
      id: this.generateId(),
      method,
      params,
      timestamp: Date.now()
    };
    
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => {
        this.pendingRequests.delete(request.id);
        reject(new Error(`Request ${method} timed out`));
      }, 30000);
      
      this.pendingRequests.set(request.id, { resolve, reject, timeout });
      
      if (this.ws && this.ws.readyState === WebSocket.OPEN) {
        this.ws.send(JSON.stringify(request));
      } else {
        this.messageQueue.push(request);
      }
    });
  }

  private handleMessage(message: AGUIResponse): void {
    const pending = this.pendingRequests.get(message.id);
    if (pending) {
      clearTimeout(pending.timeout);
      this.pendingRequests.delete(message.id);
      
      if (message.error) {
        pending.reject(new Error(message.error.message));
      } else {
        pending.resolve(message.result);
      }
    } else {
      // Handle server-initiated messages
      this.emit('server-message', message);
    }
  }

  private flushMessageQueue(): void {
    while (this.messageQueue.length > 0 && this.ws?.readyState === WebSocket.OPEN) {
      const request = this.messageQueue.shift()!;
      this.ws.send(JSON.stringify(request));
    }
  }

  private generateId(): string {
    return `${Date.now()}-${Math.random().toString(36).substring(2, 9)}`;
  }

  private async attemptReconnect(wsUrl: string): Promise<void> {
    // Implement exponential backoff
    let attempts = 0;
    const maxAttempts = 5;
    
    while (attempts < maxAttempts && (!this.ws || this.ws.readyState !== WebSocket.OPEN)) {
      await new Promise(resolve => setTimeout(resolve, Math.min(1000 * Math.pow(2, attempts), 30000)));
      
      try {
        await this.connect(wsUrl);
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
          // Re-initialize after reconnection
          await this.initialize(wsUrl);
          break;
        }
      } catch (error) {
        attempts++;
      }
    }
  }

  async close(): Promise<void> {
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
    this.isInitialized = false;
    this.pendingRequests.clear();
    this.messageQueue = [];
  }
}
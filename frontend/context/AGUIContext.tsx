// context/AGUIContext.tsx
import React, { createContext, useContext, useEffect, useState, useCallback } from 'react';
import { AGUIClientEnhanced } from '@/agentic-ui/ag-ui-client-enhanced';

interface AGUIContextValue {
  callTool: (name: string, args: any) => Promise<any>;
  listTools: () => Promise<any[]>;
  isReady: boolean;
  capabilities: Record<string, any>;
  subscribe: (event: string, handler: Function) => () => void;
}

const AGUIContext = createContext<AGUIContextValue | null>(null);

export function AGUIProvider({ children }: { children: React.ReactNode }) {
  const [client] = useState(() => AGUIClientEnhanced.getInstance());
  const [isReady, setIsReady] = useState(false);
  const [capabilities, setCapabilities] = useState({});
  
  useEffect(() => {
    // Do NOT create a separate WebSocket here. The main useWebSocket hook
    // manages the single connection and notifies aguiClient via
    // onWebSocketConnected(). We only listen for lifecycle events.

    const initializeWithoutWs = () => {
      // Mark as initialized without creating a WebSocket — the main
      // useWebSocket hook will call aguiClient.onWebSocketConnected()
      // once the shared connection is open.
      if (!client.initialized) {
        (client as any).isInitialized = true;
        client.emit('initialized', {});
      }
      setIsReady(true);
      setCapabilities(client.clientCapabilities || {});
    };

    // Set up event listeners
    const handleInitialized = (caps: any) => {
      setCapabilities(caps);
      setIsReady(true);
    };

    const handleDisconnected = () => {
      setIsReady(false);
    };

    const handleConnected = () => {
      console.log('AG-UI client connected via shared WebSocket');
      setIsReady(true);
    };

    client.on('initialized', handleInitialized);
    client.on('disconnected', handleDisconnected);
    client.on('connected', handleConnected);
    // Also listen for the ws-connected event from the enhanced client
    client.on('ws-connected', handleConnected);

    // Initialize without creating a new WebSocket
    initializeWithoutWs();

    return () => {
      client.off('initialized', handleInitialized);
      client.off('disconnected', handleDisconnected);
      client.off('connected', handleConnected);
      client.off('ws-connected', handleConnected);
    };
  }, [client]);
  
  const callTool = useCallback(async (name: string, args: any) => {
    return client.callTool(name, args);
  }, [client]);
  
  const listTools = useCallback(async () => {
    return client.listTools();
  }, [client]);
  
  const subscribe = useCallback((event: string, handler: Function) => {
    client.on(event, handler);
    return () => client.off(event, handler);
  }, [client]);
  
  const value: AGUIContextValue = {
    callTool,
    listTools,
    isReady,
    capabilities,
    subscribe
  };
  
  return (
    <AGUIContext.Provider value={value}>
      {children}
    </AGUIContext.Provider>
  );
}

export function useAGUI() {
  const context = useContext(AGUIContext);
  if (!context) {
    throw new Error('useAGUI must be used within AGUIProvider');
  }
  return context;
}
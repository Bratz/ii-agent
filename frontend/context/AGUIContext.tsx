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
    // Use the existing WebSocket URL
    const wsUrl = `${process.env.NEXT_PUBLIC_API_URL}/ws`;
    
    const initializeClient = async () => {
      try {
        // Check if already initialized
        if (!client.initialized) {
          await client.initialize(wsUrl);
        }
        setIsReady(true);
        setCapabilities(client.clientCapabilities || {});
      } catch (error) {
        console.error('Failed to initialize AG-UI client:', error);
        // Will retry on reconnection
      }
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
      console.log('AG-UI client connected');
      // Re-initialize if needed
      if (!client.initialized) {
        initializeClient();
      }
    };
    
    client.on('initialized', handleInitialized);
    client.on('disconnected', handleDisconnected);
    client.on('connected', handleConnected);
    
    // Initialize on mount
    initializeClient();
    
    return () => {
      client.off('initialized', handleInitialized);
      client.off('disconnected', handleDisconnected);
      client.off('connected', handleConnected);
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
// hooks/use-websocket.tsx
import { AgentEvent, WebSocketConnectionState, Message } from "@/typings/agent";
import { useState, useEffect, useRef, useCallback } from "react";
import { toast } from "sonner";
import { useAppContext } from "@/context/app-context";
import { generateUniqueId } from '@/utils/id-generator';

interface WebSocketMessageContent {
  [key: string]: unknown;
}

export function useWebSocket(
  deviceId: string,
  isReplayMode: boolean,
  handleEvent: (
    data: {
      id: string;
      type: AgentEvent;
      content: Record<string, unknown>;
    },
    workspacePath?: string
  ) => void
) {
  const [socket, setSocket] = useState<WebSocket | null>(null);
  const { dispatch } = useAppContext();
  
  // Use ReturnType for browser timer
  const reconnectTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const reconnectAttemptsRef = useRef(0);
  const isConnectingRef = useRef(false);
  const isMountedRef = useRef(true);
  
  const maxReconnectAttempts = 5;

  const connectWebSocket = useCallback(() => {
    // Don't connect until we have a real device ID — avoids sessions stored with ""
    if (!deviceId) {
      return;
    }
    // Prevent multiple simultaneous connections
    if (isConnectingRef.current || socket?.readyState === WebSocket.OPEN) {
      return;
    }
    
    isConnectingRef.current = true;
    
    dispatch({
      type: "SET_WS_CONNECTION_STATE",
      payload: WebSocketConnectionState.CONNECTING,
    });

    const token = document.cookie
      .split('; ')
      .find(row => row.startsWith('auth-token='))
      ?.split('=')[1];
      
    const params = new URLSearchParams({ 
      device_id: deviceId,
      ...(token && { auth_token: token })
    });
    
    const ws = new WebSocket(
      `${process.env.NEXT_PUBLIC_API_URL}/ws?${params.toString()}`
    );

    ws.onopen = () => {
      if (!isMountedRef.current) return;
      
      console.log("WebSocket connection established");
      isConnectingRef.current = false;
      reconnectAttemptsRef.current = 0;
      
      dispatch({
        type: "SET_WS_CONNECTION_STATE",
        payload: WebSocketConnectionState.CONNECTED,
      });
      
      // Request workspace info
      ws.send(
        JSON.stringify({
          type: "workspace_info",
          content: {},
        })
      );
      
      // Notify AG-UI client if it exists
      if (typeof window !== 'undefined' && window.aguiClient) {
        window.aguiClient.onWebSocketConnected(ws);
      }
    };

    ws.onmessage = (event) => {
      if (!isMountedRef.current) return;
      
      try {
        const data = JSON.parse(event.data);

        // Debug: log A2UI events at WebSocket level
        if (data.type === "a2ui_surface") {
          console.log("[WS] Received a2ui_surface event:", JSON.stringify(data).slice(0, 500));
        }

        // Always handle the event through the normal flow
        handleEvent({
          ...data,
          id: data.id || generateUniqueId(data.type)
        });
        
        // Also notify AG-UI client if it's interested
        if (typeof window !== 'undefined' && window.aguiClient) {
          window.aguiClient.onWebSocketMessage(data);
        }
      } catch (error) {
        console.error("Error parsing WebSocket data:", error);
      }
    };

    ws.onerror = (error) => {
      if (!isMountedRef.current) return;
      
      console.error("WebSocket error:", error);
      dispatch({
        type: "SET_WS_CONNECTION_STATE",
        payload: WebSocketConnectionState.DISCONNECTED,
      });
    };

    ws.onclose = () => {
      if (!isMountedRef.current) return;
      
      console.log("WebSocket connection closed");
      isConnectingRef.current = false;
      
      dispatch({
        type: "SET_WS_CONNECTION_STATE",
        payload: WebSocketConnectionState.DISCONNECTED,
      });
      
      setSocket(null);
      
      // Notify AG-UI client
      if (typeof window !== 'undefined' && window.aguiClient) {
        window.aguiClient.onWebSocketDisconnected();
      }
      
      // Attempt reconnection with exponential backoff
      if (!isReplayMode && reconnectAttemptsRef.current < maxReconnectAttempts) {
        const delay = Math.min(1000 * Math.pow(2, reconnectAttemptsRef.current), 30000);
        reconnectAttemptsRef.current++;
        
        console.log(`Attempting reconnection ${reconnectAttemptsRef.current}/${maxReconnectAttempts} in ${delay}ms`);
        reconnectTimeoutRef.current = setTimeout(() => {
          if (isMountedRef.current) {
            connectWebSocket();
          }
        }, delay);
      }
    };

    setSocket(ws);
  }, [deviceId, dispatch, handleEvent, isReplayMode]);

  const sendMessage = useCallback((payload: {
    type: string;
    content: WebSocketMessageContent;
  }) => {
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      toast.error("WebSocket connection is not open. Please try again.");
      return false;
    }
    
    // Add unique ID to all messages
    const messageWithId = {
      ...payload,
      id: generateUniqueId(payload.type),
    };
    
    socket.send(JSON.stringify(messageWithId));
    return true;
  }, [socket]);

  // Initial connection
  useEffect(() => {
    isMountedRef.current = true;
    
    if (!isReplayMode) {
      connectWebSocket();
    }

    return () => {
      isMountedRef.current = false;
      
      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current);
      }
      
      if (socket?.readyState === WebSocket.OPEN) {
        socket.close();
      }
    };
  }, []); // Empty dependency array - connect only once on mount

  // Expose socket for AG-UI client to use
  useEffect(() => {
    if (typeof window !== 'undefined' && window.aguiClient && socket) {
      window.aguiClient.setWebSocket(socket);
    }
  }, [socket]);

  return { 
    socket, 
    sendMessage,
    isConnected: socket?.readyState === WebSocket.OPEN 
  };
}
// hooks/use-websocket.tsx
import { AgentEvent, WebSocketConnectionState, Message } from "@/typings/agent";
import { useState, useEffect, useRef, useCallback } from "react";
import { toast } from "sonner";
import { useAppContext } from "@/context/app-context";
import { generateUniqueId } from '@/utils/id-generator';

interface WebSocketMessageContent {
  [key: string]: unknown;
}

// ── Module-level singleton to prevent duplicate WebSocket connections ──
// This ensures only ONE WebSocket exists per browser tab, regardless of
// how many times useWebSocket() is called or React StrictMode double-mounts.
let _globalWs: WebSocket | null = null;
let _globalWsDeviceId: string | null = null;
let _globalWsConnecting = false;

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

  // Use a ref for the WebSocket so cleanup always sees the current instance
  const wsRef = useRef<WebSocket | null>(null);
  // Use a ref for handleEvent so the WS callbacks always call the latest version
  const handleEventRef = useRef(handleEvent);
  handleEventRef.current = handleEvent;

  // Use ReturnType for browser timer
  const reconnectTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const reconnectAttemptsRef = useRef(0);
  const isMountedRef = useRef(true);

  const maxReconnectAttempts = 5;

  const connectWebSocket = useCallback(() => {
    // Don't connect until we have a real device ID — avoids sessions stored with ""
    if (!deviceId) {
      return;
    }

    // ── Singleton guard: reuse existing global connection if valid ──
    if (
      _globalWs &&
      (_globalWs.readyState === WebSocket.OPEN || _globalWs.readyState === WebSocket.CONNECTING) &&
      _globalWsDeviceId === deviceId
    ) {
      // Already have a good connection for this device — just adopt it
      if (wsRef.current !== _globalWs) {
        wsRef.current = _globalWs;
        setSocket(_globalWs);
      }
      return;
    }

    // Prevent multiple simultaneous connection attempts
    if (_globalWsConnecting) {
      return;
    }

    _globalWsConnecting = true;
    _globalWsDeviceId = deviceId;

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

    // Store in module-level singleton immediately
    _globalWs = ws;
    wsRef.current = ws;

    ws.onopen = () => {
      if (!isMountedRef.current) {
        ws.close();
        return;
      }

      console.log("WebSocket connection established");
      _globalWsConnecting = false;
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

        // Handle reauth_required from backend (OAuth token expired)
        if (data.type === "reauth_required") {
          console.warn("[WS] OAuth re-authentication required:", data.message);
          // Dispatch custom event so any UI component can show a banner/toast
          window.dispatchEvent(new CustomEvent("reauth_required", { detail: data }));
          return;
        }

        // Debug: log A2UI events at WebSocket level
        if (data.type === "a2ui_surface") {
          console.log("[WS] Received a2ui_surface event:", JSON.stringify(data).slice(0, 500));
        }

        // Always handle the event through the normal flow (use ref for latest handler)
        handleEventRef.current({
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
      _globalWsConnecting = false;
      dispatch({
        type: "SET_WS_CONNECTION_STATE",
        payload: WebSocketConnectionState.DISCONNECTED,
      });
    };

    ws.onclose = () => {
      _globalWsConnecting = false;

      // Clear the global singleton since this connection is dead
      if (_globalWs === ws) {
        _globalWs = null;
        _globalWsDeviceId = null;
      }

      if (!isMountedRef.current) return;

      console.log("WebSocket connection closed");

      dispatch({
        type: "SET_WS_CONNECTION_STATE",
        payload: WebSocketConnectionState.DISCONNECTED,
      });

      wsRef.current = null;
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
  }, [deviceId, dispatch, isReplayMode]);
  // Note: handleEvent removed from deps — we use handleEventRef instead
  // to avoid recreating connectWebSocket on every render.

  const sendMessage = useCallback((payload: {
    type: string;
    content: WebSocketMessageContent;
  }) => {
    const currentWs = wsRef.current;
    if (!currentWs || currentWs.readyState !== WebSocket.OPEN) {
      toast.error("WebSocket connection is not open. Please try again.");
      return false;
    }

    // Add unique ID to all messages
    const messageWithId = {
      ...payload,
      id: generateUniqueId(payload.type),
    };

    currentWs.send(JSON.stringify(messageWithId));
    return true;
  }, []);
  // sendMessage uses wsRef (always current) so no state deps needed.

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

      // Close the actual WebSocket via ref (not stale state)
      const ws = wsRef.current;
      if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
        ws.close();
      }
      wsRef.current = null;

      // Clear global singleton on unmount so a fresh mount can reconnect
      _globalWs = null;
      _globalWsDeviceId = null;
      _globalWsConnecting = false;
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

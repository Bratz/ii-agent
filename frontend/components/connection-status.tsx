import { Radio, Wifi, WifiOff, RefreshCw } from "lucide-react";
import { useAppContext } from "@/context/app-context";
import { WebSocketConnectionState } from "@/typings/agent";
import { useState, useEffect } from "react";

export default function ConnectionStatus() {
  const { state } = useAppContext();
  const { wsConnectionState } = state;
  const [showConnected, setShowConnected] = useState(false);
  const [isReconnecting, setIsReconnecting] = useState(false);

  // Show "Connected" briefly then hide
  useEffect(() => {
    if (wsConnectionState === WebSocketConnectionState.CONNECTED) {
      setShowConnected(true);
      setIsReconnecting(false);
      const timer = setTimeout(() => setShowConnected(false), 3000);
      return () => clearTimeout(timer);
    }
  }, [wsConnectionState]);

  const handleReconnect = () => {
    setIsReconnecting(true);
    // Trigger reconnect by reloading — the WebSocket hook will re-establish
    window.location.reload();
  };

  // Connected state — show briefly then fade
  if (wsConnectionState === WebSocketConnectionState.CONNECTED) {
    if (!showConnected) return null;
    return (
      <div className="fixed bottom-4 right-4 flex items-center gap-2 bg-muted px-3 py-2 rounded-full transition-opacity duration-500">
        <Wifi className="size-4 text-success" />
        <span className="text-success text-sm">Connected</span>
      </div>
    );
  }

  // Connecting state
  if (wsConnectionState === WebSocketConnectionState.CONNECTING) {
    return (
      <div className="fixed bottom-4 right-4 flex items-center gap-2 bg-muted px-3 py-2 rounded-full">
        <Radio className="size-4 text-warn animate-pulse" />
        <span className="text-warn text-sm">Connecting...</span>
      </div>
    );
  }

  // Disconnected state — prominent banner
  return (
    <>
      {/* Corner badge */}
      <div className="fixed bottom-4 right-4 flex items-center gap-2 bg-destructive/10 border border-destructive/30 px-3 py-2 rounded-full z-50">
        <WifiOff className="size-4 text-destructive" />
        <span className="text-destructive text-sm font-medium">Disconnected</span>
        <button
          onClick={handleReconnect}
          disabled={isReconnecting}
          className="ml-1 p-1 rounded-full hover:bg-destructive/20 transition-colors disabled:opacity-50"
        >
          <RefreshCw className={`size-3.5 text-destructive ${isReconnecting ? 'animate-spin' : ''}`} />
        </button>
      </div>
      {/* Inline banner at top of chat area */}
      <div className="fixed top-20 left-1/2 -translate-x-1/2 z-40 flex items-center gap-3 bg-destructive/10 border border-destructive/30 px-4 py-2.5 rounded-lg shadow-lg max-w-md">
        <WifiOff className="size-4 text-destructive flex-shrink-0" />
        <div className="flex-1">
          <p className="text-sm font-medium text-destructive">Connection lost</p>
          <p className="text-xs text-muted-foreground">Messages will not be sent until reconnected.</p>
        </div>
        <button
          onClick={handleReconnect}
          disabled={isReconnecting}
          className="px-3 py-1.5 text-xs font-medium rounded bg-destructive text-white hover:bg-destructive/90 transition-colors disabled:opacity-50"
        >
          {isReconnecting ? 'Reconnecting...' : 'Reconnect'}
        </button>
      </div>
    </>
  );
}

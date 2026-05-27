import { Radio, Wifi, WifiOff } from "lucide-react";
import { useAppContext } from "@/context/app-context";
import { WebSocketConnectionState } from "@/typings/agent";

export default function ConnectionStatus() {
  const { state } = useAppContext();
  const { wsConnectionState } = state;

  return (
    <div className="fixed bottom-4 right-4 flex items-center gap-2 bg-muted/50 backdrop-blur-sm px-3 py-2 rounded-full">
      {wsConnectionState === WebSocketConnectionState.CONNECTING && (
        <>
          <Radio className="h-4 w-4 text-warn animate-pulse" />
          <span className="text-warn text-sm">Connecting...</span>
        </>
      )}
      {wsConnectionState === WebSocketConnectionState.CONNECTED && (
        <>
          <Wifi className="h-4 w-4 text-success" />
          <span className="text-success text-sm">Connected</span>
        </>
      )}
      {wsConnectionState === WebSocketConnectionState.DISCONNECTED && (
        <>
          <WifiOff className="h-4 w-4 text-danger" />
          <span className="text-danger text-sm">Disconnected</span>
        </>
      )}
    </div>
  );
}

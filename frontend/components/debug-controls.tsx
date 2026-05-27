import { Bug, BarChart3 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAppContext } from "@/context/app-context";

export function DebugControls() {
  const { state, dispatch } = useAppContext();

  return (
    <div className="fixed top-20 left-4 flex flex-col gap-2 z-40">
      <Button
        variant="outline"
        size="icon"
        onClick={() => dispatch({ type: "TOGGLE_DEBUGGER", payload: !state.debuggerEnabled })}
        className={state.debuggerEnabled ? "bg-primary/20 border-primary" : ""}
        title="Toggle Debugger"
      >
        <Bug className="h-5 w-5" />
      </Button>
      
      <Button
        variant="outline"
        size="icon"
        onClick={() => dispatch({ type: "TOGGLE_MONITORING", payload: !state.monitoringEnabled })}
        className={state.monitoringEnabled ? "bg-primary/20 border-primary" : ""}
        title="Toggle Monitoring"
      >
        <BarChart3 className="h-5 w-5" />
      </Button>
    </div>
  );
}
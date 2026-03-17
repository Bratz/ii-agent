// hooks/use-agent-actions.ts
import { useCallback } from 'react';
import { useAGUI } from '@/context/AGUIContext';

export function useAgentActions() {
  const { callTool, isReady } = useAGUI();
  
  const executeAction = useCallback(async (action: string, params?: any) => {
    if (!isReady) {
      console.warn('AG-UI not ready, action queued:', action);
      // The AG-UI client will handle queuing internally
    }
    
    try {
      const result = await callTool(action, params || {});
      return { success: true, result };
    } catch (error: any) {
      console.error(`Action ${action} failed:`, error);
      return { success: false, error: error.message };
    }
  }, [callTool, isReady]);
  
  return {
    callTool: (tool: string, args: any) => executeAction(tool, args),
    sendAgentResponse: (msg: string) => executeAction('sendMessage', { message: msg }),
    
    // Banking-specific actions
    submitForm: async (formType: string, formData: any) => {
      // Map form types to appropriate endpoints
      const apiMapping: Record<string, string> = {
        'transfer': 'invoke_banking_api',
        'account_update': 'invoke_banking_api',
        'loan_application': 'invoke_banking_api'
      };
      
      const tool = apiMapping[formType] || 'submitForm';
      
      return executeAction(tool, {
        endpoint_name: formType,
        params: formData
      });
    },
    
    // Convenience methods
    actions: {
      callTool: (tool: string, args: any) => executeAction(tool, args),
      sendMessage: (message: string) => executeAction('sendMessage', { message }),
      submitForm: (formType: string, formData: any) => executeAction('submitForm', { formType, formData })
    },
    
    isReady
  };
}
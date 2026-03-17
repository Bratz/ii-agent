import React, { useState, useCallback, useEffect, useMemo } from 'react';
import { 
  Plus, Trash2, Settings, Play, Save, Eye, EyeOff, 
  ChevronRight, Sparkles, Users, Wrench, FileText, 
  ArrowRight, Check, X, Edit2, GripVertical, 
  Loader2, AlertCircle, Info, Bot, Code, 
  MessageSquare, Zap, RefreshCw, Send
} from 'lucide-react';

// Types for structured actions matching Reference Rowboat
interface ConfigAction {
  type: 'action';
  content: {
    config_type: 'agent' | 'tool' | 'prompt';
    action: 'create_new' | 'edit';
    name: string;
    change_description: string;
    config_changes: Record<string, any>;
    error?: string;
  };
}

interface TextAction {
  type: 'text';
  content: string;
}

type StructuredAction = ConfigAction | TextAction;

interface StructuredResponse {
  response: StructuredAction[];
}

// Workflow types
interface WorkflowAgent {
  name: string;
  type: 'conversation' | 'post_process' | 'escalation';
  description: string;
  disabled?: boolean;
  instructions: string;
  model: string;
  tools?: string[];
  ragDataSources?: string[];
  outputVisibility?: 'user_facing' | 'internal';
  controlType?: 'retain' | 'relinquish_to_parent' | 'relinquish_to_start';
  maxCallsPerParentAgent?: number;
  connectedAgents?: string[];
}

interface WorkflowTool {
  name: string;
  description: string;
  mockTool?: boolean;
  autoSubmitMockedResponse?: boolean;
  parameters: {
    type: 'object';
    properties: Record<string, any>;
    required: string[];
  };
}

interface WorkflowPrompt {
  name: string;
  type: 'base_prompt' | 'style_prompt' | 'greeting';
  prompt: string;
}

interface Workflow {
  name: string;
  agents: WorkflowAgent[];
  tools: WorkflowTool[];
  prompts: WorkflowPrompt[];
  startAgent: string;
}

// Step definitions
type StepType = 'describe' | 'review-actions' | 'configure' | 'finalize';

interface BuilderState {
  description: string;
  generatedActions: StructuredAction[];
  appliedActions: Set<string>;
  workflow: Workflow;
  isGenerating: boolean;
  error: string | null;
  currentStep: StepType;
}

// Main Component
export const StructuredWorkflowBuilder: React.FC<{
  onComplete?: (workflow: Workflow) => void;
  onCancel?: () => void;
  copilotApi?: (prompt: string, workflow: Workflow) => Promise<StructuredResponse>;
  defaultModel?: string;
}> = ({ 
  onComplete, 
  onCancel,
  copilotApi,
  defaultModel = 'gpt-4o'
}) => {
  const [state, setState] = useState<BuilderState>({
    description: '',
    generatedActions: [],
    appliedActions: new Set(),
    workflow: {
      name: 'New Workflow',
      agents: [],
      tools: [],
      prompts: [],
      startAgent: ''
    },
    isGenerating: false,
    error: null,
    currentStep: 'describe'
  });

  // Mock copilot API if not provided
  const generateStructuredActions = useCallback(async (
    description: string, 
    workflow: Workflow
  ): Promise<StructuredResponse> => {
    if (copilotApi) {
      return copilotApi(description, workflow);
    }

    // Mock implementation for demo
    await new Promise(resolve => setTimeout(resolve, 2000));
    
    // Parse description to generate actions
    const actions: StructuredAction[] = [];
    
    // Add explanatory text
    actions.push({
      type: 'text',
      content: 'I\'ll help you create a workflow based on your description. Here are the agents and tools I\'ll create:'
    });

    // Generate agents based on keywords
    if (description.toLowerCase().includes('customer support')) {
      actions.push({
        type: 'action',
        content: {
          config_type: 'agent',
          action: 'create_new',
          name: 'CustomerTriage',
          change_description: 'Create a triage agent to handle initial customer inquiries',
          config_changes: {
            type: 'conversation',
            description: 'Handles initial customer contact and routing',
            instructions: 'Greet customers warmly and identify their needs. Route to @BillingSupport for payment issues or @TechnicalSupport for product issues.',
            outputVisibility: 'user_facing',
            controlType: 'retain',
            model: defaultModel,
            connectedAgents: ['BillingSupport', 'TechnicalSupport']
          }
        }
      });

      actions.push({
        type: 'action',
        content: {
          config_type: 'agent',
          action: 'create_new',
          name: 'BillingSupport',
          change_description: 'Create billing support specialist',
          config_changes: {
            type: 'conversation',
            description: 'Handles billing and payment inquiries',
            instructions: 'Help customers with billing questions, payment issues, and subscription management.',
            outputVisibility: 'user_facing',
            controlType: 'relinquish_to_parent',
            model: defaultModel,
            maxCallsPerParentAgent: 3
          }
        }
      });

      actions.push({
        type: 'action',
        content: {
          config_type: 'agent',
          action: 'create_new',
          name: 'TechnicalSupport',
          change_description: 'Create technical support specialist',
          config_changes: {
            type: 'conversation',
            description: 'Handles technical issues and troubleshooting',
            instructions: 'Assist customers with technical problems, provide troubleshooting steps, and escalate complex issues.',
            outputVisibility: 'user_facing',
            controlType: 'relinquish_to_parent',
            model: defaultModel,
            maxCallsPerParentAgent: 3
          }
        }
      });

      // Add a tool
      actions.push({
        type: 'action',
        content: {
          config_type: 'tool',
          action: 'create_new',
          name: 'check_account_status',
          change_description: 'Create tool to check customer account status',
          config_changes: {
            description: 'Retrieves customer account information and status',
            mockTool: true,
            autoSubmitMockedResponse: true,
            parameters: {
              type: 'object',
              properties: {
                customer_id: {
                  type: 'string',
                  description: 'Customer ID or email'
                }
              },
              required: ['customer_id']
            }
          }
        }
      });
    } else {
      // Generic workflow
      actions.push({
        type: 'action',
        content: {
          config_type: 'agent',
          action: 'create_new',
          name: 'MainAgent',
          change_description: 'Create the main conversational agent',
          config_changes: {
            type: 'conversation',
            description: 'Primary agent for handling user interactions',
            instructions: 'Help users with their requests and provide accurate information.',
            outputVisibility: 'user_facing',
            controlType: 'retain',
            model: defaultModel
          }
        }
      });
    }

    // Add a greeting prompt
    actions.push({
      type: 'action',
      content: {
        config_type: 'prompt',
        action: 'create_new',
        name: 'greeting',
        change_description: 'Create a greeting prompt',
        config_changes: {
          type: 'greeting',
          prompt: 'Hello! Welcome to our service. How can I help you today?'
        }
      }
    });

    return { response: actions };
  }, [copilotApi, defaultModel]);

  // Generate actions from description
  const handleGenerateActions = useCallback(async () => {
    if (!state.description.trim()) {
      setState(prev => ({ ...prev, error: 'Please provide a description' }));
      return;
    }

    setState(prev => ({ 
      ...prev, 
      isGenerating: true, 
      error: null,
      generatedActions: [] 
    }));

    try {
      const response = await generateStructuredActions(
        state.description, 
        state.workflow
      );
      
      setState(prev => ({ 
        ...prev, 
        generatedActions: response.response,
        isGenerating: false,
        currentStep: 'review-actions'
      }));
    } catch (error) {
      setState(prev => ({ 
        ...prev, 
        error: error instanceof Error ? error.message : 'Failed to generate actions',
        isGenerating: false 
      }));
    }
  }, [state.description, state.workflow, generateStructuredActions]);

    // Apply a single action to the workflow
  const applyAction = useCallback((action: ConfigAction, actionKey: string) => {
    setState(prev => {
      // Check if already applied FIRST
      if (prev.appliedActions.has(actionKey)) {
        // Already applied, skip
        return prev;
      }
      
      const newWorkflow = { ...prev.workflow };
      const newAppliedActions = new Set(prev.appliedActions);
      
      // Mark as applied immediately
      newAppliedActions.add(actionKey);

      const { config_type, action: actionType, name, config_changes } = action.content;

      if (actionType === 'create_new') {
        switch (config_type) {
          case 'agent':
            // Check if agent already exists to prevent duplicates
            const existingAgent = newWorkflow.agents.find(a => a.name === name);
            if (!existingAgent) {
              newWorkflow.agents.push({
                name,
                ...config_changes
              } as WorkflowAgent);
              if (newWorkflow.agents.length === 1) {
                newWorkflow.startAgent = name;
              }
            }
            break;
          case 'tool':
            // Check if tool already exists
            const existingTool = newWorkflow.tools.find(t => t.name === name);
            if (!existingTool) {
              newWorkflow.tools.push({
                name,
                ...config_changes
              } as WorkflowTool);
            }
            break;
          case 'prompt':
            // Check if prompt already exists
            const existingPrompt = newWorkflow.prompts.find(p => p.name === name);
            if (!existingPrompt) {
              newWorkflow.prompts.push({
                name,
                ...config_changes
              } as WorkflowPrompt);
            }
            break;
        }
      } else if (actionType === 'edit') {
        // Handle edits (existing code is fine)
        switch (config_type) {
          case 'agent':
            const agentIndex = newWorkflow.agents.findIndex(a => a.name === name);
            if (agentIndex >= 0) {
              newWorkflow.agents[agentIndex] = {
                ...newWorkflow.agents[agentIndex],
                ...config_changes
              };
            }
            break;
          case 'tool':
            const toolIndex = newWorkflow.tools.findIndex(t => t.name === name);
            if (toolIndex >= 0) {
              newWorkflow.tools[toolIndex] = {
                ...newWorkflow.tools[toolIndex],
                ...config_changes
              };
            }
            break;
          case 'prompt':
            const promptIndex = newWorkflow.prompts.findIndex(p => p.name === name);
            if (promptIndex >= 0) {
              newWorkflow.prompts[promptIndex] = {
                ...newWorkflow.prompts[promptIndex],
                ...config_changes
              };
            }
            break;
        }
      }

      return {
        ...prev,
        workflow: newWorkflow,
        appliedActions: newAppliedActions
      };
    });
  }, []);

  const applyAllActions = useCallback(() => {
    setState(prev => {
      let newState = { ...prev };
      
      prev.generatedActions.forEach((action, index) => {
        if (action.type === 'action') {
          const actionKey = `action-${index}`;
          // Only apply if not already applied
          if (!newState.appliedActions.has(actionKey)) {
            // Apply the action inline to avoid multiple setState calls
            const { config_type, action: actionType, name, config_changes } = action.content;
            
            if (actionType === 'create_new') {
              switch (config_type) {
                case 'agent':
                  if (!newState.workflow.agents.find(a => a.name === name)) {
                    newState.workflow.agents.push({
                      name,
                      ...config_changes
                    } as WorkflowAgent);
                    if (newState.workflow.agents.length === 1) {
                      newState.workflow.startAgent = name;
                    }
                  }
                  break;
                case 'tool':
                  if (!newState.workflow.tools.find(t => t.name === name)) {
                    newState.workflow.tools.push({
                      name,
                      ...config_changes
                    } as WorkflowTool);
                  }
                  break;
                case 'prompt':
                  if (!newState.workflow.prompts.find(p => p.name === name)) {
                    newState.workflow.prompts.push({
                      name,
                      ...config_changes
                    } as WorkflowPrompt);
                  }
                  break;
              }
            }
            
            newState.appliedActions.add(actionKey);
          }
        }
      });
      
      return {
        ...newState,
        currentStep: 'configure'
      };
    });
  }, [state.generatedActions]);

  // Render current step
  const renderStep = () => {
    switch (state.currentStep) {
      case 'describe':
        return <DescribeStep state={state} setState={setState} onGenerate={handleGenerateActions} />;
      case 'review-actions':
        return <ReviewActionsStep 
          state={state} 
          onApplyAction={applyAction}
          onApplyAll={applyAllActions}
          onBack={() => setState(prev => ({ ...prev, currentStep: 'describe' }))}
        />;
      case 'configure':
        return <ConfigureStep 
          state={state} 
          setState={setState}
          onNext={() => setState(prev => ({ ...prev, currentStep: 'finalize' }))}
          onBack={() => setState(prev => ({ ...prev, currentStep: 'review-actions' }))}
        />;
      case 'finalize':
        return <FinalizeStep 
          workflow={state.workflow}
          onComplete={() => onComplete?.(state.workflow)}
          onBack={() => setState(prev => ({ ...prev, currentStep: 'configure' }))}
        />;
    }
  };

  return (
    <div className="max-w-6xl mx-auto p-6">
      {/* Progress indicator */}
      <div className="mb-8">
        <div className="flex items-center justify-between">
          {(['describe', 'review-actions', 'configure', 'finalize'] as const).map((step, index) => (
            <div key={step} className="flex items-center">
              <div className={`
                w-10 h-10 rounded-full flex items-center justify-center
                ${state.currentStep === step 
                  ? 'bg-blue-600 text-white' 
                  : index < ['describe', 'review-actions', 'configure', 'finalize'].indexOf(state.currentStep)
                    ? 'bg-green-500 text-white'
                    : 'bg-muted text-muted-foreground'
                }
              `}>
                {index < ['describe', 'review-actions', 'configure', 'finalize'].indexOf(state.currentStep) 
                  ? <Check className="w-5 h-5" />
                  : index + 1
                }
              </div>
              {index < 3 && (
                <div className={`w-24 h-1 mx-2 ${
                  index < ['describe', 'review-actions', 'configure', 'finalize'].indexOf(state.currentStep)
                    ? 'bg-green-500'
                    : 'bg-muted'
                }`} />
              )}
            </div>
          ))}
        </div>
        <div className="flex justify-between mt-2">
          <span className="text-sm">Describe</span>
          <span className="text-sm">Review Actions</span>
          <span className="text-sm">Configure</span>
          <span className="text-sm">Finalize</span>
        </div>
      </div>

      {/* Error display */}
      {state.error && (
        <div className="mb-6 p-4 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg flex items-start gap-3">
          <AlertCircle className="w-5 h-5 text-red-500 mt-0.5" />
          <div className="flex-1">
            <p className="text-red-700 dark:text-red-300">{state.error}</p>
          </div>
          <button 
            onClick={() => setState(prev => ({ ...prev, error: null }))}
            className="text-red-500 hover:text-red-700"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Step content */}
      <div className="glass-medium border border-white/[0.06] rounded-lg shadow-lg p-6">
        {renderStep()}
      </div>
    </div>
  );
};

// Step Components
const DescribeStep: React.FC<{
  state: BuilderState;
  setState: React.Dispatch<React.SetStateAction<BuilderState>>;
  onGenerate: () => void;
}> = ({ state, setState, onGenerate }) => {
  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold mb-2 flex items-center gap-2">
          <MessageSquare className="w-6 h-6 text-blue-600" />
          Describe Your Workflow
        </h2>
        <p className="text-muted-foreground">
          Tell us what you want to build, and our AI will generate the necessary agents, tools, and prompts.
        </p>
      </div>

      <div>
        <label className="block text-sm font-medium mb-2">Workflow Description</label>
        <textarea
          value={state.description}
          onChange={(e) => setState(prev => ({ ...prev, description: e.target.value }))}
          className="w-full px-4 py-3 border rounded-lg focus:ring-2 focus:ring-blue-500 min-h-[150px]"
          placeholder="Example: Create a customer support system with agents for triaging inquiries, handling billing issues, and providing technical support. The system should route customers to the appropriate specialist based on their needs."
          disabled={state.isGenerating}
        />
      </div>

      <div className="bg-blue-50 dark:bg-blue-900/20 p-4 rounded-lg">
        <div className="flex items-start gap-3">
          <Info className="w-5 h-5 text-blue-600 mt-0.5" />
          <div className="text-sm text-blue-700 dark:text-blue-300">
            <p className="font-medium mb-1">Tips for better results:</p>
            <ul className="list-disc list-inside space-y-1">
              <li>Be specific about the types of agents you need</li>
              <li>Mention any tools or integrations required</li>
              <li>Describe how agents should interact (use @mentions)</li>
              <li>Specify if any agents should have internal visibility</li>
            </ul>
          </div>
        </div>
      </div>

      <div className="flex justify-between">
        <button
          onClick={() => setState(prev => ({ ...prev, description: '' }))}
          className="px-4 py-2 text-muted-foreground hover:text-foreground"
          disabled={state.isGenerating}
        >
          Clear
        </button>
        <button
          onClick={onGenerate}
          disabled={!state.description.trim() || state.isGenerating}
          className="px-6 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 flex items-center gap-2"
        >
          {state.isGenerating ? (
            <>
              <Loader2 className="w-4 h-4 animate-spin" />
              Generating...
            </>
          ) : (
            <>
              <Sparkles className="w-4 h-4" />
              Generate Workflow
            </>
          )}
        </button>
      </div>
    </div>
  );
};

const ReviewActionsStep: React.FC<{
  state: BuilderState;
  onApplyAction: (action: ConfigAction, key: string) => void;
  onApplyAll: () => void;
  onBack: () => void;
}> = ({ state, onApplyAction, onApplyAll, onBack }) => {
  const actionStats = useMemo(() => {
    const stats = { agents: 0, tools: 0, prompts: 0 };
    state.generatedActions.forEach(action => {
      if (action.type === 'action') {
        switch (action.content.config_type) {
          case 'agent': stats.agents++; break;
          case 'tool': stats.tools++; break;
          case 'prompt': stats.prompts++; break;
        }
      }
    });
    return stats;
  }, [state.generatedActions]);

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold mb-2 flex items-center gap-2">
          <Zap className="w-6 h-6 text-blue-600" />
          Review Generated Actions
        </h2>
        <p className="text-muted-foreground">
          Review the actions that will create your workflow. You can apply them individually or all at once.
        </p>
      </div>

      {/* Summary */}
      <div className="grid grid-cols-3 gap-4">
        <div className="bg-blue-50 dark:bg-blue-900/20 p-4 rounded-lg">
          <div className="flex items-center gap-2 mb-1">
            <Users className="w-5 h-5 text-blue-600" />
            <span className="font-medium">Agents</span>
          </div>
          <p className="text-2xl font-bold text-blue-600">{actionStats.agents}</p>
        </div>
        <div className="bg-green-50 dark:bg-green-900/20 p-4 rounded-lg">
          <div className="flex items-center gap-2 mb-1">
            <Wrench className="w-5 h-5 text-green-600" />
            <span className="font-medium">Tools</span>
          </div>
          <p className="text-2xl font-bold text-green-600">{actionStats.tools}</p>
        </div>
        <div className="bg-purple-50 dark:bg-purple-900/20 p-4 rounded-lg">
          <div className="flex items-center gap-2 mb-1">
            <FileText className="w-5 h-5 text-purple-600" />
            <span className="font-medium">Prompts</span>
          </div>
          <p className="text-2xl font-bold text-purple-600">{actionStats.prompts}</p>
        </div>
      </div>

      {/* Actions list */}
      <div className="space-y-3 max-h-96 overflow-y-auto">
        {state.generatedActions.map((action, index) => {
          const actionKey = `action-${index}`;
          const isApplied = state.appliedActions.has(actionKey);
          
          if (action.type === 'text') {
            return (
              <div key={index} className="p-4 bg-muted rounded-lg">
                <p className="text-sm text-muted-foreground">{action.content}</p>
              </div>
            );
          }
          
          const { config_type, name, change_description } = action.content;
          const icon = config_type === 'agent' ? <Bot className="w-5 h-5" /> :
                       config_type === 'tool' ? <Wrench className="w-5 h-5" /> :
                       <FileText className="w-5 h-5" />;
          
          return (
            <div 
              key={index} 
              className={`p-4 border rounded-lg transition-all ${
                isApplied 
                  ? 'border-green-500 bg-green-50 dark:bg-green-900/20' 
                  : 'border-border'
              }`}
            >
              <div className="flex items-start justify-between">
                <div className="flex items-start gap-3">
                  <div className={`p-2 rounded-lg ${
                    config_type === 'agent' ? 'bg-blue-100 text-blue-600' :
                    config_type === 'tool' ? 'bg-green-100 text-green-600' :
                    'bg-purple-100 text-purple-600'
                  }`}>
                    {icon}
                  </div>
                  <div>
                    <h4 className="font-medium">{name}</h4>
                    <p className="text-sm text-muted-foreground mt-1">
                      {change_description}
                    </p>
                    {action.content.error && (
                      <p className="text-sm text-red-500 mt-2">
                        Error: {action.content.error}
                      </p>
                    )}
                  </div>
                </div>
                <button
                  onClick={() => onApplyAction(action, actionKey)}
                  disabled={isApplied}
                  className={`px-3 py-1 rounded text-sm ${
                    isApplied
                      ? 'bg-green-500 text-white cursor-not-allowed'
                      : 'bg-blue-500 text-white hover:bg-blue-600'
                  }`}
                >
                  {isApplied ? (
                    <>
                      <Check className="w-4 h-4 inline mr-1" />
                      Applied
                    </>
                  ) : (
                    'Apply'
                  )}
                </button>
              </div>
            </div>
          );
        })}
      </div>

      <div className="flex justify-between">
        <button
          onClick={onBack}
          className="px-4 py-2 text-muted-foreground hover:text-foreground"
        >
          Back
        </button>
        <button
          onClick={onApplyAll}
          className="px-6 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 flex items-center gap-2"
        >
          <Check className="w-4 h-4" />
          Apply All & Continue
        </button>
      </div>
    </div>
  );
};

const ConfigureStep: React.FC<{
  state: BuilderState;
  setState: React.Dispatch<React.SetStateAction<BuilderState>>;
  onNext: () => void;
  onBack: () => void;
}> = ({ state, setState, onNext, onBack }) => {
  const updateAgent = (index: number, updates: Partial<WorkflowAgent>) => {
    setState(prev => {
      const newAgents = [...prev.workflow.agents];
      newAgents[index] = { ...newAgents[index], ...updates };
      return { ...prev, workflow: { ...prev.workflow, agents: newAgents } };
    });
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold mb-2 flex items-center gap-2">
          <Settings className="w-6 h-6 text-blue-600" />
          Configure Your Workflow
        </h2>
        <p className="text-muted-foreground">
          Fine-tune your agents and workflow settings.
        </p>
      </div>

      {/* Workflow name */}
      <div>
        <label className="block text-sm font-medium mb-2">Workflow Name</label>
        <input
          type="text"
          value={state.workflow.name}
          onChange={(e) => setState(prev => ({ 
            ...prev, 
            workflow: { ...prev.workflow, name: e.target.value }
          }))}
          className="w-full px-3 py-2 border border-white/[0.1] bg-muted rounded-lg focus:ring-2 focus:ring-primary text-foreground"
        />
      </div>

      {/* Start agent - FIX: Add index to key */}
      <div>
        <label className="block text-sm font-medium mb-2">Start Agent</label>
        <select
          value={state.workflow.startAgent}
          onChange={(e) => setState(prev => ({
            ...prev,
            workflow: { ...prev.workflow, startAgent: e.target.value }
          }))}
          className="w-full px-3 py-2 border border-white/[0.1] bg-muted rounded-lg focus:ring-2 focus:ring-primary text-foreground"
        >
          {state.workflow.agents.map((agent, index) => (
            <option key={`start-agent-${agent.name}-${index}`} value={agent.name}>
              {agent.name}
            </option>
          ))}
        </select>
      </div>

      {/* Agents configuration - Already fixed with index */}
      <div>
        <h3 className="font-medium mb-3">Agents</h3>
        <div className="space-y-3">
          {state.workflow.agents.map((agent, index) => (
            <div key={`agent-config-${agent.name}-${index}`} className="border border-white/[0.06] rounded-lg p-4">
              <div className="flex items-center justify-between mb-3">
                <h4 className="font-medium flex items-center gap-2">
                  <Bot className="w-4 h-4" />
                  {agent.name}
                </h4>
                <span className={`px-2 py-1 text-xs rounded ${
                  agent.outputVisibility === 'internal' 
                    ? 'bg-muted text-foreground'
                    : 'bg-blue-500/10 text-blue-300'
                }`}>
                  {agent.outputVisibility === 'internal' ? 'Internal' : 'User Facing'}
                </span>
              </div>
              
              <div className="space-y-3">
                <div>
                  <label className="block text-sm mb-1">Instructions</label>
                  <textarea
                    value={agent.instructions}
                    onChange={(e) => updateAgent(index, { instructions: e.target.value })}
                    className="w-full px-3 py-2 border border-white/[0.1] bg-muted rounded text-sm text-foreground"
                    rows={3}
                  />
                </div>
                
                {/* Tools / APIs */}
                <div>
                  <label className="flex text-sm mb-1 items-center gap-1">
                    <Wrench className="w-3 h-3" /> Tools / APIs
                  </label>
                  {agent.tools && agent.tools.length > 0 ? (
                    <div className="flex flex-wrap gap-1.5">
                      {agent.tools.map((tool, ti) => (
                        <span key={ti} className="text-xs px-2 py-1 bg-green-500/10 text-green-300 rounded flex items-center gap-1">
                          {tool}
                          <button
                            onClick={() => {
                              const newTools = agent.tools!.filter((_, i) => i !== ti);
                              updateAgent(index, { tools: newTools });
                            }}
                            className="hover:text-red-400"
                          >
                            <X className="w-3 h-3" />
                          </button>
                        </span>
                      ))}
                    </div>
                  ) : (
                    <p className="text-xs text-muted-foreground italic">No APIs attached</p>
                  )}
                </div>

                {/* Sub-agent connections */}
                <div>
                  <label className="flex text-sm mb-1 items-center gap-1">
                    <Users className="w-3 h-3" /> Connected Sub-agents
                  </label>
                  {agent.connectedAgents && agent.connectedAgents.length > 0 ? (
                    <div className="flex flex-wrap gap-1.5">
                      {agent.connectedAgents.map((sub, si) => (
                        <span key={si} className="text-xs px-2 py-1 bg-blue-500/10 text-blue-300 rounded flex items-center gap-1">
                          <ArrowRight className="w-3 h-3" />
                          {sub}
                        </span>
                      ))}
                    </div>
                  ) : (
                    <p className="text-xs text-muted-foreground italic">No sub-agents — this is a leaf agent</p>
                  )}
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-sm mb-1">Output Visibility</label>
                    <select
                      value={agent.outputVisibility}
                      onChange={(e) => updateAgent(index, {
                        outputVisibility: e.target.value as 'user_facing' | 'internal'
                      })}
                      className="w-full px-3 py-2 border border-white/[0.1] bg-muted rounded text-sm text-foreground"
                    >
                      <option value="user_facing">User Facing</option>
                      <option value="internal">Internal</option>
                    </select>
                  </div>

                  <div>
                    <label className="block text-sm mb-1">Control Type</label>
                    <select
                      value={agent.controlType}
                      onChange={(e) => updateAgent(index, {
                        controlType: e.target.value as any
                      })}
                      className="w-full px-3 py-2 border border-white/[0.1] bg-muted rounded text-sm text-foreground"
                    >
                      <option value="retain">Retain Control</option>
                      <option value="relinquish_to_parent">Return to Parent</option>
                      <option value="relinquish_to_start">Return to Start</option>
                    </select>
                  </div>
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="flex justify-between">
        <button
          onClick={onBack}
          className="px-4 py-2 text-muted-foreground hover:text-foreground"
        >
          Back
        </button>
        <button
          onClick={onNext}
          className="px-6 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700"
        >
          Continue
        </button>
      </div>
    </div>
  );
};

const FinalizeStep: React.FC<{
  workflow: Workflow;
  onComplete: () => void;
  onBack: () => void;
}> = ({ workflow, onComplete, onBack }) => {
  const [testStatus, setTestStatus] = useState<'idle' | 'testing' | 'passed' | 'failed'>('idle');
  const [testResults, setTestResults] = useState<{ agent: string; status: string; message: string }[]>([]);

  // Auto-test on mount
  useEffect(() => {
    runAutoTest();
  }, []);

  const runAutoTest = async () => {
    setTestStatus('testing');
    setTestResults([]);

    const results: { agent: string; status: string; message: string }[] = [];

    // Validate each agent
    for (const agent of workflow.agents) {
      await new Promise(resolve => setTimeout(resolve, 300)); // Simulate check

      const hasTools = agent.tools && agent.tools.length > 0;
      const hasInstructions = agent.instructions && agent.instructions.trim().length > 10;
      const hasConnections = agent.connectedAgents && agent.connectedAgents.length > 0;
      const isStart = agent.name === workflow.startAgent;

      if (!hasInstructions) {
        results.push({ agent: agent.name, status: 'warning', message: 'Instructions are too short or missing' });
      } else if (!hasTools && agent.type === 'conversation') {
        results.push({ agent: agent.name, status: 'warning', message: 'No APIs/tools attached — agent has no external capabilities' });
      } else {
        results.push({
          agent: agent.name,
          status: 'passed',
          message: `${hasTools ? `${agent.tools!.length} tool(s)` : 'No tools'} · ${isStart ? 'Start agent' : agent.type}${hasConnections ? ` · Routes to: ${agent.connectedAgents!.join(', ')}` : ''}`
        });
      }
    }

    // Validate routing — check that start agent exists
    if (!workflow.agents.find(a => a.name === workflow.startAgent)) {
      results.push({ agent: 'Workflow', status: 'failed', message: `Start agent "${workflow.startAgent}" not found in agents list` });
    }

    // Check for orphan agents (not reachable from start)
    const reachable = new Set<string>([workflow.startAgent]);
    for (const agent of workflow.agents) {
      if (agent.connectedAgents) {
        for (const connected of agent.connectedAgents) {
          reachable.add(connected);
        }
      }
      // Also check @mentions in instructions
      const mentions = agent.instructions?.match(/@(\w+)/g)?.map(m => m.slice(1)) || [];
      for (const m of mentions) reachable.add(m);
    }
    const orphans = workflow.agents.filter(a => !reachable.has(a.name));
    if (orphans.length > 0) {
      results.push({ agent: 'Routing', status: 'warning', message: `Unreachable agent(s): ${orphans.map(o => o.name).join(', ')}` });
    }

    setTestResults(results);
    const hasFailed = results.some(r => r.status === 'failed');
    setTestStatus(hasFailed ? 'failed' : 'passed');
  };

  const statusIcon = (status: string) => {
    switch (status) {
      case 'passed': return <Check className="w-4 h-4 text-green-500" />;
      case 'warning': return <AlertCircle className="w-4 h-4 text-yellow-500" />;
      case 'failed': return <X className="w-4 h-4 text-red-500" />;
      default: return <Loader2 className="w-4 h-4 animate-spin text-muted-foreground" />;
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold mb-2 flex items-center gap-2">
          {testStatus === 'testing' ? (
            <Loader2 className="w-6 h-6 animate-spin text-blue-500" />
          ) : testStatus === 'passed' ? (
            <Check className="w-6 h-6 text-green-600" />
          ) : testStatus === 'failed' ? (
            <AlertCircle className="w-6 h-6 text-red-500" />
          ) : (
            <Check className="w-6 h-6 text-muted-foreground" />
          )}
          {testStatus === 'testing' ? 'Testing Workflow...' : testStatus === 'passed' ? 'Workflow Ready!' : testStatus === 'failed' ? 'Issues Found' : 'Workflow Summary'}
        </h2>
        <p className="text-muted-foreground">
          {testStatus === 'testing' ? 'Validating agents, tools, and routing...' : 'Review your workflow configuration and create it.'}
        </p>
      </div>

      {/* Auto-Test Results */}
      {testResults.length > 0 && (
        <div className="glass-medium border border-white/[0.06] rounded-lg p-4 space-y-2">
          <div className="flex items-center justify-between mb-2">
            <h3 className="font-medium text-sm flex items-center gap-2">
              <Play className="w-4 h-4" />
              Validation Results
            </h3>
            <button onClick={runAutoTest} className="text-xs text-muted-foreground hover:text-foreground flex items-center gap-1">
              <RefreshCw className="w-3 h-3" /> Re-test
            </button>
          </div>
          {testResults.map((result, i) => (
            <div key={i} className="flex items-start gap-2 py-1.5 border-b border-white/[0.04] last:border-0">
              {statusIcon(result.status)}
              <div className="flex-1 min-w-0">
                <span className="text-sm font-medium">{result.agent}</span>
                <p className="text-xs text-muted-foreground truncate">{result.message}</p>
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="bg-muted rounded-lg p-6">
        <h3 className="font-medium mb-4">Workflow Summary</h3>

        <div className="space-y-4">
          <div>
            <p className="text-sm text-muted-foreground">Name</p>
            <p className="font-medium">{workflow.name}</p>
          </div>

          <div>
            <p className="text-sm text-muted-foreground mb-2">Agents ({workflow.agents.length})</p>
            <div className="space-y-2">
              {workflow.agents.map((agent, index) => (
                <div key={`${agent.name}-${index}`} className="flex items-center justify-between px-3 py-2 bg-blue-500/10 text-blue-300 rounded-lg text-sm">
                  <div className="flex items-center gap-2">
                    <Bot className="w-4 h-4" />
                    <span className="font-medium">{agent.name}</span>
                    {agent.name === workflow.startAgent && (
                      <span className="text-xs bg-blue-500/20 px-1.5 py-0.5 rounded">start</span>
                    )}
                    {agent.type === 'escalation' && (
                      <span className="text-xs bg-yellow-500/20 text-yellow-300 px-1.5 py-0.5 rounded">escalation</span>
                    )}
                  </div>
                  <div className="flex items-center gap-2 text-xs text-muted-foreground">
                    {agent.tools && agent.tools.length > 0 ? (
                      <span>{agent.tools.length} API{agent.tools.length > 1 ? 's' : ''}</span>
                    ) : (
                      <span className="italic opacity-60">No APIs</span>
                    )}
                    {agent.connectedAgents && agent.connectedAgents.length > 0 && (
                      <span className="flex items-center gap-1">
                        <ArrowRight className="w-3 h-3" />
                        {agent.connectedAgents.length} sub-agent{agent.connectedAgents.length > 1 ? 's' : ''}
                      </span>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div>
            <p className="text-sm text-muted-foreground mb-2">Tools ({workflow.tools.length})</p>
            {workflow.tools.length > 0 ? (
              <div className="flex flex-wrap gap-2">
                {workflow.tools.map((tool, index) => (
                  <div key={`${tool.name}-${index}`} className="px-3 py-1 bg-green-500/10 text-green-300 rounded-lg text-sm">
                    {tool.name}
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-sm text-muted-foreground italic">No tools configured</p>
            )}
          </div>

          <div>
            <p className="text-sm text-muted-foreground">Start Agent</p>
            <p className="font-medium">{workflow.startAgent}</p>
          </div>
        </div>
      </div>

      {testStatus === 'passed' && (
        <div className="bg-green-500/10 p-4 rounded-lg border border-green-500/20">
          <div className="flex items-center gap-3">
            <Check className="w-6 h-6 text-green-500" />
            <div>
              <p className="font-medium text-green-300">
                All checks passed!
              </p>
              <p className="text-sm text-green-400/70 mt-1">
                Your workflow is ready to be created. Click below to finalize.
              </p>
            </div>
          </div>
        </div>
      )}

      {testStatus === 'failed' && (
        <div className="bg-red-500/10 p-4 rounded-lg border border-red-500/20">
          <div className="flex items-center gap-3">
            <AlertCircle className="w-6 h-6 text-red-500" />
            <div>
              <p className="font-medium text-red-300">
                Issues found — fix them before creating.
              </p>
            </div>
          </div>
        </div>
      )}

      <div className="flex justify-between">
        <button
          onClick={onBack}
          className="px-4 py-2 text-muted-foreground hover:text-foreground"
        >
          Back
        </button>
        <button
          onClick={onComplete}
          disabled={testStatus === 'failed' || testStatus === 'testing'}
          className="px-6 py-2 bg-green-600 text-white rounded-lg hover:bg-green-700 flex items-center gap-2 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          <Sparkles className="w-4 h-4" />
          Create Workflow
        </button>
      </div>
    </div>
  );
};
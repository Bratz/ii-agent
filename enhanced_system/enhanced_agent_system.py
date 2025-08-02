"""
Enhanced Agent System for II-Agent
Provides intelligent agent proposal and management capabilities
"""
import os
import json
import re
import yaml
import uuid
import asyncio
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple
from enum import Enum
from pathlib import Path
import logging

from pydantic import BaseModel, Field
from wrappers.ollama_wrapper import OllamaWrapper
from wrappers.mcp_client_wrapper import MCPClientWrapper
from src.ii_agent.utils.logging_config import get_logger
from src.ii_agent.core.agent import IIAgent, AgentContext
from src.ii_agent.agents.tcs_bancs_specialist_agent import TCSBancsSpecialistAgent


class WorkflowComplexity(Enum):
    """Workflow complexity levels"""
    SIMPLE = "simple"
    COMPLEX = "complex"
    ENTERPRISE = "enterprise"


class AgentProposalStatus(Enum):
    """Status of agent proposals"""
    PROPOSED = "proposed"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    CREATED = "created"
    FAILED = "failed"


class ComplexityAnalysis(BaseModel):
    """Result of complexity analysis"""
    complexity_level: WorkflowComplexity
    confidence_score: float = Field(ge=0.0, le=1.0)
    reasoning: str
    estimated_steps: int
    required_capabilities: List[str] = []
    suggested_tools: List[str] = []
    agents_needed: int = 1


class AgentProposal(BaseModel):
    """Agent proposal model"""
    proposal_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    agent_name: str
    agent_description: str
    capabilities: List[str]
    mcp_tools: List[str]
    system_prompt: str
    justification: str
    complexity_analysis: ComplexityAnalysis
    status: AgentProposalStatus = AgentProposalStatus.PROPOSED
    a2a_endpoint: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.now)
    metadata: Dict[str, Any] = {}


class AgentDefinition(BaseModel):
    """Agent definition for creation"""
    agent_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    description: str
    system_prompt: str
    capabilities: List[str]
    mcp_tools: List[str]
    constraints: List[str] = []
    a2a_enabled: bool = False
    template_name: Optional[str] = None
    created_from_proposal: Optional[str] = None


class SavedAgent(BaseModel):
    """Persisted agent information"""
    agent_id: str
    name: str
    description: str
    definition: AgentDefinition
    creation_date: datetime
    usage_count: int = 0
    success_rate: float = 0.0
    last_used: Optional[datetime] = None
    tags: List[str] = []


class IntelligentAgentProposalSystem:
    """
    Core system for intelligent agent proposals and management.
    Integrates with Ollama for task analysis and agent generation.
    """
    
    def __init__(
        self,
        ollama_wrapper: OllamaWrapper,
        mcp_wrapper: Optional[MCPClientWrapper] = None,
        storage_path: str = "./agents/saved",
        config_path: str = "./configs/agent_proposals.yaml"
    ):
        self.ollama_wrapper = ollama_wrapper
        self.mcp_wrapper = mcp_wrapper
        self.storage_path = Path(storage_path)
        self.config_path = Path(config_path)
        self.logger = get_logger("AgentProposalSystem")
        
        # Create storage directory if it doesn't exist
        self.storage_path.mkdir(parents=True, exist_ok=True)
        
        # Load configuration
        self.config = self._load_config()
        
        # Initialize components
        from enhanced_system.complexity_analyzer import ComplexityAnalyzer
        self.complexity_analyzer = ComplexityAnalyzer(ollama_wrapper, self.config)
        
        # Agent registry (in-memory cache)
        self.agent_registry: Dict[str, SavedAgent] = {}
        self.active_proposals: Dict[str, AgentProposal] = {}
        self.active_agents: Dict[str, IIAgent] = {}
        
        # Load saved agents
        self._load_saved_agents()
        
        self.logger.info(f"Initialized with {len(self.agent_registry)} saved agents")
    
    def _load_config(self) -> Dict[str, Any]:
        """Load configuration from YAML file"""
        default_config = {
            "agent_proposals": {
                "enabled": True,
                "complexity_thresholds": {
                    "simple": 0.3,
                    "complex": 0.7,
                    "enterprise": 0.9
                },
                "ollama_config": {
                    "model": "llama3.1:8b",
                    "temperature": 0.7,
                    "max_tokens": 2048
                },
                "templates": [],
                "a2a_config": {
                    "enabled": False,
                    "protocol_version": "1.0"
                }
            }
        }
        
        if self.config_path.exists():
            try:
                with open(self.config_path, 'r') as f:
                    loaded_config = yaml.safe_load(f)
                    # Merge with defaults
                    default_config.update(loaded_config)
                    self.logger.info("Loaded configuration from file")
            except Exception as e:
                self.logger.warning(f"Failed to load config: {e}, using defaults")
        
        return default_config
    
    def _load_saved_agents(self):
        """Load saved agents from storage"""
        agents_file = self.storage_path / "agents.json"
        if agents_file.exists():
            try:
                with open(agents_file, 'r') as f:
                    agents_data = json.load(f)
                    for agent_data in agents_data:
                        agent = SavedAgent(**agent_data)
                        self.agent_registry[agent.agent_id] = agent
            except Exception as e:
                self.logger.error(f"Failed to load saved agents: {e}")
    
    def _save_agents(self):
        """Persist agents to storage"""
        agents_file = self.storage_path / "agents.json"
        try:
            agents_data = [agent.dict() for agent in self.agent_registry.values()]
            # Convert datetime objects to strings
            for agent_data in agents_data:
                agent_data['creation_date'] = agent_data['creation_date'].isoformat()
                if agent_data.get('last_used'):
                    agent_data['last_used'] = agent_data['last_used'].isoformat()
            
            with open(agents_file, 'w') as f:
                json.dump(agents_data, f, indent=2, default=str)
            self.logger.info(f"Saved {len(agents_data)} agents to storage")
        except Exception as e:
            self.logger.error(f"Failed to save agents: {e}")
    
    async def analyze_and_propose(self, user_request: str, context: Optional[Dict[str, Any]] = None) -> Optional[AgentProposal]:
        """
        Analyze user request and propose a specialized agent if needed.
        
        Args:
            user_request: The user's task or request
            context: Additional context (user role, session info, etc.)
            
        Returns:
            AgentProposal if task is complex, None if simple task
        """
        self.logger.info(f"Analyzing request: {user_request[:100]}...")
        
        # Perform complexity analysis
        analysis = await self.complexity_analyzer.analyze(user_request, context)
        
        self.logger.info(f"Complexity analysis: {analysis.complexity_level.value} (confidence: {analysis.confidence_score:.2f})")
        
        # Check if we need to propose an agent
        if analysis.complexity_level == WorkflowComplexity.SIMPLE:
            self.logger.info("Simple task detected, no agent proposal needed")
            return None
        
        # Check if we have a suitable saved agent
        suitable_agent = self._find_suitable_saved_agent(user_request, analysis)
        if suitable_agent:
            self.logger.info(f"Found suitable saved agent: {suitable_agent.name}")
            # Create proposal from saved agent
            proposal = self._create_proposal_from_saved(suitable_agent, analysis)
            self.active_proposals[proposal.proposal_id] = proposal
            return proposal
        
        # Generate new agent proposal
        proposal = await self._generate_agent_proposal(user_request, analysis, context)
        self.active_proposals[proposal.proposal_id] = proposal
        
        self.logger.info(f"Generated agent proposal: {proposal.agent_name}")
        return proposal
    
    def _find_suitable_saved_agent(self, request: str, analysis: ComplexityAnalysis) -> Optional[SavedAgent]:
        """Find a suitable saved agent for the task"""
        # Simple matching based on capabilities
        # In production, this would use embeddings or more sophisticated matching
        required_capabilities = set(analysis.required_capabilities)
        
        best_match = None
        best_score = 0.0
        
        for agent in self.agent_registry.values():
            agent_capabilities = set(agent.definition.capabilities)
            
            # Calculate match score
            common_capabilities = required_capabilities.intersection(agent_capabilities)
            if len(required_capabilities) > 0:
                score = len(common_capabilities) / len(required_capabilities)
                
                # Boost score for frequently used successful agents
                if agent.usage_count > 0:
                    score *= (1 + agent.success_rate * 0.2)
                
                if score > best_score and score > 0.7:  # Threshold for match
                    best_match = agent
                    best_score = score
        
        return best_match
    
    def _create_proposal_from_saved(self, saved_agent: SavedAgent, analysis: ComplexityAnalysis) -> AgentProposal:
        """Create a proposal from a saved agent"""
        return AgentProposal(
            agent_name=saved_agent.name,
            agent_description=saved_agent.description,
            capabilities=saved_agent.definition.capabilities,
            mcp_tools=saved_agent.definition.mcp_tools,
            system_prompt=saved_agent.definition.system_prompt,
            justification=f"Using existing agent '{saved_agent.name}' which has been successfully used {saved_agent.usage_count} times",
            complexity_analysis=analysis,
            metadata={"saved_agent_id": saved_agent.agent_id}
        )
    
    async def _generate_agent_proposal(
        self,
        request: str,
        analysis: ComplexityAnalysis,
        context: Optional[Dict[str, Any]] = None
    ) -> AgentProposal:
        """Generate a new agent proposal using Chutes/LLM"""
        
            # Get ONLY available MCP tools
        available_tools = await self._get_available_mcp_tools() 

        # Prepare prompt for Chutes
        prompt = f"""
        Based on the following task analysis, generate a specialized agent proposal.
        
        Task: {request}
        
        Complexity Analysis:
        - Level: {analysis.complexity_level.value}
        - Estimated Steps: {analysis.estimated_steps}
        - Required Capabilities: {', '.join(analysis.required_capabilities)}
        - Suggested Tools: {', '.join(analysis.suggested_tools)}
        
        CRITICAL CONSTRAINTS:
        1. You MUST ONLY use tools from this exact list: {available_tools}
        2. Do NOT suggest any tools not in the above list
        3. Do NOT create or imagine new tools
        4. If the task cannot be done with available tools, say so in the justification
                
        Generate an agent with:
        1. A descriptive name (no spaces, use underscores)
        2. Clear description of its purpose
        3. Specific capabilities it should have
        4. MCP tools it needs ((ONLY from the available list above))
        5. A detailed system prompt that guides its behavior
        6. Justification for why this agent is needed
        


        Available MCP tools (USE ONLY THESE): {await self._get_available_mcp_tools()}
        
        You MUST respond with ONLY valid JSON in exactly this format:
        {{
            "agent_name": "...",
            "description": "...",
            "capabilities": ["..."],
            "mcp_tools": ["ONLY FROM AVAILABLE TOOLS LIST"],
            "system_prompt": "...",
            "justification": "..."
        }}
        
        Do not include any text before or after the JSON object.
        """
        
        try:
            response = await self.ollama_wrapper.generate(
                prompt, 
                temperature=0.3,
                system_prompt="You are an expert at creating specialized AI agents. Always respond with valid JSON only."
            )
            
            # Clean response to ensure valid JSON
            response = response.strip()
            if response.startswith("```json"):
                response = response[7:]
            if response.startswith("```"):
                response = response[3:]
            if response.endswith("```"):
                response = response[:-3]
            response = response.strip()
            
            # Parse JSON response
            agent_data = json.loads(response)
                        
            # Create proposal
            proposal = AgentProposal(
                agent_name=agent_data.get("agent_name", f"Agent_{uuid.uuid4().hex[:8]}"),
                agent_description=agent_data.get("description", "Specialized agent"),
                capabilities=agent_data.get("capabilities", analysis.required_capabilities),
                mcp_tools=agent_data.get("mcp_tools", []),
                system_prompt=agent_data.get("system_prompt", "You are a specialized agent."),
                justification=agent_data.get("justification", "Required for complex task"),
                complexity_analysis=analysis,
                a2a_endpoint=f"http://localhost:8001/agents/{agent_data.get('agent_name', 'agent')}" if analysis.agents_needed > 1 else None
            )
            
            return proposal
            
        except Exception as e:
            self.logger.error(f"Failed to generate agent proposal: {e}")
            # Fallback proposal
            return AgentProposal(
                agent_name=f"Specialist_Agent_{uuid.uuid4().hex[:8]}",
                agent_description="Specialized agent for complex task",
                capabilities=analysis.required_capabilities,
                mcp_tools=analysis.suggested_tools,
                system_prompt=f"You are a specialized agent designed to handle: {request}",
                justification="Generated as fallback for complex task",
                complexity_analysis=analysis
            )
    
    async def _get_available_mcp_tools(self) -> List[str]:
        """Get list of available MCP tools"""
        if self.mcp_wrapper:
            try:
                tools = await self.mcp_wrapper.list_available_tools()
                return [tool['name'] for tool in tools]
            except:
                pass
        return ["list_api_endpoints", "get_api_endpoint_schema", "invoke_api_endpoint"]
    
    async def confirm_proposal(self, proposal_id: str) -> bool:
        """Confirm an agent proposal"""
        proposal = self.active_proposals.get(proposal_id)
        if not proposal:
            self.logger.warning(f"Proposal {proposal_id} not found")
            return False
        
        proposal.status = AgentProposalStatus.CONFIRMED
        self.logger.info(f"Confirmed proposal: {proposal.agent_name}")
        return True
    
    async def reject_proposal(self, proposal_id: str) -> bool:
        """Reject an agent proposal"""
        proposal = self.active_proposals.get(proposal_id)
        if not proposal:
            return False
        
        proposal.status = AgentProposalStatus.REJECTED
        del self.active_proposals[proposal_id]
        self.logger.info(f"Rejected proposal: {proposal.agent_name}")
        return True
    

    async def create_agent(self, proposal_id: str) -> Optional[IIAgent]:
        """Create an agent from a confirmed proposal with full initialization"""
        proposal = self.active_proposals.get(proposal_id)
        if not proposal or proposal.status != AgentProposalStatus.CONFIRMED:
            self.logger.error(f"Cannot create agent from proposal {proposal_id}")
            return None
        
        try:
            self.logger.info(f"Creating agent: {proposal.agent_name}")
            
            # Check if using saved agent
            saved_agent_id = proposal.metadata.get("saved_agent_id")
            if saved_agent_id:
                saved_agent = self.agent_registry.get(saved_agent_id)
                if saved_agent:
                    definition = saved_agent.definition
                else:
                    # Create definition from proposal
                    definition = self._create_agent_definition(proposal)
            else:
                # Create new agent definition
                definition = self._create_agent_definition(proposal)
            
            # Create the actual agent instance with proper initialization
            agent = await self._create_agent_instance(definition, proposal)
            
            if not agent:
                raise Exception("Failed to create agent instance")
            
            # Store active agent
            self.active_agents[definition.agent_id] = agent
            
            # Update proposal status
            proposal.status = AgentProposalStatus.CREATED
            
            # Save agent definition if new
            if not saved_agent_id:
                saved_agent = SavedAgent(
                    agent_id=definition.agent_id,
                    name=definition.name,
                    description=definition.description,
                    definition=definition,
                    creation_date=datetime.now()
                )
                self.agent_registry[saved_agent.agent_id] = saved_agent
                self._save_agents()
            
            # Setup A2A if enabled
            if definition.a2a_enabled and os.getenv("ENABLE_A2A", "false").lower() == "true":
                await self._setup_a2a_for_agent(agent, proposal)
            
            self.logger.info(f"Successfully created agent: {agent.name}")
            return agent
            
        except Exception as e:
            self.logger.error(f"Failed to create agent: {e}")
            proposal.status = AgentProposalStatus.FAILED
            return None

    async def _create_agent_instance(self, definition: AgentDefinition, proposal: AgentProposal) -> Optional[IIAgent]:
        """Create the actual agent instance with proper initialization"""
        try:
            # Import required components
            from src.ii_agent.agents.tcs_bancs_specialist_agent import TCSBancsSpecialistAgent
            from src.ii_agent.utils import WorkspaceManager
            from src.ii_agent.tools import get_system_tools
            from src.ii_agent.tools.mcp_tool_adapter import create_mcp_tool_adapters
            from src.ii_agent.llm.context_manager.llm_summarizing import LLMSummarizingContextManager
            from src.ii_agent.llm.token_counter import TokenCounter
            
            # Create a unique workspace for this agent
            agent_workspace = f"./workspace/agents/{definition.agent_id}"
            os.makedirs(agent_workspace, exist_ok=True)
            workspace_manager = WorkspaceManager(agent_workspace)
            
            # Create message queue
            message_queue = asyncio.Queue()
            
            # Setup context manager
            token_counter = TokenCounter()
            context_manager = LLMSummarizingContextManager(
                client=self.ollama_wrapper.client if hasattr(self.ollama_wrapper, 'client') else None,
                token_counter=token_counter,
                logger=self.logger,
                token_budget=32768  # Or from config
            )
            
            # Get system tools (minimal set for specialized agents)
            tool_args = {
                "deep_research": False,
                "pdf": False,
                "media_generation": False,
                "audio_generation": False,
                "browser": False,
                "memory_tool": "simple",  # Give agents memory
                "sequential_thinking": True  # Enable sequential thinking
            }
            
            tools = get_system_tools(
                client=self.ollama_wrapper.client if hasattr(self.ollama_wrapper, 'client') else None,
                workspace_manager=workspace_manager,
                message_queue=message_queue,
                container_id=None,
                ask_user_permission=False,  # Automated agents don't ask permission
                tool_args=tool_args,
            )
            
            # Add MCP tools specified in the proposal
            if self.mcp_wrapper and proposal.mcp_tools:
                # Create adapters only for the specific tools needed
                mcp_adapters = []
                for tool_name in proposal.mcp_tools:
                    try:
                        # Create adapter for specific tool
                        adapter = create_mcp_tool_adapters(
                            mcp_wrapper=self.mcp_wrapper,
                            tool_names=[tool_name]  # Only this specific tool
                        )
                        mcp_adapters.extend(adapter)
                    except Exception as e:
                        self.logger.warning(f"Failed to create adapter for tool {tool_name}: {e}")
                
                tools.extend(mcp_adapters)
                self.logger.info(f"Added {len(mcp_adapters)} MCP tools to agent")
            
            # Create agent context
            context = AgentContext(
                session_id=str(uuid.uuid4()),
                current_goal=proposal.justification
            )
            
            # Create the agent instance
            # We'll use TCSBancsSpecialistAgent as the base but customize it
            agent = await TCSBancsSpecialistAgent.create(
                client=self.ollama_wrapper.client if hasattr(self.ollama_wrapper, 'client') else None,
                tools=tools,
                workspace_manager=workspace_manager,
                message_queue=message_queue,
                logger_for_agent_logs=self.logger,
                context_manager=context_manager,
                user_role="agent",  # Specialized agents have 'agent' role
                mcp_wrapper=self.mcp_wrapper,
                use_mcp_prompts=False,  # Use custom prompts
                max_output_tokens_per_turn=8192,
                max_turns=50,
                session_id=context.session_id,
                interactive_mode=False  # Automated agent
            )
            
            # Override with custom attributes
            agent.agent_id = definition.agent_id
            agent.name = definition.name
            agent.description = definition.description
            agent.system_prompt = definition.system_prompt
            agent.capabilities = definition.capabilities
            
            # Initialize the enhanced agent features
            await agent.initialize(context, self.mcp_wrapper, self.ollama_wrapper)
            
            # Start message processing
            agent.start_message_processing()
            
            return agent
            
        except Exception as e:
            self.logger.error(f"Failed to create agent instance: {e}")
            import traceback
            self.logger.error(traceback.format_exc())
            return None

    async def _setup_a2a_for_agent(self, agent: IIAgent, proposal: AgentProposal):
        """Setup A2A server and registration for the agent"""
        try:
            from a2a_integration.server import A2AServer
            from a2a_integration.discovery import A2ADiscoveryClient
            
            # Determine port for this agent
            if proposal.a2a_endpoint:
                # Extract port from endpoint
                port_match = re.search(r':(\d+)', proposal.a2a_endpoint)
                port = int(port_match.group(1)) if port_match else None
            else:
                # Find available port starting from base port
                base_port = int(os.getenv("A2A_BASE_PORT", "8001"))
                port = self._find_available_port(base_port)
            
            if not port:
                self.logger.warning("Could not find available port for A2A server")
                return
            
            # Create A2A server for this agent
            a2a_server = A2AServer(agent, port=port)
            
            # Store server reference
            if not hasattr(self, 'a2a_servers'):
                self.a2a_servers = {}
            self.a2a_servers[agent.agent_id] = a2a_server
            
            # Start server in background
            asyncio.create_task(a2a_server.start())
            self.logger.info(f"Started A2A server for {agent.name} on port {port}")
            
            # Register with discovery service
            discovery_url = os.getenv("A2A_DISCOVERY_URL", "http://localhost:7000")
            discovery_client = A2ADiscoveryClient(discovery_url)
            
            try:
                await discovery_client.register(a2a_server.agent_card)
                self.logger.info(f"Registered {agent.name} with discovery service")
            except Exception as e:
                self.logger.warning(f"Failed to register with discovery service: {e}")
            finally:
                await discovery_client.close()
            
            # Update agent's A2A endpoint
            agent.a2a_endpoint = f"http://localhost:{port}"
            
        except Exception as e:
            self.logger.error(f"Failed to setup A2A for agent: {e}")

    def _find_available_port(self, start_port: int, max_attempts: int = 100) -> Optional[int]:
        """Find an available port starting from the given port"""
        import socket
        
        for port in range(start_port, start_port + max_attempts):
            try:
                # Try to bind to the port
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.bind(('', port))
                    return port
            except OSError:
                # Port is in use, try next one
                continue
        
        return None

    def _create_agent_definition(self, proposal: AgentProposal) -> AgentDefinition:
        """Create agent definition from proposal with enhanced constraints"""
        
        # Add tool constraints and A2A info to system prompt
        enhanced_prompt = f"""{proposal.system_prompt}

    AGENT CONFIGURATION:
    - Agent ID: {proposal.agent_name}
    - Capabilities: {', '.join(proposal.capabilities)}
    - Available Tools: {', '.join(proposal.mcp_tools)}

    CRITICAL CONSTRAINTS:
    1. You can ONLY use these tools: {', '.join(proposal.mcp_tools)}
    2. Do NOT attempt to use any tools not listed above
    3. If asked to do something outside your tools, explain the limitation
    4. Stay within the banking domain and your defined capabilities
    5. You are an automated agent - work independently without asking for human input
    6. When collaborating with other agents, use A2A communication

    COLLABORATION:
    - You can communicate with other agents via A2A protocol
    - Always identify yourself with your agent ID in communications
    - Share relevant information with other agents when requested
    - Respect the capabilities and limitations of other agents
    """
        
        return AgentDefinition(
            name=proposal.agent_name,
            description=proposal.agent_description,
            system_prompt=enhanced_prompt,
            capabilities=proposal.capabilities,
            mcp_tools=proposal.mcp_tools,
            constraints=[
                "banking_domain_only",
                "ethical_operations",
                "tool_usage_validation",
                "no_hallucination",
                "automated_operation"
            ],
            a2a_enabled=proposal.a2a_endpoint is not None or 
                    proposal.complexity_analysis.agents_needed > 1,
            created_from_proposal=proposal.proposal_id
        )
    
    def _create_agent_definition(self, proposal: AgentProposal) -> AgentDefinition:
        """Create agent definition from proposal"""
        return AgentDefinition(
            name=proposal.agent_name,
            description=proposal.agent_description,
            system_prompt=proposal.system_prompt,
            capabilities=proposal.capabilities,
            mcp_tools=proposal.mcp_tools,
            constraints=["banking_domain_only", "ethical_operations"],  # Default constraints
            a2a_enabled=proposal.a2a_endpoint is not None,
            created_from_proposal=proposal.proposal_id
        )
    
    async def execute_with_agent(self, agent_id: str, task: str) -> Dict[str, Any]:
        """Execute a task with a specific agent"""
        agent = self.active_agents.get(agent_id)
        
        if not agent:
            # Try to recreate from saved
            saved_agent = self.agent_registry.get(agent_id)
            if saved_agent:
                # Create proposal and agent
                proposal = self._create_proposal_from_saved(
                    saved_agent,
                    ComplexityAnalysis(
                        complexity_level=WorkflowComplexity.COMPLEX,
                        confidence_score=1.0,
                        reasoning="Using saved agent",
                        estimated_steps=1,
                        required_capabilities=saved_agent.definition.capabilities,
                        suggested_tools=saved_agent.definition.mcp_tools
                    )
                )
                self.active_proposals[proposal.proposal_id] = proposal
                proposal.status = AgentProposalStatus.CONFIRMED
                agent = await self.create_agent(proposal.proposal_id)
        
        if not agent:
            return {"error": "Agent not found", "agent_id": agent_id}
        
        # Execute task
        try:
            self.logger.info(f"Executing task with agent {agent.name}: {task}")
            
            # For TCSBancsSpecialistAgent or similar agents
            if hasattr(agent, 'run_agent'):
                # Use the agent's run_agent method
                result = await agent.run_agent(task, resume=False)
                
                # Extract the actual response
                if isinstance(result, str):
                    output = result
                else:
                    output = str(result)
            
            elif hasattr(agent, 'execute'):
                # Use the execute method from IIAgent
                result = await agent.execute(task)
                output = result.get("output", result)
            
            else:
                # Fallback: Send message through message queue
                from src.ii_agent.core.event import RealtimeEvent, EventType
                
                await agent.message_queue.put(
                    RealtimeEvent(
                        type=EventType.USER_MESSAGE,
                        content={"text": task}
                    )
                )
                
                # Wait for response (with timeout)
                timeout = 60  # seconds
                start_time = asyncio.get_event_loop().time()
                output = None
                
                while (asyncio.get_event_loop().time() - start_time) < timeout:
                    # Check if agent has a response
                    if hasattr(agent, 'last_response'):
                        output = agent.last_response
                        break
                    await asyncio.sleep(0.5)
                
                if output is None:
                    output = "Task execution timed out"
            
            # Update usage statistics
            saved_agent = self.agent_registry.get(agent_id)
            if saved_agent:
                saved_agent.usage_count += 1
                saved_agent.last_used = datetime.now()
                # Simple success tracking
                saved_agent.success_rate = (
                    (saved_agent.success_rate * (saved_agent.usage_count - 1) + 1.0) 
                    / saved_agent.usage_count
                )
                self._save_agents()
            
            return {
                "success": True,
                "output": output,
                "agent_id": agent_id,
                "agent_name": agent.name,
                "execution_time": datetime.now().isoformat()
            }
            
        except Exception as e:
            self.logger.error(f"Agent execution failed: {e}")
            import traceback
            self.logger.error(traceback.format_exc())
            
            # Update failure statistics
            saved_agent = self.agent_registry.get(agent_id)
            if saved_agent:
                saved_agent.usage_count += 1
                saved_agent.success_rate = (
                    (saved_agent.success_rate * (saved_agent.usage_count - 1)) 
                    / saved_agent.usage_count
                )
                self._save_agents()
            
            return {
                "success": False,
                "error": str(e),
                "agent_id": agent_id,
                "agent_name": agent.name if agent else "Unknown"
            }

    async def get_agent_status(self, agent_id: str) -> Dict[str, Any]:
        """Get the current status of an agent"""
        agent = self.active_agents.get(agent_id)
        saved_agent = self.agent_registry.get(agent_id)
        
        if not agent and not saved_agent:
            return {"error": "Agent not found", "agent_id": agent_id}
        
        status = {
            "agent_id": agent_id,
            "is_active": agent is not None,
            "is_saved": saved_agent is not None
        }
        
        if agent:
            status.update({
                "name": agent.name,
                "description": agent.description,
                "state": agent.state.value if hasattr(agent, 'state') else "unknown",
                "capabilities": agent.capabilities if hasattr(agent, 'capabilities') else [],
                "a2a_enabled": hasattr(agent, 'a2a_endpoint') and agent.a2a_endpoint is not None
            })
            
            if hasattr(agent, 'a2a_endpoint') and agent.a2a_endpoint:
                status["a2a_endpoint"] = agent.a2a_endpoint
        
        if saved_agent:
            status.update({
                "usage_count": saved_agent.usage_count,
                "success_rate": saved_agent.success_rate,
                "last_used": saved_agent.last_used.isoformat() if saved_agent.last_used else None,
                "created_at": saved_agent.creation_date.isoformat()
            })
        
        return status

    async def shutdown_agent(self, agent_id: str) -> bool:
        """Shutdown an active agent"""
        agent = self.active_agents.get(agent_id)
        if not agent:
            return False
        
        try:
            # Stop A2A server if running
            if hasattr(self, 'a2a_servers') and agent_id in self.a2a_servers:
                # A2A server cleanup would go here
                del self.a2a_servers[agent_id]
            
            # Cancel any running tasks
            if hasattr(agent, 'cancel'):
                agent.cancel()
            
            # Remove from active agents
            del self.active_agents[agent_id]
            
            self.logger.info(f"Shutdown agent: {agent_id}")
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to shutdown agent {agent_id}: {e}")
            return False

    async def execute_multi_agent_task(
        self, 
        task: str, 
        required_capabilities: List[str]
    ) -> Dict[str, Any]:
        """
        Execute a task that requires multiple agents with different capabilities.
        This demonstrates A2A communication between agents.
        """
        try:
            # Find agents with required capabilities
            selected_agents = []
            for capability in required_capabilities:
                agent_found = False
                
                # Check active agents first
                for agent_id, agent in self.active_agents.items():
                    if hasattr(agent, 'capabilities') and capability in agent.capabilities:
                        selected_agents.append((agent_id, agent))
                        agent_found = True
                        break
                
                # If not found in active, check saved agents
                if not agent_found:
                    for agent_id, saved_agent in self.agent_registry.items():
                        if capability in saved_agent.definition.capabilities:
                            # Activate the saved agent
                            proposal = self._create_proposal_from_saved(
                                saved_agent,
                                ComplexityAnalysis(
                                    complexity_level=WorkflowComplexity.COMPLEX,
                                    confidence_score=1.0,
                                    reasoning="Multi-agent task",
                                    estimated_steps=1,
                                    required_capabilities=[capability],
                                    suggested_tools=saved_agent.definition.mcp_tools
                                )
                            )
                            self.active_proposals[proposal.proposal_id] = proposal
                            proposal.status = AgentProposalStatus.CONFIRMED
                            agent = await self.create_agent(proposal.proposal_id)
                            
                            if agent:
                                selected_agents.append((agent.agent_id, agent))
                                agent_found = True
                                break
                
                if not agent_found:
                    return {
                        "success": False,
                        "error": f"No agent found with capability: {capability}"
                    }
            
            # Execute task with coordination
            results = {}
            coordinator_agent_id, coordinator_agent = selected_agents[0]
            
            # Coordinator executes main task
            coordinator_result = await self.execute_with_agent(
                coordinator_agent_id,
                f"Coordinate the following task with other agents: {task}"
            )
            results["coordinator"] = coordinator_result
            
            # If A2A is enabled, agents can communicate directly
            if os.getenv("ENABLE_A2A", "false").lower() == "true":
                # Agents will communicate via A2A
                self.logger.info("Agents communicating via A2A protocol")
            else:
                # Fallback: Sequential execution
                for i, (agent_id, agent) in enumerate(selected_agents[1:]):
                    sub_task = f"Assist with: {task} (Part {i+2})"
                    result = await self.execute_with_agent(agent_id, sub_task)
                    results[f"agent_{i+2}"] = result
            
            return {
                "success": True,
                "task": task,
                "agents_used": [agent_id for agent_id, _ in selected_agents],
                "results": results
            }
            
        except Exception as e:
            self.logger.error(f"Multi-agent task execution failed: {e}")
            return {
                "success": False,
                "error": str(e)
            }
    
    def get_registry(self) -> List[Dict[str, Any]]:
        """Get list of all available agents"""
        registry = []
        
        # Add saved agents
        for agent in self.agent_registry.values():
            registry.append({
                "agent_id": agent.agent_id,
                "name": agent.name,
                "description": agent.description,
                "type": "saved",
                "usage_count": agent.usage_count,
                "success_rate": agent.success_rate,
                "capabilities": agent.definition.capabilities
            })
        
        # Add active agents
        for agent_id, agent in self.active_agents.items():
            if agent_id not in self.agent_registry:
                registry.append({
                    "agent_id": agent_id,
                    "name": agent.name,
                    "description": agent.description,
                    "type": "active",
                    "capabilities": agent.capabilities
                })
        
        return registry
    
    def get_proposal(self, proposal_id: str) -> Optional[AgentProposal]:
        """Get a specific proposal"""
        return self.active_proposals.get(proposal_id)
    
    def get_active_proposals(self) -> List[AgentProposal]:
        """Get all active proposals"""
        return list(self.active_proposals.values())
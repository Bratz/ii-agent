"""
CLI interface for the Agent.

This script provides a command-line interface for interacting with the Agent.
It instantiates an Agent and prompts the user for input, which is then passed to the Agent.
"""

import os
import argparse
import logging
import asyncio
from typing import Any, Dict, List, Optional
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

from src.ii_agent.core.event import RealtimeEvent, EventType
from src.ii_agent.utils.constants import TOKEN_BUDGET
from utils import parse_common_args, create_workspace_manager_for_connection
from rich.console import Console
from rich.panel import Panel

from src.ii_agent.tools import get_system_tools
from src.ii_agent.tools.message_tool import MessageTool
from src.ii_agent.tools.complete_tool import ReturnControlToUserTool, CompleteTool
from src.ii_agent.prompts.system_prompt import (
    SYSTEM_PROMPT, 
    SYSTEM_PROMPT_WITH_SEQ_THINKING,
    get_banking_prompt
)
from src.ii_agent.agents.anthropic_fc import AnthropicFC
from src.ii_agent.utils import WorkspaceManager
from src.ii_agent.llm import get_client
from src.ii_agent.llm.context_manager.llm_summarizing import LLMSummarizingContextManager
from src.ii_agent.llm.token_counter import TokenCounter
from src.ii_agent.db.manager import DatabaseManager
from src.ii_agent.llm.ollama import OllamaContextManager, OllamaAdaptiveContextManager

# MCP/Banking imports
from wrappers.mcp_client_wrapper import MCPClientWrapper
from src.ii_agent.tools.banking_tool_registry import mcp_tool_registry
from src.ii_agent.tools.mcp_tool_adapter import create_mcp_tool_adapters
from wrappers.ollama_wrapper import OllamaWrapper, OllamaConfig
MCP_AVAILABLE = True

from src.ii_agent.tools.base import LLMTool, ToolImplOutput

MAX_OUTPUT_TOKENS_PER_TURN = 32768
MAX_TURNS = 200

# Banking-specific configuration
BANKING_MCP_SERVICES = {
    "core_banking": os.getenv("CORE_BANKING_URL", "http://localhost:8082"),
}


def setup_comprehensive_logging(log_path: str, minimize_stdout: bool = False) -> logging.Logger:
    """Set up comprehensive logging that captures all loggers"""
    
    # Ensure log directory exists
    log_dir = os.path.dirname(log_path) if os.path.dirname(log_path) else '.'
    if not os.path.exists(log_dir):
        os.makedirs(log_dir, exist_ok=True)
        print(f"Created log directory: {log_dir}")
    
    # Remove existing log file
    if os.path.exists(log_path):
        os.remove(log_path)
        print(f"Removed existing log file: {log_path}")
    
    # Create formatters
    detailed_formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(funcName)s:%(lineno)d - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    console_formatter = logging.Formatter(
        '%(levelname)s - %(message)s'
    )
    
    # Create file handler
    file_handler = logging.FileHandler(log_path, mode='a', encoding='utf-8')
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(detailed_formatter)
    
    # Configure root logger to capture everything
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)
    # Remove any existing handlers
    root_logger.handlers.clear()
    root_logger.addHandler(file_handler)
    
    # Add console handler if not minimizing logs
    if not minimize_stdout:
        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.INFO)
        console_handler.setFormatter(console_formatter)
        root_logger.addHandler(console_handler)
    
    # Configure specific loggers to ensure they're captured
    loggers_to_configure = [
        'agent_logs',
        'ii_agent',
        'src.ii_agent',
        'src.ii_agent.llm',
        'src.ii_agent.llm.ollama',
        'src.ii_agent.agents',
        'src.ii_agent.tools',
        'httpx',
        'asyncio',
    ]
    
    for logger_name in loggers_to_configure:
        logger = logging.getLogger(logger_name)
        logger.setLevel(logging.DEBUG)
        logger.propagate = True
    
    # Create and configure the main agent logger
    agent_logger = logging.getLogger('agent_logs')
    
    # Write initial log entries
    agent_logger.info("="*60)
    agent_logger.info("II-Agent CLI Starting")
    agent_logger.info(f"Log file: {os.path.abspath(log_path)}")
    agent_logger.info(f"Python version: {os.sys.version}")
    agent_logger.info(f"Current directory: {os.getcwd()}")
    agent_logger.info("="*60)
    
    # Flush to ensure logs are written
    for handler in root_logger.handlers:
        handler.flush()
    
    # Verify log file was created
    if os.path.exists(log_path):
        size = os.path.getsize(log_path)
        print(f"Log file created successfully: {log_path} ({size} bytes)")
    else:
        print(f"WARNING: Log file was not created at {log_path}")
    
    return agent_logger


async def async_main():
    """Async main entry point"""
    # Parse command-line arguments
    parser = argparse.ArgumentParser(description="CLI for interacting with the Agent")
    parser = parse_common_args(parser)
    
    # Add MCP-inclusion arguments
    parser.add_argument(
        "--enable-mcp",
        action="store_true",
        default=bool(os.getenv("ENABLE_MCP", "false").lower() == "true"),
        help="Enable MCP tool integration"
    )
    
    # Add banking mode flag
    parser.add_argument(
        "--enable-banking",
        action="store_true",
        default=bool(os.getenv("ENABLE_BANKING", "false").lower() == "true"),
        help="Enable banking mode with MCP services"
    )
    
    parser.add_argument(
        "--user-role",
        type=str,
        choices=["admin", "customer", "guest"],
        default="customer",
        help="User role for banking operations"
    )

    # Add MCP-tools-only flag
    parser.add_argument(
        "--mcp-tools-only",
        action="store_true",
        default=bool(os.getenv("MCP_TOOLS_ONLY", "false").lower() == "true"),
        help="Load only MCP tools, exclude system tools (useful for banking)"
    )

    # Add Ollama-specific arguments
    parser.add_argument(
        "--ollama-base-url",
        type=str,
        default=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        help="Ollama server base URL"
    )
    parser.add_argument(
        "--ollama-model",
        type=str,
        default=os.getenv("OLLAMA_MODEL", "llama3.1:8b"),
        help="Ollama model to use"
    )

    args = parser.parse_args()

    # Set up comprehensive logging
    logger_for_agent_logs = setup_comprehensive_logging(
        args.logs_path, 
        args.minimize_stdout_logs
    )
    
    # Log parsed arguments
    logger_for_agent_logs.info(f"Parsed arguments: {vars(args)}")

    # Initialize console
    console = Console()

    # Initialize database manager
    db_manager = DatabaseManager()

    # Create a new workspace manager for the CLI session
    workspace_manager, session_id = create_workspace_manager_for_connection(
        args.workspace, args.use_container_workspace
    )
    workspace_path = workspace_manager.root

    # Create a new session
    db_manager.create_session(
        session_uuid=session_id, workspace_path=workspace_manager.root
    )
    logger_for_agent_logs.info(
        f"Created new session {session_id} with workspace at {workspace_manager.root}"
    )

    # Initialize MCP wrapper(s)
    mcp_wrappers = {}
    available_tools = []
    
    if args.enable_mcp and MCP_AVAILABLE:
        if args.enable_banking:
            # Banking mode: Initialize MCP services
            logger_for_agent_logs.info("Initializing TCS BaNCS MCP services...")
            
            for service_name, service_url in BANKING_MCP_SERVICES.items():
                try:
                    mcp_wrapper = MCPClientWrapper(
                        base_url=service_url,
                        sse_endpoint=os.getenv(f"{service_name.upper()}_SSE_URL", f"{service_url}/mcp/sse"),
                        api_key=os.getenv(f"{service_name.upper()}_API_KEY", "test-api-key-123"),
                    )
                    await mcp_wrapper.initialize()
                    mcp_wrappers[service_name] = mcp_wrapper
                    
                    # Log discovered tools
                    service_tools = await mcp_wrapper.list_available_tools()
                    available_tools.extend(service_tools)
                    logger_for_agent_logs.info(f"{service_name}: {len(service_tools)} tools available")
                    
                    if not args.minimize_stdout_logs:
                        console.print(f"[green]✓[/green] {service_name}: {len(service_tools)} tools")
                        
                except Exception as e:
                    logger_for_agent_logs.warning(f"Failed to initialize {service_name}: {e}")
                    if not args.minimize_stdout_logs:
                        console.print(f"[yellow]⚠[/yellow] {service_name}: Failed - {str(e)}")
            
            # Display banking tools summary
            if not args.minimize_stdout_logs and mcp_wrappers:
                stats = mcp_tool_registry.get_statistics()
                console.print(f"\n[bold]TCS BaNCS Tools Summary:[/bold]")
                for category, count in stats["categories"].items():
                    console.print(f"  {category}: {count} tools")
        else:
            # Standard MCP mode: Single MCP service
            try:
                mcp_wrapper = MCPClientWrapper(
                    base_url=os.getenv("MCP_BASE_URL", "http://localhost:8082"),
                    sse_endpoint=os.getenv("MCP_SSE_URL", "http://localhost:8084/mcp"),
                    api_key=os.getenv("MCP_API_KEY", "test-api-key-123"),
                )
                await mcp_wrapper.initialize()
                mcp_wrappers["default"] = mcp_wrapper

                # Log discovered tools
                available_tools = await mcp_wrapper.list_available_tools()
                logger_for_agent_logs.info(f"Available MCP Tools: {len(available_tools)}")
                
                if not args.minimize_stdout_logs:
                    console.print(f"[bold]Available MCP Tools:[/bold]")
                    for tool in available_tools[:10]:
                        console.print(f"- {tool['name']}: {tool.get('description', 'No description')}")
                    if len(available_tools) > 10:
                        console.print(f"... and {len(available_tools) - 10} more")
                        
            except Exception as e:
                logger_for_agent_logs.warning(f"Failed to initialize MCP wrapper: {e}")
                available_tools = []
    elif args.enable_mcp and not MCP_AVAILABLE:
        logger_for_agent_logs.warning("MCP tools requested but not available. Check imports.")
        if not args.minimize_stdout_logs:
            console.print("[yellow]Warning: MCP tools not available. Check installation.[/yellow]")

    # Print welcome message
    if not args.minimize_stdout_logs:
        # Customize welcome message based on LLM client
        llm_info = f"LLM: {args.llm_client}"
        if args.llm_client == "ollama":
            llm_info = f"LLM: Ollama ({args.ollama_model}) at {args.ollama_base_url}"
        
        # Add mode info
        mode_info = "Standard mode"
        if args.enable_banking:
            mode_info = f"Banking mode (Role: {args.user_role})"
        elif args.enable_mcp:
            mode_info = "MCP-enabled mode"
        
        console.print(
            Panel(
                "[bold]II-Agent CLI[/bold]\n\n"
                + f"Session ID: {session_id}\n"
                + f"Workspace: {workspace_path}\n"
                + f"{llm_info}\n"
                + f"Mode: {mode_info}\n"
                + f"Log file: {os.path.abspath(args.logs_path)}\n\n"
                + "Type your instructions to the agent. Press Ctrl+C to exit.\n"
                + "Type 'exit' or 'quit' to end the session.",
                title="[bold blue]II-Agent CLI[/bold blue]",
                border_style="blue",
                padding=(1, 2),
            )
        )
    else:
        logger_for_agent_logs.info(
            f"II-Agent CLI started with session {session_id}. Waiting for user input."
        )

    # Initialize LLM client
    client_kwargs = {
        "model_name": args.model_name,
    }
    
    logger_for_agent_logs.info(f"Initializing LLM client: {args.llm_client}")
    
    if args.llm_client == "anthropic-direct":
        client_kwargs["use_caching"] = False
        client_kwargs["project_id"] = args.project_id
        client_kwargs["region"] = args.region
    elif args.llm_client == "openai-direct":
        client_kwargs["azure_model"] = args.azure_model
        client_kwargs["cot_model"] = args.cot_model
    elif args.llm_client == "ollama":
        # Add Ollama-specific configuration
        client_kwargs["base_url"] = args.ollama_base_url
        client_kwargs["model_name"] = args.ollama_model
        client_kwargs["timeout"] = 300
        
        logger_for_agent_logs.info(f"Ollama configuration: {client_kwargs}")
        
        # Check if Ollama is available
        try:
            import httpx
            async with httpx.AsyncClient() as http_client:
                response = await http_client.get(f"{args.ollama_base_url}/api/tags")
                response.raise_for_status()
                available_models = [m["name"] for m in response.json().get("models", [])]
                
                logger_for_agent_logs.info(f"Available Ollama models: {available_models}")
                
                if args.ollama_model not in available_models:
                    logger_for_agent_logs.warning(
                        f"Model {args.ollama_model} not found. Available models: {', '.join(available_models)}"
                    )
                    console.print(
                        f"[yellow]Warning: Model {args.ollama_model} not found in Ollama.[/yellow]\n"
                        f"Available models: {', '.join(available_models)}\n"
                        f"You can pull it with: ollama pull {args.ollama_model}"
                    )
                else:
                    logger_for_agent_logs.info(f"Using Ollama model: {args.ollama_model}")
                    
        except Exception as e:
            error_msg = (
                f"Failed to connect to Ollama at {args.ollama_base_url}.\n"
                "Make sure Ollama is running with: ollama serve"
            )
            logger_for_agent_logs.error(f"{error_msg} - Error: {str(e)}")
            console.print(f"[red]{error_msg}[/red]")
            console.print(f"[red]Error: {str(e)}[/red]")
            return
    
    # Create LLM client
    try:
        client = get_client(
            args.llm_client,
            **client_kwargs
        )
        logger_for_agent_logs.info(f"Successfully created LLM client: {type(client).__name__}")
    except Exception as e:
        logger_for_agent_logs.error(f"Failed to create LLM client: {e}", exc_info=True)
        console.print(f"[red]Failed to create LLM client: {e}[/red]")
        return

    # Initialize workspace manager with the session-specific workspace
    workspace_manager = WorkspaceManager(
        root=workspace_path, container_workspace=args.use_container_workspace
    )

    # Initialize token counter
    token_counter = TokenCounter()

    # Create context manager based on LLM client type
    if args.llm_client == "ollama":
        # Determine context strategy based on model
        ollama_context_strategy = os.getenv("OLLAMA_CONTEXT_STRATEGY", "auto")
        
        if ollama_context_strategy == "auto":
            # Use adaptive manager that chooses based on model
            context_manager = OllamaAdaptiveContextManager(
                token_counter=token_counter,
                logger=logger_for_agent_logs,
                token_budget=4096,
                model_name=args.ollama_model,
                client=client
            )
            logger_for_agent_logs.info(f"Using adaptive context strategy for Ollama model: {args.ollama_model}")
        else:
            # Use specific strategy
            context_manager = OllamaContextManager.create(
                token_counter=token_counter,
                logger=logger_for_agent_logs,
                token_budget=4096,
                strategy=ollama_context_strategy,
                client=client if ollama_context_strategy == "summarizing" else None
            )
            logger_for_agent_logs.info(f"Using {ollama_context_strategy} context strategy for Ollama")
    else:
        # Use full summarizing context manager for cloud LLMs
        context_manager = LLMSummarizingContextManager(
            client=client,
            token_counter=token_counter,
            logger=logger_for_agent_logs,
            token_budget=TOKEN_BUDGET
        )
        logger_for_agent_logs.info("Using LLM summarizing context manager")

    queue = asyncio.Queue()

    # Configure tools based on mode and LLM client
    if args.mcp_tools_only and args.enable_mcp:
        # MCP-only mode with essential communication tools
        tools = [
            MessageTool(),
            ReturnControlToUserTool() if True else CompleteTool(),  # TODO: detect interactive mode
        ]
        logger_for_agent_logs.info(f"MCP-only mode: Loaded {len(tools)} essential communication tools")
        system_tools_count = len(tools)
    else:
        # Standard mode - load system tools
        if args.llm_client == "ollama":
            # Reduced tools for Ollama
            tool_args = {
                "deep_research": False,
                "pdf": False,
                "media_generation": False,
                "audio_generation": False,
                "browser": False,
                "memory_tool": "none",
            }
        else:
            tool_args = {
                "deep_research": False,
                "pdf": True,
                "media_generation": False,
                "audio_generation": False,
                "browser": True,
                "memory_tool": args.memory_tool,
            }
        
        # Add banking-specific flags if needed
        if args.enable_banking and mcp_wrappers:
            tool_args["sequential_thinking"] = True
        
        logger_for_agent_logs.info(f"Tool configuration: {tool_args}")
        
        tools = get_system_tools(
            client=client,
            workspace_manager=workspace_manager,
            message_queue=queue,
            container_id=args.docker_container_id,
            ask_user_permission=args.needs_permission,
            tool_args=tool_args,
        )
        
        system_tools_count = len(tools)
        logger_for_agent_logs.info(f"Loaded {system_tools_count} system tools")
    
    # Select appropriate system prompt
    if args.enable_banking:
        # Use role-specific banking prompt
        llm_type = "ollama" if args.llm_client == "ollama" else "cloud"
        system_prompt = get_banking_prompt(args.user_role, llm_type)
        logger_for_agent_logs.info(f"Using banking prompt for role: {args.user_role} ({llm_type})")
    else:
        # Standard mode - use original prompts
        if "sequential_thinking" in tool_args and tool_args["sequential_thinking"]:
            system_prompt = SYSTEM_PROMPT_WITH_SEQ_THINKING
        else:
            system_prompt = SYSTEM_PROMPT
        logger_for_agent_logs.info("Using standard system prompt")
    
    # Add MCP tools if enabled
    if args.enable_mcp and mcp_wrappers and MCP_AVAILABLE:
        logger_for_agent_logs.info("Adding MCP tools to agent...")
        
        # Debug: Check registry state before
        logger_for_agent_logs.debug(f"Registry has {len(mcp_tool_registry._tools)} tools before adapter creation")
        
        if args.enable_banking:
            # Use banking mode to get only the 3 core tools
            mcp_adapters = create_mcp_tool_adapters(
                mcp_wrapper=next(iter(mcp_wrappers.values())),
                banking_mode=True
            )
            logger_for_agent_logs.info(f"Created {len(mcp_adapters)} banking tool adapters")
            for adapter in mcp_adapters:
                logger_for_agent_logs.info(f"  - Banking tool: {adapter.name}")
        else:
            # Standard mode - get all tools from registry
            mcp_adapters = create_mcp_tool_adapters(
                registry=mcp_tool_registry,
                include_deprecated=False,
                categories=None if args.user_role == "admin" else ["accounts", "transfers"],
                tags=None
            )
        
        tools.extend(mcp_adapters)
        
        logger_for_agent_logs.info(
            f"Total tools available: {len(tools)} "
            f"(System: {system_tools_count}, MCP: {len(mcp_adapters)})"
        )

    # Create agent based on mode
    agent = None
    agent_runner = None
    event_stream = None
    
    if args.enable_banking and mcp_wrappers:
        # Banking mode: Use TCSBancsSpecialistAgent
        from src.ii_agent.agents.tcs_bancs_specialist_agent import TCSBancsSpecialistAgent
        from src.ii_agent.core.event_stream import EventStream
        from src.ii_agent.core.agent import AgentContext
        from src.ii_agent.tools.tool_manager import AgentToolManager
        
        logger_for_agent_logs.info("Creating TCS BaNCS Specialist Agent...")
        
        # Create event stream
        event_stream = EventStream()
        
        # Create appropriate Ollama wrapper/client
        ollama_instance = None
        if args.llm_client == "ollama":
            # Create OllamaWrapper for banking agent
            wrapper_config = OllamaConfig(
                base_url=args.ollama_base_url,
                intent_model=args.ollama_model,
                response_model=args.ollama_model,
                reasoning_model=args.ollama_model,
                embedding_model="nomic-embed-text:latest"
                    )
            logger_for_agent_logs.info(f"Creating OllamaWrapper with config:")
            logger_for_agent_logs.info(f"  intent_model: {wrapper_config.intent_model}")
            logger_for_agent_logs.info(f"  response_model: {wrapper_config.response_model}")
            logger_for_agent_logs.info(f"  reasoning_model: {wrapper_config.reasoning_model}")
            ollama_instance = OllamaWrapper(wrapper_config)
            await ollama_instance.initialize()
            logger_for_agent_logs.info(f"Created OllamaWrapper with model: {args.ollama_model}")
        
        # Create banking specialist agent
        agent = TCSBancsSpecialistAgent(
            ollama_wrapper=ollama_instance,
            event_stream=event_stream
        )
        
        # Create agent context with complete information
        agent_context = AgentContext(
            session_id=session_id,
            working_memory={
                "user_role": args.user_role,
                "workspace_path": workspace_path,
                "llm_type": args.llm_client,
                "mode": "banking",
                "session_start": datetime.now().isoformat()
            }
        )
        
        # Initialize agent with all components
        mcp_wrapper = next(iter(mcp_wrappers.values())) if mcp_wrappers else None
        await agent.initialize(agent_context, mcp_wrapper, ollama_instance)
        
        # Set up tool manager with banking tools
        tool_manager = AgentToolManager(
            tools=tools,
            logger_for_agent_logs=logger_for_agent_logs,
            interactive_mode=True,
            event_stream=event_stream
        )
        agent.tool_manager = tool_manager
        
        # Subscribe to events for console output
        async def handle_banking_event(event: RealtimeEvent):
            if not args.minimize_stdout_logs:
                if event.type == EventType.USER_MESSAGE:
                    console.print(f"\n[bold blue]👤 User:[/bold blue] {event.content.get('message', '')}")
                elif event.type == EventType.AGENT_THINKING:
                    thought_num = event.content.get('thought_number', '')
                    total = event.content.get('total_thoughts', '')
                    console.print(f"[dim]💭 Thinking ({thought_num}/{total})...[/dim]")
                elif event.type == EventType.TOOL_CALL:
                    tool_name = event.content.get('tool', '')
                    step_num = event.content.get('step_number', '')
                    desc = event.content.get('description', '')
                    console.print(f"[yellow]🔧 Step {step_num}: {desc}[/yellow]")
                    console.print(f"   [dim]Tool: {tool_name}[/dim]")
                elif event.type == EventType.TOOL_RESULT:
                    if event.content.get('success'):
                        console.print(f"[green]   ✓ Step completed successfully[/green]")
                    else:
                        error = event.content.get('error', 'Unknown error')
                        console.print(f"[red]   ✗ Step failed: {error}[/red]")
                elif event.type == EventType.AGENT_RESPONSE:
                    msg_type = event.content.get('type', '')
                    if msg_type == 'acknowledgment':
                        console.print(f"[dim]🤖 {event.content.get('message', '')}[/dim]")
                    elif msg_type == 'final_response':
                        console.print(f"\n[bold green]🏦 Banking Result:[/bold green]")
                        console.print(event.content.get('message', ''))
                    elif msg_type == 'completion':
                        console.print(f"[dim]✅ {event.content.get('message', '')}[/dim]")
                elif event.type == EventType.ERROR:
                    console.print(f"[red]❌ Error: {event.content.get('error', '')}[/red]")
                elif event.type == EventType.AGENT_INITIALIZED:
                    console.print(f"[green]✅ Banking agent initialized successfully[/green]")
        
        event_stream.subscribe(handle_banking_event)
        
        # Define async runner for banking agent
        async def run_banking_agent(user_input: str):
            """Run the banking agent with async execution"""
            return await agent.execute(user_input)
        
        agent_runner = run_banking_agent
        logger_for_agent_logs.info("TCS BaNCS Specialist Agent created and initialized")
        
    else:
        # Standard mode: Use AnthropicFC
        logger_for_agent_logs.info("Creating standard AnthropicFC agent...")
        
        agent = AnthropicFC(
            system_prompt=system_prompt,
            client=client,
            workspace_manager=workspace_manager,
            tools=tools,
            message_queue=queue,
            logger_for_agent_logs=logger_for_agent_logs,
            context_manager=context_manager,
            max_output_tokens_per_turn=MAX_OUTPUT_TOKENS_PER_TURN,
            max_turns=MAX_TURNS,
            session_id=session_id,
        )
        
        # Define sync runner for standard agent
        def run_standard_agent(user_input: str):
            """Run the standard agent"""
            return agent.run_agent(user_input, resume=True)
        
        agent_runner = run_standard_agent
        logger_for_agent_logs.info("AnthropicFC agent created")
    
    # Debug: Verify tool registration
    logger_for_agent_logs.info("=== Agent Tool Verification ===")
    agent_tools = agent.tool_manager.get_tools() if hasattr(agent, 'tool_manager') else []
    logger_for_agent_logs.info(f"Agent has {len(agent_tools)} tools total:")
    
    # Group by type
    tool_types = {}
    for tool in agent_tools:
        tool_type = type(tool).__name__
        if tool_type not in tool_types:
            tool_types[tool_type] = []
        tool_types[tool_type].append(tool.name)
    
    for tool_type, tool_names in tool_types.items():
        logger_for_agent_logs.info(f"  {tool_type}: {tool_names}")
    
    # Specifically check for banking tools
    if args.enable_banking:
        banking_tool_names = ['list_banking_apis', 'get_api_structure', 'invoke_banking_api']
        for tool_name in banking_tool_names:
            try:
                tool = agent.tool_manager.get_tool(tool_name)
                logger_for_agent_logs.info(f"  ✓ {tool_name}: Available")
            except ValueError:
                logger_for_agent_logs.error(f"  ✗ {tool_name}: NOT FOUND")

    # Create background task for message processing (for standard agent)
    message_task = None
    if hasattr(agent, 'start_message_processing'):
        message_task = agent.start_message_processing()

    loop = asyncio.get_running_loop()
    
    # Main interaction loop
    try:
        while True:
            # Use async input
            if args.prompt is None:
                user_input = await loop.run_in_executor(None, lambda: input("\nUser input: "))
            else:
                user_input = args.prompt
                args.prompt = None  # Only use prompt once

            logger_for_agent_logs.info(f"User input: {user_input}")

            # Add to message queue if standard agent
            if hasattr(agent, 'message_queue'):
                agent.message_queue.put_nowait(
                    RealtimeEvent(type=EventType.USER_MESSAGE, content={"text": user_input})
                )

            if user_input.lower() in ["exit", "quit"]:
                console.print("[bold]Exiting...[/bold]")
                logger_for_agent_logs.info("User requested exit")
                break

            logger_for_agent_logs.info("Agent is processing...")
            
            try:
                # Execute based on agent type
                if args.enable_banking and hasattr(agent, 'execute'):
                    # Async execution for banking agent
                    result = await agent_runner(user_input)
                else:
                    # Sync execution for standard agent in executor
                    result = await loop.run_in_executor(
                        None,
                        lambda: agent_runner(user_input)
                    )
                
                logger_for_agent_logs.info(f"Agent response: {result}")
                
                # For banking agent, display summary if not shown via events
                if args.enable_banking and isinstance(result, dict) and args.minimize_stdout_logs:
                    console.print(f"\n[bold]Result Summary:[/bold]")
                    if 'plan_summary' in result:
                        summary = result['plan_summary']
                        console.print(f"Steps: {summary['successful_steps']}/{summary['total_steps']} successful")
                    if 'result' in result and 'summary' in result['result']:
                        console.print(f"Summary: {result['result']['summary']}")
                        
            except (KeyboardInterrupt, asyncio.CancelledError):
                if hasattr(agent, 'cancel'):
                    agent.cancel()
                logger_for_agent_logs.info("Agent cancelled")
            except Exception as e:
                logger_for_agent_logs.error(f"Error during agent execution: {str(e)}", exc_info=True)
                console.print(f"[red]Error: {str(e)}[/red]")

            logger_for_agent_logs.info("\n" + "-" * 40 + "\n")

    except KeyboardInterrupt:
        console.print("\n[bold]Session interrupted. Exiting...[/bold]")
        logger_for_agent_logs.info("Session interrupted by user")
        loop.stop()
    except Exception as e:
        logger_for_agent_logs.error(f"Unexpected error in main loop: {e}", exc_info=True)
        console.print(f"[red]Unexpected error: {e}[/red]")
    finally:
        # Cleanup tasks
        if message_task:
            message_task.cancel()
        
        # Close all MCP connections if any
        if mcp_wrappers:
            for service_name, wrapper in mcp_wrappers.items():
                try:
                    await wrapper.close()
                    logger_for_agent_logs.info(f"Closed {service_name} MCP connection")
                except Exception as e:
                    logger_for_agent_logs.error(f"Error closing {service_name}: {e}")
        
        # Close Ollama wrapper if created
        if args.enable_banking and args.llm_client == "ollama" and 'ollama_instance' in locals():
            try:
                await ollama_instance.close()
                logger_for_agent_logs.info("Closed Ollama wrapper")
            except Exception as e:
                logger_for_agent_logs.error(f"Error closing Ollama wrapper: {e}")
        
        logger_for_agent_logs.info("Cleanup completed")

    console.print("[bold]Goodbye![/bold]")
    logger_for_agent_logs.info("II-Agent CLI ended")


if __name__ == "__main__":
    asyncio.run(async_main())
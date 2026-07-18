# DEPRECATED: Replaced by SOUL-driven agent_builder.py for DB-backed agents.
# Banking personality is now defined via SOUL text + Banking API skill in the agent creator.
# Kept for the legacy init flow.
"""
TCS BaNCS Specialist Agent using II-Agent Framework
Enhanced with MCP prompt support and proper UI mode handling
"""
from typing import Optional, List, Any, Dict
import logging
import asyncio

from src.ii_agent.agents.anthropic_fc import AnthropicFC
from src.ii_agent.prompts.system_prompt import get_banking_prompt
from src.ii_agent.utils.logging_config import get_logger


class TCSBancsSpecialistAgent(AnthropicFC):
    """Banking specialist extending AnthropicFC with MCP prompt support and UI mode awareness."""
    
    @classmethod
    async def create(
        cls,
        client,
        tools,
        workspace_manager,
        message_queue,
        logger_for_agent_logs,
        context_manager,
        user_role: str = "customer",
        mcp_wrapper=None,
        use_mcp_prompts: bool = True,
        ui_mode: str = "traditional",
        system_prompt: str = None,
        **kwargs
    ):
        """
        Async factory method to create agent with MCP prompts.

        Args:
            client: LLM client
            tools: Available tools
            workspace_manager: Workspace manager
            message_queue: Message queue
            logger_for_agent_logs: Logger for agent logs
            context_manager: Context manager
            user_role: User role (customer, admin, etc.)
            mcp_wrapper: MCP client wrapper for prompts
            use_mcp_prompts: Whether to use MCP prompts (default: True)
            ui_mode: UI display mode ('traditional' or 'agentic')
            system_prompt: Base system prompt with agent loop/rules (from ws_server)
            **kwargs: Additional arguments for parent class

        Returns:
            TCSBancsSpecialistAgent: Initialized agent instance
        """
        logger = get_logger("TCSBancsAgent")
        banking_context = None
        mcp_prompts_metadata = {}

        # Try to load banking-specific context from MCP prompts
        if mcp_wrapper and use_mcp_prompts:
            try:
                logger.info("Discovering MCP prompts...")
                available_prompts = await mcp_wrapper.list_prompts()
                logger.info(f"Found {len(available_prompts)} MCP prompts: {[p['name'] for p in available_prompts]}")

                mcp_prompts_metadata = {
                    prompt['name']: prompt
                    for prompt in available_prompts
                }

                prompt_name = "banking_specialist"
                if prompt_name in mcp_prompts_metadata:
                    logger.info(f"Loading MCP prompt: {prompt_name} for role: {user_role}")
                    prompt_data = await mcp_wrapper.get_prompt(
                        prompt_name,
                        {"role": user_role}
                    )

                    if 'messages' in prompt_data and prompt_data['messages']:
                        raw_content = prompt_data['messages'][0]['content']
                        # Validate: content must be a real prompt string, not metadata/repr
                        if isinstance(raw_content, str) and len(raw_content) > 200 and "fn=<function" not in raw_content:
                            banking_context = raw_content
                            logger.info(f"Successfully loaded MCP banking context ({len(banking_context)} chars)")
                        else:
                            logger.warning(f"MCP prompt returned metadata instead of content (len={len(str(raw_content))}), falling back to local")
                    else:
                        logger.warning("MCP prompt response missing messages")

            except Exception as e:
                logger.error(f"Failed to load MCP prompts: {e}")
                logger.info("Falling back to local prompts")

        # Fallback to local banking context
        if not banking_context:
            llm_type = "ollama" if "ollama" in str(type(client)).lower() else "cloud"
            banking_context = get_banking_prompt(user_role, llm_type)
            logger.info(f"Using local prompt for role: {user_role}, llm_type: {llm_type}")

        # Merge: base system prompt (agent loop/rules) + banking context
        if system_prompt:
            merged_prompt = system_prompt + "\n\n<banking_context>\n" + banking_context + "\n</banking_context>"
            logger.info(f"Merged base system prompt ({len(system_prompt)} chars) with banking context ({len(banking_context)} chars)")
        else:
            merged_prompt = banking_context
            logger.info("No base system prompt provided, using banking context only")

        # Apply UI mode instructions
        final_prompt = cls._apply_ui_mode_instructions(merged_prompt, ui_mode, logger)

        # Append A2UI v0.9 instructions LAST so they take precedence over
        # TRADITIONAL_UI_INSTRUCTIONS (which forbids raw JSON).  The A2UI tool
        # is the one exception where the LLM must produce structured JSON.
        try:
            from src.ii_agent.prompts.a2ui_instructions import A2UI_PROMPT_INSTRUCTIONS
            final_prompt += "\n" + A2UI_PROMPT_INSTRUCTIONS
            logger.info(f"A2UI instructions appended ({len(A2UI_PROMPT_INSTRUCTIONS)} chars) — takes precedence over UI mode")
        except ImportError:
            logger.warning("A2UI instructions not found — skipping")

        # Dump final prompt to file for debugging
        import os
        prompt_dump_path = os.path.join(os.path.dirname(__file__), "..", "..", "..", "debug_final_prompt.txt")
        try:
            with open(prompt_dump_path, "w", encoding="utf-8") as f:
                f.write(f"=== FINAL PROMPT ({len(final_prompt)} chars) ===\n")
                f.write(f"UI Mode: {ui_mode} | User Role: {user_role}\n")
                f.write("=" * 80 + "\n\n")
                f.write(final_prompt)
            logger.info(f"Final prompt dumped to {os.path.abspath(prompt_dump_path)}")
        except Exception as e:
            logger.warning(f"Could not dump prompt: {e}")

        # Create instance with the resolved prompt
        instance = cls(
            client=client,
            tools=tools,
            workspace_manager=workspace_manager,
            message_queue=message_queue,
            logger_for_agent_logs=logger_for_agent_logs,
            context_manager=context_manager,
            user_role=user_role,
            mcp_wrapper=mcp_wrapper,
            banking_prompt=final_prompt,
            mcp_prompts_metadata=mcp_prompts_metadata,
            ui_mode=ui_mode,
            **kwargs
        )

        return instance
    
    @staticmethod
    def _apply_ui_mode_instructions(prompt: str, ui_mode: str, logger) -> str:
        """Apply UI mode specific instructions to the prompt."""
        try:
            # Try to import from ui_modes.py first (if it exists)
            try:
                from src.ii_agent.prompts.ui_modes import (
                    AGENTIC_UI_INSTRUCTIONS,
                    AG_UI_ENFORCEMENT,
                    TRADITIONAL_UI_INSTRUCTIONS
                )
                ui_modes_available = True
            except ImportError:
                # Fallback to system_prompt.py
                from src.ii_agent.prompts.system_prompt import (
                    AGENTIC_UI_INSTRUCTIONS,
                    AG_UI_ENFORCEMENT,
                    CHART_INSTRUCTIONS,
                    TRADITIONAL_CHART_INSTRUCTIONS
                )
                ui_modes_available = False
                TRADITIONAL_UI_INSTRUCTIONS = ""
            
            # Clean the prompt first - remove any existing UI instructions
            if AGENTIC_UI_INSTRUCTIONS and AGENTIC_UI_INSTRUCTIONS.strip():
                prompt = prompt.replace(AGENTIC_UI_INSTRUCTIONS, "")
            if AG_UI_ENFORCEMENT and AG_UI_ENFORCEMENT.strip():
                prompt = prompt.replace(AG_UI_ENFORCEMENT, "")
            
            if ui_mode == "agentic":
                # Only add agentic instructions if they exist and are not empty
                if AGENTIC_UI_INSTRUCTIONS and AGENTIC_UI_INSTRUCTIONS.strip():
                    prompt = prompt + "\n\n" + AGENTIC_UI_INSTRUCTIONS + "\n\n" + AG_UI_ENFORCEMENT
                    logger.info("Applied AGENTIC mode instructions")
                else:
                    logger.warning("Agentic instructions are empty, using traditional mode")
                    # Fall back to traditional
                    if ui_modes_available and TRADITIONAL_UI_INSTRUCTIONS:
                        prompt = prompt + "\n\n" + TRADITIONAL_UI_INSTRUCTIONS
                    else:
                        from src.ii_agent.prompts.system_prompt import CHART_INSTRUCTIONS, TRADITIONAL_CHART_INSTRUCTIONS
                        prompt = prompt + "\n\n" + CHART_INSTRUCTIONS + "\n\n" + TRADITIONAL_CHART_INSTRUCTIONS
                    logger.info("Applied traditional mode as fallback")
            else:  # traditional mode
                if ui_modes_available and TRADITIONAL_UI_INSTRUCTIONS:
                    prompt = prompt + "\n\n" + TRADITIONAL_UI_INSTRUCTIONS
                else:
                    from src.ii_agent.prompts.system_prompt import CHART_INSTRUCTIONS, TRADITIONAL_CHART_INSTRUCTIONS
                    prompt = prompt + "\n\n" + CHART_INSTRUCTIONS + "\n\n" + TRADITIONAL_CHART_INSTRUCTIONS
                logger.info("Applied TRADITIONAL mode instructions")
        
        except ImportError as e:
            logger.error(f"Could not import UI instructions: {e}")
            # Final fallback - just use the prompt as-is
            logger.warning("Using prompt without UI mode modifications")
        
        return prompt
    
    def __init__(
        self,
        client,
        tools,
        workspace_manager,
        message_queue,
        logger_for_agent_logs,
        context_manager,
        user_role: str = "customer",
        mcp_wrapper=None,
        banking_prompt: str = None,
        mcp_prompts_metadata: Dict[str, Any] = None,
        ui_mode: str = "traditional",
        **kwargs
    ):
        """
        Initialize with banking-specific system prompt.
        
        Note: Use the create() class method for async initialization with MCP prompts.
        """
        
        # Initialize banking logger FIRST
        self.banking_logger = get_logger("TCSBancsAgent")
        
        # Use provided prompt or generate default
        if not banking_prompt:
            llm_type = "ollama" if "ollama" in str(type(client)).lower() else "cloud"
            banking_prompt = get_banking_prompt(user_role, llm_type)
            banking_prompt = self._apply_ui_mode_instructions(banking_prompt, ui_mode, self.banking_logger)

        self.banking_logger.info(f"PROMPT SET - UI Mode: {ui_mode}, Length: {len(banking_prompt)}, "
                                 f"Has banking_context: {'<banking_context>' in banking_prompt}")

        # Initialize parent with banking prompt
        super().__init__(
            system_prompt=banking_prompt,
            client=client,
            tools=tools,
            workspace_manager=workspace_manager,
            message_queue=message_queue,
            logger_for_agent_logs=logger_for_agent_logs,
            context_manager=context_manager,
            **kwargs
        )
        
        # Store banking-specific attributes
        self.mcp_wrapper = mcp_wrapper
        self.user_role = user_role
        self.ui_mode = ui_mode
        self.mcp_prompts_metadata = mcp_prompts_metadata or {}
        self._mcp_enabled = bool(mcp_wrapper and mcp_prompts_metadata)
        
        # Log initialization details
        self.banking_logger.info(
            f"TCSBancsAgent initialized - "
            f"Role: {user_role}, "
            f"UI Mode: {ui_mode}, "
            f"MCP Enabled: {self._mcp_enabled}, "
            f"Available MCP Prompts: {list(self.mcp_prompts_metadata.keys())}"
        )
    
    async def get_contextual_prompt(self, context: str, **kwargs) -> Optional[str]:
        """
        Get appropriate MCP prompt based on context.
        
        Args:
            context: Context string to determine which prompt to use
            **kwargs: Additional arguments for the prompt
            
        Returns:
            Optional[str]: Prompt content or None if not available
        """
        if not self._mcp_enabled:
            self.banking_logger.debug("MCP prompts not enabled")
            return None
        
        # Determine which prompt to use based on context
        prompt_name = None
        
        if "error" in context.lower() or "failed" in context.lower():
            prompt_name = "banking_error_handling"
        elif "discover" in context.lower() or "find" in context.lower():
            prompt_name = "discover_banking_apis_by_domain"
        elif "example" in context.lower() or "request" in context.lower():
            prompt_name = "generate_banking_request"
        elif "explain" in context.lower():
            prompt_name = "explain_banking_endpoint"
        else:
            prompt_name = "banking_api_quick_start"
        
        # Check if prompt is available
        if prompt_name not in self.mcp_prompts_metadata:
            self.banking_logger.warning(f"MCP prompt '{prompt_name}' not available")
            return None
        
        try:
            # Get the prompt with arguments
            self.banking_logger.info(f"Fetching MCP prompt: {prompt_name}")
            prompt_data = await self.mcp_wrapper.get_prompt(prompt_name, kwargs)
            
            if 'messages' in prompt_data and prompt_data['messages']:
                return prompt_data['messages'][0]['content']
            else:
                self.banking_logger.warning(f"Invalid prompt data for '{prompt_name}'")
                return None
                
        except Exception as e:
            self.banking_logger.error(f"Failed to get MCP prompt '{prompt_name}': {e}")
            return None
    
    def run_agent(
        self,
        instruction: str,
        files: list[str] | None = None,
        resume: bool = False,
        orientation_instruction: str | None = None,
    ) -> str:
        """
        Override to add banking context logging and dynamic prompt loading.
        """
        self.banking_logger.info(f"Banking request: {instruction[:100]}...")
        self.banking_logger.info(f"UI Mode: {self.ui_mode}")
        
        # Optionally load contextual prompts for specific requests
        if self._mcp_enabled and "help" in instruction.lower():
            # This is synchronous, so we'd need to handle async differently
            # For now, just log that contextual prompts are available
            self.banking_logger.info(
                f"Contextual MCP prompts available: {list(self.mcp_prompts_metadata.keys())}"
            )
        
        # Call parent implementation
        result = super().run_agent(instruction, files, resume, orientation_instruction)
        
        self.banking_logger.info("Banking request completed")
        return result
    
    async def get_available_prompts(self) -> List[str]:
        """Get list of available MCP prompt names."""
        return list(self.mcp_prompts_metadata.keys())
    
    def is_mcp_enabled(self) -> bool:
        """Check if MCP prompts are enabled."""
        return self._mcp_enabled
    
    def get_ui_mode(self) -> str:
        """Get the current UI mode."""
        return self.ui_mode


# Convenience function for backward compatibility
def create_banking_agent(
    client,
    tools,
    workspace_manager,
    message_queue,
    logger_for_agent_logs,
    context_manager,
    user_role: str = "customer",
    mcp_wrapper=None,
    ui_mode: str = "traditional",
    **kwargs
) -> TCSBancsSpecialistAgent:
    """
    Create a banking agent synchronously (without MCP prompts).
    
    For MCP prompt support, use TCSBancsSpecialistAgent.create() instead.
    """
    return TCSBancsSpecialistAgent(
        client=client,
        tools=tools,
        workspace_manager=workspace_manager,
        message_queue=message_queue,
        logger_for_agent_logs=logger_for_agent_logs,
        context_manager=context_manager,
        user_role=user_role,
        mcp_wrapper=mcp_wrapper,
        ui_mode=ui_mode,
        **kwargs
    )
"""
Adapter to make Chutes client compatible with the proposal system's Ollama interface
"""
import json
from typing import Dict, Any, Optional
from src.ii_agent.llm.base import TextPrompt, TextResult


class ChutesLLMAdapter:
    """
    Adapter that makes a Chutes LLM client compatible with the Ollama interface
    expected by the proposal system.
    """
    
    def __init__(self, chutes_client):
        self.client = chutes_client
        self.model = chutes_client.model_name
    
    async def generate(
        self, 
        prompt: str, 
        temperature: float = 0.7,
        max_tokens: int = 2048,
        **kwargs
    ) -> str:
        """
        Generate a response using Chutes client.
        Adapts the Ollama interface to Chutes.
        """
        try:
            # Create messages in the format Chutes expects
            messages = [[TextPrompt(text=prompt)]]
            
            # Use Chutes client's generate method
            response_blocks, _ = self.client.generate(
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
                system_prompt=kwargs.get('system_prompt', 
                    "You are an AI assistant helping to analyze tasks and generate agent proposals. "
                    "Always respond with valid JSON when requested.")
            )
            
            # Extract text from response
            response_text = ""
            for block in response_blocks:
                if isinstance(block, TextResult):
                    response_text += block.text
            
            return response_text
            
        except Exception as e:
            raise Exception(f"Chutes generation failed: {e}")
    
    async def chat(
        self,
        messages: list,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Chat completion using Chutes client.
        """
        # Convert chat format to single prompt
        prompt = "\n".join([
            f"{msg['role']}: {msg['content']}" 
            for msg in messages
        ])
        
        response = await self.generate(
            prompt, 
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs
        )
        
        return {"content": response}
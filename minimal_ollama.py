#!/usr/bin/env python3
"""
Investigation script to test the exact failing request from ii-agent
"""
import json
import time
import httpx
import logging
from typing import List, Dict, Any

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class OllamaFailureInvestigator:
    def __init__(self, base_url: str = "http://localhost:11434", model: str = "llama3.1:8b"):
        self.base_url = base_url
        self.model = model
        self.client = httpx.Client(timeout=300)
        
    def test_exact_failing_request(self) -> bool:
        """Test the exact request that's failing in ii-agent"""
        logger.info("=== TEST: Exact Failing Request from ii-agent ===")
        
        # Exact payload from your logs
        payload = {
            "model": "llama3.1:8b",
            "messages": [
                {
                    "role": "system",
                    "content": "You are a helpful AI assistant. Be concise.\n\nAvailable tools:\n- return_control_to_user: Return control back to the user. Use this tool when you are done with the task or after asking quest...\n\nTo use a tool, respond with: ```json\n{\"tool_name\": \"name\", \"tool_input\": {...}}\n```"
                },
                {
                    "role": "user",
                    "content": "hi"
                }
            ],
            "stream": False,
            "options": {
                "temperature": 0.0,
                "num_predict": 200,
                "num_ctx": 4096,
                "num_thread": 8
            }
        }
        
        return self._make_request(payload, "exact_failing_request")
    
    def test_without_options(self) -> bool:
        """Test same request without options"""
        logger.info("\n=== TEST: Without Options ===")
        
        payload = {
            "model": "llama3.1:8b",
            "messages": [
                {
                    "role": "system",
                    "content": "You are a helpful AI assistant. Be concise.\n\nAvailable tools:\n- return_control_to_user: Return control back to the user. Use this tool when you are done with the task or after asking quest...\n\nTo use a tool, respond with: ```json\n{\"tool_name\": \"name\", \"tool_input\": {...}}\n```"
                },
                {
                    "role": "user",
                    "content": "hi"
                }
            ],
            "stream": False
        }
        
        return self._make_request(payload, "without_options")
    
    def test_minimal_options(self) -> bool:
        """Test with minimal options"""
        logger.info("\n=== TEST: Minimal Options ===")
        
        payload = {
            "model": "llama3.1:8b",
            "messages": [
                {
                    "role": "system",
                    "content": "You are a helpful AI assistant. Be concise.\n\nAvailable tools:\n- return_control_to_user: Return control back to the user. Use this tool when you are done with the task or after asking quest...\n\nTo use a tool, respond with: ```json\n{\"tool_name\": \"name\", \"tool_input\": {...}}\n```"
                },
                {
                    "role": "user",
                    "content": "hi"
                }
            ],
            "stream": False,
            "options": {
                "temperature": 0.0
            }
        }
        
        return self._make_request(payload, "minimal_options")
    
    def test_different_num_ctx(self) -> bool:
        """Test with different context sizes"""
        logger.info("\n=== TEST: Different Context Sizes ===")
        
        context_sizes = [2048, 4096, 8192]
        results = []
        
        for ctx_size in context_sizes:
            logger.info(f"\nTesting with num_ctx={ctx_size}")
            payload = {
                "model": "llama3.1:8b",
                "messages": [
                    {
                        "role": "system",
                        "content": "You are a helpful AI assistant. Be concise.\n\nAvailable tools:\n- return_control_to_user: Return control back to the user. Use this tool when you are done with the task or after asking quest...\n\nTo use a tool, respond with: ```json\n{\"tool_name\": \"name\", \"tool_input\": {...}}\n```"
                    },
                    {
                        "role": "user",
                        "content": "hi"
                    }
                ],
                "stream": False,
                "options": {
                    "temperature": 0.0,
                    "num_predict": 200,
                    "num_ctx": ctx_size
                }
            }
            
            success = self._make_request(payload, f"num_ctx_{ctx_size}")
            results.append((ctx_size, success))
            time.sleep(1)
        
        # Report results
        for ctx_size, success in results:
            status = "✓" if success else "✗"
            logger.info(f"{status} num_ctx={ctx_size}: {'Success' if success else 'Failed'}")
        
        return any(success for _, success in results)
    
    def test_without_tool_prompt(self) -> bool:
        """Test without the tool calling instructions"""
        logger.info("\n=== TEST: Without Tool Instructions ===")
        
        payload = {
            "model": "llama3.1:8b",
            "messages": [
                {
                    "role": "system",
                    "content": "You are a helpful AI assistant. Be concise."
                },
                {
                    "role": "user",
                    "content": "hi"
                }
            ],
            "stream": False,
            "options": {
                "temperature": 0.0,
                "num_predict": 200,
                "num_ctx": 4096,
                "num_thread": 8
            }
        }
        
        return self._make_request(payload, "without_tool_prompt")
    
    def test_gradual_system_prompt(self) -> bool:
        """Test with gradually increasing system prompt"""
        logger.info("\n=== TEST: Gradual System Prompt ===")
        
        base_prompt = "You are a helpful AI assistant. Be concise."
        tool_section = "\n\nAvailable tools:\n- return_control_to_user: Return control back to the user. Use this tool when you are done with the task or after asking quest..."
        json_section = "\n\nTo use a tool, respond with: ```json\n{\"tool_name\": \"name\", \"tool_input\": {...}}\n```"
        
        prompts = [
            ("Base only", base_prompt),
            ("Base + Tools", base_prompt + tool_section),
            ("Full prompt", base_prompt + tool_section + json_section)
        ]
        
        for name, prompt in prompts:
            logger.info(f"\nTesting: {name} (length: {len(prompt)})")
            
            payload = {
                "model": "llama3.1:8b",
                "messages": [
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": "hi"}
                ],
                "stream": False,
                "options": {
                    "temperature": 0.0,
                    "num_predict": 200,
                    "num_ctx": 4096,
                    "num_thread": 8
                }
            }
            
            if not self._make_request(payload, f"gradual_{name.replace(' ', '_')}"):
                logger.warning(f"Failed at: {name}")
                return False
            time.sleep(1)
        
        return True
    
    def test_with_timeout_variations(self) -> bool:
        """Test with different timeout values"""
        logger.info("\n=== TEST: Timeout Variations ===")
        
        timeouts = [10, 30, 60, 300]
        payload = {
            "model": "llama3.1:8b",
            "messages": [
                {
                    "role": "system",
                    "content": "You are a helpful AI assistant. Be concise.\n\nAvailable tools:\n- return_control_to_user: Return control back to the user. Use this tool when you are done with the task or after asking quest...\n\nTo use a tool, respond with: ```json\n{\"tool_name\": \"name\", \"tool_input\": {...}}\n```"
                },
                {
                    "role": "user",
                    "content": "hi"
                }
            ],
            "stream": False,
            "options": {
                "temperature": 0.0,
                "num_predict": 200,
                "num_ctx": 4096,
                "num_thread": 8
            }
        }
        
        for timeout in timeouts:
            logger.info(f"\nTesting with timeout={timeout}s")
            
            # Create client with specific timeout
            temp_client = httpx.Client(timeout=timeout)
            try:
                start_time = time.time()
                response = temp_client.post(f"{self.base_url}/api/chat", json=payload)
                elapsed = time.time() - start_time
                
                if response.status_code == 200:
                    logger.info(f"✓ Success with timeout={timeout}s (actual: {elapsed:.1f}s)")
                else:
                    logger.error(f"✗ Failed with timeout={timeout}s (status: {response.status_code})")
            except httpx.TimeoutException:
                elapsed = time.time() - start_time
                logger.error(f"✗ Timeout after {elapsed:.1f}s (limit was {timeout}s)")
            except Exception as e:
                logger.error(f"✗ Error with timeout={timeout}s: {e}")
            finally:
                temp_client.close()
            
            time.sleep(1)
        
        return True
    
    def _make_request(self, payload: Dict[str, Any], test_name: str) -> bool:
        """Make request and analyze response"""
        try:
            # Log request details
            logger.info(f"Sending request for: {test_name}")
            logger.debug(f"Payload: {json.dumps(payload, indent=2)}")
            
            # Make request
            start_time = time.time()
            response = self.client.post(f"{self.base_url}/api/chat", json=payload)
            elapsed = time.time() - start_time
            
            if response.status_code == 200:
                result = response.json()
                content = result.get('message', {}).get('content', '')
                
                # Log success details
                logger.info(f"✓ Success in {elapsed:.1f}s")
                logger.info(f"Response length: {len(content)} chars")
                logger.info(f"Response preview: {content[:100]}...")
                
                # Log token usage if available
                if 'prompt_eval_count' in result:
                    logger.info(f"Tokens - Input: {result.get('prompt_eval_count', 0)}, Output: {result.get('eval_count', 0)}")
                
                return True
                
            else:
                logger.error(f"✗ Failed with status {response.status_code} after {elapsed:.1f}s")
                error_text = response.text
                logger.error(f"Error response: {error_text[:500]}")
                
                # Try to parse error JSON
                try:
                    error_json = response.json()
                    logger.error(f"Error details: {json.dumps(error_json, indent=2)}")
                except:
                    pass
                
                # Analyze specific errors
                if response.status_code == 500:
                    if "exit status 2" in error_text:
                        logger.error("→ Llama runner crashed")
                    elif "out of memory" in error_text.lower():
                        logger.error("→ Out of memory")
                    elif "context length" in error_text.lower():
                        logger.error("→ Context length exceeded")
                
                return False
                
        except httpx.TimeoutException as e:
            elapsed = time.time() - start_time
            logger.error(f"✗ Timeout after {elapsed:.1f}s: {e}")
            return False
        except Exception as e:
            logger.error(f"✗ Exception: {type(e).__name__}: {e}")
            return False
    
    def check_ollama_status(self):
        """Check if Ollama is running and what models are available"""
        logger.info("\n=== Ollama Status Check ===")
        
        try:
            # Check if Ollama is running
            response = self.client.get(f"{self.base_url}/api/tags")
            if response.status_code == 200:
                logger.info("✓ Ollama is running")
                
                # List available models
                models = response.json().get('models', [])
                logger.info(f"Available models: {len(models)}")
                for model in models:
                    size_gb = model.get('size', 0) / (1024**3)
                    logger.info(f"  - {model['name']} ({size_gb:.1f} GB)")
                    
                # Check if our test model is available
                model_names = [m['name'] for m in models]
                if self.model in model_names:
                    logger.info(f"✓ Test model '{self.model}' is available")
                else:
                    logger.warning(f"✗ Test model '{self.model}' not found")
            else:
                logger.error(f"✗ Ollama returned status {response.status_code}")
                
        except Exception as e:
            logger.error(f"✗ Cannot connect to Ollama: {e}")
    
    def run_investigation(self):
        """Run the investigation"""
        logger.info("="*60)
        logger.info("OLLAMA FAILURE INVESTIGATION")
        logger.info(f"Model: {self.model}")
        logger.info(f"Base URL: {self.base_url}")
        logger.info("="*60)
        
        # First check Ollama status
        self.check_ollama_status()
        
        # Run tests
        tests = [
            ("Exact failing request", self.test_exact_failing_request),
            ("Without options", self.test_without_options),
            ("Minimal options", self.test_minimal_options),
            ("Without tool prompt", self.test_without_tool_prompt),
            ("Different context sizes", self.test_different_num_ctx),
            ("Gradual system prompt", self.test_gradual_system_prompt),
            ("Timeout variations", self.test_with_timeout_variations),
        ]
        
        results = []
        for name, test_func in tests:
            logger.info(f"\n{'='*40}")
            logger.info(f"Running: {name}")
            logger.info(f"{'='*40}")
            
            try:
                success = test_func()
                results.append((name, success))
                time.sleep(2)  # Give Ollama time to recover between tests
            except Exception as e:
                logger.error(f"Test crashed: {e}")
                results.append((name, False))
        
        # Summary
        logger.info("\n" + "="*60)
        logger.info("INVESTIGATION SUMMARY")
        logger.info("="*60)
        
        for name, success in results:
            status = "✓ PASS" if success else "✗ FAIL"
            logger.info(f"{status}: {name}")
        
        passed = sum(1 for _, success in results if success)
        failed = len(results) - passed
        logger.info(f"\nTotal: {passed} passed, {failed} failed")
        
        # Recommendations
        logger.info("\nRECOMMENDATIONS:")
        if results[0][1]:  # If exact request passed
            logger.info("- The exact request works in isolation - issue might be timeout in main code")
            logger.info("- Increase timeout in ollama.py and cli.py to 300 seconds")
        else:
            logger.info("- The request itself is failing - check Ollama logs with: journalctl -u ollama -f")
            logger.info("- Try reducing num_ctx or num_predict")
            logger.info("- Ensure model is fully loaded: ollama run llama3.1:8b")


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Investigate Ollama failure with exact ii-agent request")
    parser.add_argument("--model", default="llama3.1:8b", help="Model to test")
    parser.add_argument("--base-url", default="http://localhost:11434", help="Ollama base URL")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose logging")
    
    args = parser.parse_args()
    
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)
    
    investigator = OllamaFailureInvestigator(base_url=args.base_url, model=args.model)
    investigator.run_investigation()
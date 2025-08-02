"""
II-Agent Banking System - Main Server
Combines HTTP API and WebSocket endpoints in one server
"""
import asyncio
import json
import logging
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Dict, Any, List, Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

# Import your components
from src.ii_agent.core.agent import AgentContext, ThoughtStep
from src.ii_agent.utils.logging_config import setup_logging, get_logger
from src.ii_agent.agents.tcs_bancs_specialist_agent import TCSBancsSpecialistAgent
from wrappers.mcp_client_wrapper import MCPClientWrapper
from wrappers.ollama_wrapper import OllamaWrapper, OllamaConfig

# Setup logging
setup_logging(level=os.getenv("LOG_LEVEL", "INFO"))
logger = get_logger("main")

# Global state
active_sessions: Dict[str, Dict[str, Any]] = {}
websocket_connections: Dict[str, WebSocket] = {}
mcp_wrapper: Optional[MCPClientWrapper] = None
ollama_wrapper: Optional[OllamaWrapper] = None

class AgentRequest(BaseModel):
    goal: str
    session_id: Optional[str] = None
    customer_id: Optional[str] = None
    agent_type: str = "tcs_bancs"

class AgentResponse(BaseModel):
    session_id: str
    status: str
    result: Dict[str, Any]
    thought_trail: List[Dict[str, Any]]

@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI lifespan management."""
    # Startup
    logger.info("🚀 Starting II-Agent Banking System")
    
    global mcp_wrapper, ollama_wrapper
    
    try:
        # Initialize services
        mcp_wrapper = MCPClientWrapper()
        await mcp_wrapper.initialize()
        
        ollama_config = OllamaConfig()
        ollama_wrapper = OllamaWrapper(ollama_config)
        await ollama_wrapper.initialize()
        
        logger.info("✅ All services initialized")
        
    except Exception as e:
        logger.error(f"❌ Startup failed: {e}")
        raise
    
    yield
    
    # Shutdown
    logger.info("🔄 Shutting down...")
    try:
        if mcp_wrapper:
            await mcp_wrapper.close()
        if ollama_wrapper:
            await ollama_wrapper.close()
        logger.info("✅ Shutdown complete")
    except Exception as e:
        logger.error(f"❌ Shutdown error: {e}")

# Create FastAPI app
app = FastAPI(
    title="II-Agent Banking System",
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3001", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "services": {
            "mcp": mcp_wrapper is not None,
            "ollama": ollama_wrapper is not None
        }
    }

@app.post("/agent/execute")
async def execute_agent(request: AgentRequest):
    """Execute an agent."""
    session_id = request.session_id or str(uuid.uuid4())
    
    context = AgentContext(
        session_id=session_id,
        working_memory={"customer_id": request.customer_id} if request.customer_id else {}
    )
    
    # Create agent
    agent = TCSBancsSpecialistAgent(ollama_wrapper)
    await agent.initialize(context, mcp_wrapper, ollama_wrapper)
    
    # Store session
    active_sessions[session_id] = {
        "agent": agent,
        "context": context,
        "status": "running"
    }
    
    # Execute
    result = await agent.execute(request.goal)
    
    # Update session
    active_sessions[session_id]["status"] = "completed"
    active_sessions[session_id]["result"] = result
    
    # Notify WebSocket if connected
    if session_id in websocket_connections:
        await notify_websocket(session_id, {
            "type": "agent_completed",
            "result": result
        })
    
    return AgentResponse(
        session_id=session_id,
        status="completed",
        result=result,
        thought_trail=agent.get_thought_trail()
    )

@app.websocket("/ws/agent/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    """WebSocket endpoint for real-time communication."""
    await websocket.accept()
    websocket_connections[session_id] = websocket
    
    logger.info(f"🔌 WebSocket connected: {session_id}")
    
    try:
        # Send connection confirmation
        await websocket.send_text(json.dumps({
            "type": "connected",
            "session_id": session_id,
            "timestamp": datetime.now().isoformat()
        }))
        
        # Handle incoming messages
        while True:
            try:
                data = await asyncio.wait_for(websocket.receive_text(), timeout=30.0)
                message = json.loads(data)
                
                await handle_websocket_message(session_id, message, websocket)
                
            except asyncio.TimeoutError:
                # Send heartbeat
                await websocket.send_text(json.dumps({
                    "type": "heartbeat",
                    "timestamp": datetime.now().isoformat()
                }))
                
    except WebSocketDisconnect:
        logger.info(f"🔌 WebSocket disconnected: {session_id}")
    except Exception as e:
        logger.error(f"❌ WebSocket error: {e}")
    finally:
        websocket_connections.pop(session_id, None)

async def handle_websocket_message(session_id: str, message: Dict[str, Any], websocket: WebSocket):
    """Handle incoming WebSocket messages."""
    msg_type = message.get("type")
    
    if msg_type == "get_status":
        if session_id in active_sessions:
            session = active_sessions[session_id]
            await websocket.send_text(json.dumps({
                "type": "status_update",
                "session_id": session_id,
                "status": session["status"]
            }))
    
    elif msg_type == "get_thoughts":
        if session_id in active_sessions:
            agent = active_sessions[session_id].get("agent")
            if agent and hasattr(agent, "get_thought_trail"):
                await websocket.send_text(json.dumps({
                    "type": "thought_trail",
                    "thoughts": agent.get_thought_trail()
                }))

async def notify_websocket(session_id: str, message: Dict[str, Any]):
    """Send message to WebSocket if connected."""
    if session_id in websocket_connections:
        try:
            websocket = websocket_connections[session_id]
            await websocket.send_text(json.dumps(message))
        except Exception as e:
            logger.warning(f"Failed to send WebSocket message: {e}")

def main():
    """Main entry point."""
    host = os.getenv("II_AGENT_HOST", "0.0.0.0")
    port = int(os.getenv("II_AGENT_PORT", "9000"))
    
    logger.info(f"🚀 Starting II-Agent on {host}:{port}")
    
    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level="info"
    )

if __name__ == "__main__":
    main()
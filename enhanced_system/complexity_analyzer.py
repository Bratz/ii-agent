"""
Complexity Analyzer for II-Agent
Multi-layer complexity analysis using rule-based and LLM approaches
"""
import re
import json
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime
import asyncio

from pydantic import BaseModel
from wrappers.ollama_wrapper import OllamaWrapper
from src.ii_agent.utils.logging_config import get_logger

from enhanced_system.enhanced_agent_system import (
    WorkflowComplexity,
    ComplexityAnalysis
)


class ComplexityAnalyzer:
    """
    Multi-layer complexity analyzer that combines rule-based and LLM analysis
    to determine task complexity and required agent capabilities.
    """
    
    def __init__(self, ollama_wrapper: OllamaWrapper, config: Dict[str, Any]):
        self.ollama_wrapper = ollama_wrapper
        self.config = config.get("agent_proposals", {})
        self.logger = get_logger("ComplexityAnalyzer")
        
        # Initialize banking domain keywords and patterns
        self.banking_keywords = self._initialize_banking_keywords()
        self.complexity_patterns = self._initialize_complexity_patterns()
        
        # Complexity thresholds from config
        self.thresholds = self.config.get("complexity_thresholds", {
            "simple": 0.3,
            "complex": 0.7,
            "enterprise": 0.9
        })
        
        self.logger.info("Initialized complexity analyzer")
    
    def _initialize_banking_keywords(self) -> Dict[str, List[str]]:
        """Initialize banking domain keywords for rule-based analysis"""
        return {
            "simple_operations": [
                "balance", "check", "view", "list", "show", "display",
                "status", "inquiry", "query", "get", "retrieve"
            ],
            "moderate_operations": [
                "transfer", "payment", "send", "deposit", "withdraw",
                "transaction", "update", "modify", "change", "edit"
            ],
            "complex_operations": [
                "onboard", "kyc", "compliance", "audit", "reconcile",
                "integrate", "automate", "workflow", "process", "setup",
                "configure", "implement", "migrate", "analyze", "report"
            ],
            "enterprise_operations": [
                "enterprise", "multi-branch", "cross-border", "regulatory",
                "risk assessment", "fraud detection", "machine learning",
                "ai-powered", "predictive", "optimization", "strategy"
            ],
            "compliance_terms": [
                "aml", "anti-money laundering", "kyc", "know your customer",
                "pep", "sanctions", "regulatory", "compliance", "audit",
                "risk", "due diligence", "verification", "screening"
            ],
            "integration_terms": [
                "api", "integrate", "connect", "sync", "interface",
                "webhook", "real-time", "batch", "etl", "pipeline"
            ]
        }
    
    def _initialize_complexity_patterns(self) -> Dict[str, re.Pattern]:
        """Initialize regex patterns for complexity detection"""
        return {
            "multi_step": re.compile(
                r"(and then|after that|followed by|next|subsequently|finally|step \d+|first.*then)",
                re.IGNORECASE
            ),
            "conditional": re.compile(
                r"(if|when|unless|except|otherwise|depending on|based on|in case)",
                re.IGNORECASE
            ),
            "bulk_operation": re.compile(
                r"(multiple|batch|bulk|all|several|many|list of|group of|\d+ (?:accounts?|customers?|transactions?))",
                re.IGNORECASE
            ),
            "time_constraint": re.compile(
                r"(urgent|immediately|asap|within \d+|by end of|deadline|real-time|schedule)",
                re.IGNORECASE
            ),
            "cross_system": re.compile(
                r"(integrate|connect|sync|between systems|cross-platform|third-party|external)",
                re.IGNORECASE
            )
        }
    
    async def analyze(self, request: str, context: Optional[Dict[str, Any]] = None) -> ComplexityAnalysis:
        """
        Perform multi-layer complexity analysis on user request.
        
        Args:
            request: User's task or request
            context: Additional context (user role, history, etc.)
            
        Returns:
            ComplexityAnalysis with detailed assessment
        """
        self.logger.info(f"Starting complexity analysis for: {request[:100]}...")
        
        # Layer 1: Rule-based analysis
        rule_score, rule_factors = self._rule_based_analysis(request)
        self.logger.debug(f"Rule-based score: {rule_score:.2f}, factors: {rule_factors}")
        
        # Layer 2: LLM structural analysis
        structural_analysis = await self._llm_structural_analysis(request)
        self.logger.debug(f"Structural analysis: {structural_analysis}")
        
        # Layer 3: Domain expertise assessment
        domain_analysis = await self._llm_domain_analysis(request, context)
        self.logger.debug(f"Domain analysis: {domain_analysis}")
        
        # Synthesize results
        final_analysis = self._synthesize_complexity(
            rule_score, rule_factors, structural_analysis, domain_analysis
        )
        
        self.logger.info(
            f"Complexity analysis complete: {final_analysis.complexity_level.value} "
            f"(confidence: {final_analysis.confidence_score:.2f})"
        )
        
        return final_analysis
    
    def _rule_based_analysis(self, request: str) -> Tuple[float, Dict[str, Any]]:
        """
        Perform rule-based analysis using keywords and patterns.
        
        Returns:
            Tuple of (complexity_score, contributing_factors)
        """
        factors = {
            "keyword_matches": {},
            "pattern_matches": {},
            "request_length": len(request.split()),
            "sentence_count": len(request.split('.')),
        }
        
        score = 0.0
        request_lower = request.lower()
        
        # Check keyword categories
        for category, keywords in self.banking_keywords.items():
            matches = [kw for kw in keywords if kw in request_lower]
            if matches:
                factors["keyword_matches"][category] = matches
                
                # Assign scores based on category
                if category == "simple_operations":
                    score += 0.1 * len(matches)
                elif category == "moderate_operations":
                    score += 0.3 * len(matches)
                elif category == "complex_operations":
                    score += 0.5 * len(matches)
                elif category == "enterprise_operations":
                    score += 0.7 * len(matches)
                elif category in ["compliance_terms", "integration_terms"]:
                    score += 0.6 * len(matches)
        
        # Check complexity patterns
        for pattern_name, pattern in self.complexity_patterns.items():
            matches = pattern.findall(request)
            if matches:
                factors["pattern_matches"][pattern_name] = len(matches)
                score += 0.2 * len(matches)
        
        # Adjust for request length
        if factors["request_length"] > 50:
            score += 0.2
        if factors["sentence_count"] > 3:
            score += 0.1 * (factors["sentence_count"] - 3)
        
        # Normalize score
        score = min(score, 1.0)
        
        return score, factors
    
    async def _llm_structural_analysis(self, request: str) -> Dict[str, Any]:
        """
        Use LLM to analyze the structural complexity of the request.
        """
        prompt = f"""
        Analyze the structural complexity of this banking request.

        Request: "{request}"

        Evaluate:
        1. Number of distinct steps required
        2. Dependencies between steps
        3. Decision points or conditionals
        4. Data requirements
        5. System interactions needed

        You MUST respond with ONLY valid JSON in exactly this format:
        {{
            "estimated_steps": <number>,
            "has_dependencies": <true/false>,
            "decision_points": <number>,
            "data_sources_needed": <number>,
            "system_interactions": <number>,
            "requires_human_approval": <true/false>,
            "parallel_execution_possible": <true/false>,
            "summary": "<brief explanation>"
        }}

        Do not include any text before or after the JSON object.
        """
        
        try:
            response = await self.ollama_wrapper.generate(
                prompt,
                temperature=0.3,  # Lower temperature for more consistent analysis
                max_tokens=500
            )
            
            # Parse JSON response
            analysis = json.loads(response)
            
            # Validate and provide defaults
            return {
                "estimated_steps": analysis.get("estimated_steps", 1),
                "has_dependencies": analysis.get("has_dependencies", False),
                "decision_points": analysis.get("decision_points", 0),
                "data_sources_needed": analysis.get("data_sources_needed", 1),
                "system_interactions": analysis.get("system_interactions", 1),
                "requires_human_approval": analysis.get("requires_human_approval", False),
                "parallel_execution_possible": analysis.get("parallel_execution_possible", False),
                "summary": analysis.get("summary", "Basic task")
            }
            
        except Exception as e:
            self.logger.warning(f"LLM structural analysis failed: {e}")
            # Return conservative defaults
            return {
                "estimated_steps": 1,
                "has_dependencies": False,
                "decision_points": 0,
                "data_sources_needed": 1,
                "system_interactions": 1,
                "requires_human_approval": False,
                "parallel_execution_possible": False,
                "summary": "Unable to analyze structure"
            }
    
    async def _llm_domain_analysis(self, request: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Use LLM to assess domain expertise requirements.
        """
        user_role = context.get("user_role", "customer") if context else "customer"
        
        prompt = f"""
        Analyze the banking domain expertise required for this request:
        
        Request: "{request}"
        User Role: {user_role}
        
        Evaluate:
        1. Required banking domain knowledge level (1-10)
        2. Specific capabilities needed
        3. Regulatory/compliance considerations
        4. Risk factors
        5. Suggested tools from these categories:
           - Account Management
           - Transaction Processing
           - Compliance/KYC
           - Reporting/Analytics
           - Integration/API
        
        Respond in JSON format:
        {{
            "domain_expertise_level": <1-10>,
            "required_capabilities": ["capability1", "capability2", ...],
            "compliance_required": <true/false>,
            "risk_level": "<low/medium/high>",
            "suggested_tools": ["tool1", "tool2", ...],
            "special_considerations": ["consideration1", ...],
            "explanation": "<brief explanation>"
        }}
        """
        
        try:
            response = await self.ollama_wrapper.generate(
                prompt,
                temperature=0.3,
                max_tokens=600
            )
            
            # Parse JSON response
            analysis = json.loads(response)
            
            return {
                "domain_expertise_level": min(max(analysis.get("domain_expertise_level", 5), 1), 10),
                "required_capabilities": analysis.get("required_capabilities", ["basic_banking"]),
                "compliance_required": analysis.get("compliance_required", False),
                "risk_level": analysis.get("risk_level", "low"),
                "suggested_tools": analysis.get("suggested_tools", []),
                "special_considerations": analysis.get("special_considerations", []),
                "explanation": analysis.get("explanation", "Standard banking operation")
            }
            
        except Exception as e:
            self.logger.warning(f"LLM domain analysis failed: {e}")
            return {
                "domain_expertise_level": 5,
                "required_capabilities": ["basic_banking"],
                "compliance_required": False,
                "risk_level": "medium",
                "suggested_tools": [],
                "special_considerations": [],
                "explanation": "Unable to analyze domain requirements"
            }
    
    def _synthesize_complexity(
        self,
        rule_score: float,
        rule_factors: Dict[str, Any],
        structural_analysis: Dict[str, Any],
        domain_analysis: Dict[str, Any]
    ) -> ComplexityAnalysis:
        """
        Synthesize all analysis layers into final complexity assessment.
        """
        # Calculate composite score with weights
        weights = {
            "rule_based": 0.25,
            "structural": 0.35,
            "domain": 0.40
        }
        
        # Structural complexity score
        structural_score = (
            (structural_analysis["estimated_steps"] / 10) * 0.3 +
            (structural_analysis["decision_points"] / 5) * 0.2 +
            (structural_analysis["data_sources_needed"] / 5) * 0.2 +
            (structural_analysis["system_interactions"] / 5) * 0.2 +
            (0.1 if structural_analysis["requires_human_approval"] else 0)
        )
        structural_score = min(structural_score, 1.0)
        
        # Domain complexity score
        domain_score = (
            (domain_analysis["domain_expertise_level"] / 10) * 0.4 +
            (len(domain_analysis["required_capabilities"]) / 10) * 0.2 +
            (0.2 if domain_analysis["compliance_required"] else 0) +
            ({"low": 0, "medium": 0.1, "high": 0.2}.get(domain_analysis["risk_level"], 0.1))
        )
        domain_score = min(domain_score, 1.0)
        
        # Calculate final score
        final_score = (
            weights["rule_based"] * rule_score +
            weights["structural"] * structural_score +
            weights["domain"] * domain_score
        )
        
        # Determine complexity level
        if final_score < self.thresholds["simple"]:
            complexity_level = WorkflowComplexity.SIMPLE
        elif final_score < self.thresholds["complex"]:
            complexity_level = WorkflowComplexity.COMPLEX
        else:
            complexity_level = WorkflowComplexity.ENTERPRISE
        
        # Calculate confidence based on agreement between layers
        score_variance = self._calculate_variance([rule_score, structural_score, domain_score])
        confidence_score = max(0.5, 1.0 - score_variance)
        
        # Determine agents needed
        agents_needed = 1
        if complexity_level == WorkflowComplexity.COMPLEX:
            agents_needed = max(1, structural_analysis["estimated_steps"] // 3)
        elif complexity_level == WorkflowComplexity.ENTERPRISE:
            agents_needed = max(2, structural_analysis["estimated_steps"] // 2)
        
        # Build reasoning
        reasoning_parts = []
        
        if rule_factors["keyword_matches"]:
            keywords = []
            for category, matches in rule_factors["keyword_matches"].items():
                keywords.extend(matches[:3])  # Top 3 from each category
            reasoning_parts.append(f"Keywords detected: {', '.join(keywords)}")
        
        reasoning_parts.append(f"Estimated steps: {structural_analysis['estimated_steps']}")
        
        if structural_analysis["has_dependencies"]:
            reasoning_parts.append("Task has inter-step dependencies")
        
        if domain_analysis["compliance_required"]:
            reasoning_parts.append("Compliance checks required")
        
        reasoning_parts.append(f"Domain expertise needed: {domain_analysis['domain_expertise_level']}/10")
        
        reasoning = ". ".join(reasoning_parts)
        
        return ComplexityAnalysis(
            complexity_level=complexity_level,
            confidence_score=confidence_score,
            reasoning=reasoning,
            estimated_steps=structural_analysis["estimated_steps"],
            required_capabilities=domain_analysis["required_capabilities"],
            suggested_tools=domain_analysis["suggested_tools"],
            agents_needed=agents_needed
        )
    
    def _calculate_variance(self, scores: List[float]) -> float:
        """Calculate variance of scores to determine confidence"""
        if not scores:
            return 0.0
        
        mean = sum(scores) / len(scores)
        variance = sum((x - mean) ** 2 for x in scores) / len(scores)
        return min(variance, 0.5)  # Cap at 0.5 for confidence calculation


class QuickComplexityCheck:
    """
    Quick complexity check for real-time response.
    Used when full analysis would add too much latency.
    """
    
    def __init__(self):
        self.simple_patterns = re.compile(
            r"^(check|show|display|view|list|get)\s+(balance|account|transaction|status)",
            re.IGNORECASE
        )
        self.complex_indicators = [
            "onboard", "kyc", "compliance", "integrate", "automate",
            "multiple", "batch", "workflow", "setup", "configure"
        ]
    
    def is_simple(self, request: str) -> bool:
        """Quick check if request is simple"""
        # Check if matches simple pattern
        if self.simple_patterns.match(request.strip()):
            return True
        
        # Check for complex indicators
        request_lower = request.lower()
        for indicator in self.complex_indicators:
            if indicator in request_lower:
                return False
        
        # Check length
        if len(request.split()) > 20:
            return False
        
        return True
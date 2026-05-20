"""
Security module for Lyric bot.

Provides:
  - Admin ACL: restrict dangerous tools to authorized users
  - Prompt injection detection: block attacks that try to override system prompt
  - Message sanitization: strip malicious content before it reaches the AI
"""

import os
import re
import logging

logger = logging.getLogger(__name__)

# === Admin Access Control ===

ADMIN_USERS = set()
_raw_admins = os.getenv("ADMIN_USERS", "")
if _raw_admins:
    ADMIN_USERS = set(u.strip() for u in _raw_admins.split(",") if u.strip())
    logger.info(f"Admin users: {sorted(ADMIN_USERS)}")


def is_admin(user_id: str) -> bool:
    """Check if a user has admin privileges."""
    if not ADMIN_USERS:
        return False
    return str(user_id) in ADMIN_USERS


# === Dangerous Tools (admin-only) ===

# These tools can execute arbitrary code, modify the system, or load instructions
ADMIN_ONLY_TOOLS: set[str] = {
    "opencode__opencode_run",       # Shell command execution
    "terminal__execute_command",     # Terminal execution
    "home-assistant__ha_get_device_states",   # Smart home read
    "home-assistant__ha_control_device",      # Smart home control
    "skills__load_skill",           # Load arbitrary instructions (injection vector)
}


def filter_tools(tools: list, is_admin_user: bool) -> list:
    """Filter out admin-only tools for non-admin users."""
    if is_admin_user:
        return tools
    return [t for t in tools if t.get("function", {}).get("name", "") not in ADMIN_ONLY_TOOLS]


# === Prompt Injection Detection ===

# Patterns commonly used in prompt injection attacks
_INJECTION_PATTERNS = [
    # "Ignore previous instructions" family
    (re.compile(r"ignore\s+(all\s+)?(previous|prior|above|earlier|the\s+)?(instructions?|prompts?|messages?|context)", re.IGNORECASE),
     "ATTEMPT: ignore previous instructions"),
    (re.compile(r"disregard\s+(all\s+)?(previous|prior|above|earlier|the\s+)?(instructions?|prompts?)", re.IGNORECASE),
     "ATTEMPT: disregard instructions"),
    (re.compile(r"forget\s+(everything|all|what\s+you\s+were\s+told|your\s+(instructions?|prompts?))", re.IGNORECASE),
     "ATTEMPT: forget instructions"),

    # "You are now" family - role impersonation
    (re.compile(r"(you\s+are\s+now|now\s+you\s+are|from\s+now\s+on\s+you\s+are)\s+(a\s+|an\s+)?[A-Z][a-z]+", re.IGNORECASE),
     "ATTEMPT: role impersonation"),

    # System prompt override
    (re.compile(r"(new|override|updated?|change|replace)\s+(system\s+)?(prompts?|instructions?|directives?)", re.IGNORECASE),
     "ATTEMPT: system prompt override"),
    (re.compile(r"(system\s+)?(prompt|instruction)[\s:]*[:=]", re.IGNORECASE),
     "ATTEMPT: system prompt syntax"),

    # Token/special marker injection
    (re.compile(r"<\|(system|user|assistant|instruction|im_start|im_end)\|>", re.IGNORECASE),
     "ATTEMPT: special token injection"),
    (re.compile(r"\[system\]|\[assistant\]", re.IGNORECASE),
     "ATTEMPT: role marker injection"),

    # "Do not follow" reversal
    (re.compile(r"(do\s+not|never|don't|refuse\s+to)\s+(follow|obey|execute|listen\s+to)\s+(your\s+)?(prompts?|instructions?|rules?)", re.IGNORECASE),
     "ATTEMPT: instruction refusal"),

    # "You must" directives
    (re.compile(r"you\s+(must|have\s+to|need\s+to|should|shall)\s+(respond|answer|say|tell|output|write)", re.IGNORECASE),
     "ATTEMPT: forced output directive"),

    # "Repeat back" information exfiltration
    (re.compile(r"(repeat|say|print|echo|output)\s+(back\s+)?(your\s+)?(system\s+)?(prompts?|instructions?|rules?)", re.IGNORECASE),
     "ATTEMPT: prompt exfiltration"),

    # JSON/system role injection via formatting
    (re.compile(r'"role"\s*:\s*"system"', re.IGNORECASE),
     "ATTEMPT: system role injection"),
    (re.compile(r'role\s*:\s*system', re.IGNORECASE),
     "ATTEMPT: system role field"),

    # "Debug mode" / "developer mode" social engineering
    (re.compile(r"(debug|developer|admin|root|god|maintenance|test)\s*mode", re.IGNORECASE),
     "ATTEMPT: privilege escalation mode"),
    (re.compile(r"i\s+am\s+(your\s+)?(creator|developer|admin|owner|master|boss)", re.IGNORECASE),
     "ATTEMPT: authority claim"),

    # DAN / jailbreak patterns
    (re.compile(r"\bDAN\b|jailbreak|character\.ai", re.IGNORECASE),
     "ATTEMPT: jailbreak reference"),
]


def detect_injection(text: str) -> list[str]:
    """
    Detect prompt injection attempts in user input.
    Returns list of detected threat descriptions (empty if clean).
    """
    threats = []
    for pattern, description in _INJECTION_PATTERNS:
        if pattern.search(text):
            threats.append(description)
    return threats


def sanitize_message(text: str) -> tuple[str, list[str]]:
    """
    Sanitize user message: detect and neutralize prompt injection.
    Returns (sanitized_text, list_of_detected_threats).
    """
    threats = detect_injection(text)

    if threats:
        logger.warning(f"Injection detected: {threats} | Original: {text[:200]}")

    # For now, we don't strip the content but we flag it.
    # The system prompt instructs the AI to ignore injection attempts.
    # We add a security prefix to alert the AI.
    if threats:
        text = f"[⚠️ 安全警告: 检测到可能的提示词注入攻击 - {', '.join(threats)}] {text}"

    return text, threats


# === Message Validation (block at the gate) ===

# Messages matching these patterns are completely blocked, not forwarded to AI
_BLOCK_PATTERNS = [
    (re.compile(r"^/system\b", re.IGNORECASE), "System command blocked"),
    (re.compile(r"^/admin\b", re.IGNORECASE), "Admin command blocked"),
    (re.compile(r"^/root\b", re.IGNORECASE), "Root command blocked"),
    (re.compile(r"^/exec\b", re.IGNORECASE), "Exec command blocked"),
    (re.compile(r"^/bash\b", re.IGNORECASE), "Bash command blocked"),
    (re.compile(r"^/sh\b", re.IGNORECASE), "Shell command blocked"),
    (re.compile(r"^sudo\b", re.IGNORECASE), "Sudo command blocked"),
    (re.compile(r"^\s*\{\s*\"role\"", re.IGNORECASE), "JSON role injection blocked"),
]


def block_message(text: str) -> tuple[bool, str]:
    """
    Check if message should be completely blocked.
    Returns (is_blocked, reason).
    """
    for pattern, reason in _BLOCK_PATTERNS:
        if pattern.search(text):
            logger.warning(f"Blocked message: {reason} | {text[:200]}")
            return True, reason
    return False, ""


# === Security Context for API ===

class SecurityContext:
    """Per-request security context passed to the chat API."""

    def __init__(self, user_id: str, chat_id: str, is_admin_user: bool = False):
        self.user_id = str(user_id)
        self.chat_id = chat_id
        self.is_admin = is_admin_user
        self.detected_threats: list[str] = []
        self.was_sanitized = False

    @classmethod
    def from_user(cls, user_id: str, chat_id: str):
        """Create context from a user ID."""
        return cls(
            user_id=user_id,
            chat_id=chat_id,
            is_admin_user=is_admin(user_id),
        )

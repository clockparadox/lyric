"""
Security module for Lyric bot.

Provides:
  - Admin ACL: restrict dangerous tools to authorized users
  - Prompt injection detection: delegates to models.blocker.PromptBlocker
  - Message sanitization: flags/neutralizes malicious content before it reaches the AI

The actual detection engine lives in models/blocker/ — BERT model when available,
regex patterns as fallback.
"""

import os
import logging

from models.blocker import get_blocker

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

ADMIN_ONLY_TOOLS: set[str] = {
    "opencode__opencode_run",
    "terminal__execute_command",
    "home-assistant__ha_get_device_states",
    "home-assistant__ha_control_device",
    "skills__load_skill",
}


def filter_tools(tools: list, is_admin_user: bool) -> list:
    """Filter out admin-only tools for non-admin users."""
    if is_admin_user:
        return tools
    return [t for t in tools if t.get("function", {}).get("name", "") not in ADMIN_ONLY_TOOLS]


# === Prompt Injection Detection ===
# Delegates to models.blocker.PromptBlocker

def detect_injection(text: str) -> list[str]:
    """Detect prompt injection attempts. Returns list of threat descriptions."""
    return get_blocker().get_threats(text)


def sanitize_message(text: str) -> tuple[str, list[str]]:
    """Sanitize user message. Returns (sanitized_text, threats_list)."""
    return get_blocker().sanitize(text)


def block_message(text: str) -> tuple[bool, str]:
    """Check if message should be hard-blocked. Returns (is_blocked, reason)."""
    return get_blocker().should_block(text)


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

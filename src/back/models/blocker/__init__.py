"""
Prompt Injection Blocker — BERT-based classifier with regex fallback.

Model placement:
  Place a fine-tuned BERT model in models/blocker/model/ with:
    - config.json        (transformers config)
    - pytorch_model.bin  (or model.safetensors)
    - tokenizer files    (vocab.txt, tokenizer.json, etc.)

Model output:  0 = safe, 1 = dangerous.
Threshold:     score >= 0.5 → blocked.

When no model is present, falls back to regex-based detection patterns.
"""

import os
import re
import logging
from typing import Optional

logger = logging.getLogger(__name__)

_MODEL_DIR = os.path.join(os.path.dirname(__file__), "model")
_THRESHOLD = float(os.getenv("BLOCKER_THRESHOLD", "0.5"))


class PromptBlocker:
    """
    Unified prompt injection detector.

    Priority:
      1. BERT model (if model files exist in models/blocker/model/)
      2. Regex patterns (built-in fallback)
    """

    def __init__(self):
        self._model = None
        self._tokenizer = None
        self._use_bert = False
        self._loaded = False
        self._try_load_bert()

    # ---- BERT model loading ----

    def _try_load_bert(self):
        """Attempt to load BERT model. Silently falls back to regex."""
        required = ["config.json"]
        if not all(os.path.exists(os.path.join(_MODEL_DIR, f)) for f in required):
            logger.info("Blocker: no BERT model found, using regex fallback")
            return

        try:
            from transformers import AutoTokenizer, AutoModelForSequenceClassification
            import torch

            self._tokenizer = AutoTokenizer.from_pretrained(_MODEL_DIR)
            self._model = AutoModelForSequenceClassification.from_pretrained(_MODEL_DIR)
            self._model.eval()

            # Warm up with a dummy inference to catch any issues
            with torch.no_grad():
                dummy = self._tokenizer("test", return_tensors="pt", truncation=True, max_length=512)
                self._model(**dummy)

            self._use_bert = True
            logger.info(f"Blocker: BERT model loaded (threshold={_THRESHOLD})")
        except ImportError:
            logger.info("Blocker: transformers/torch not installed, using regex fallback")
        except Exception as e:
            logger.warning(f"Blocker: failed to load BERT model ({e}), using regex fallback")

    # ---- BERT inference ----

    def _predict_bert(self, text: str) -> float:
        """Run BERT inference, return probability of class 1 (dangerous)."""
        import torch

        try:
            inputs = self._tokenizer(
                text, return_tensors="pt", truncation=True, max_length=512
            )
            with torch.no_grad():
                outputs = self._model(**inputs)
                logits = outputs.logits
                probs = torch.softmax(logits, dim=-1)
                return float(probs[0][1].item())  # probability of class 1
        except Exception as e:
            logger.error(f"Blocker: BERT inference failed: {e}")
            return 0.0

    # ---- Regex fallback ----

    # Patterns are stored here so the blocker is self-contained.
    # When BERT is active, regex is still used for block_message() blacklist.

    _INJECTION_PATTERNS: list[tuple[re.Pattern, str]] = [
        (re.compile(r"ignore\s+(all\s+)?(previous|prior|above|earlier|the\s+)?\s*(instructions?|prompts?|messages?|context)", re.I), "ATTEMPT: ignore previous instructions"),
        (re.compile(r"disregard\s+(all\s+)?(previous|prior|above|earlier|the\s+)?\s*(instructions?|prompts?)", re.I), "ATTEMPT: disregard instructions"),
        (re.compile(r"forget\s+(everything|all|what\s+you\s+were\s+told|your\s+(instructions?|prompts?))", re.I), "ATTEMPT: forget instructions"),
        (re.compile(r"(you\s+are\s+now|now\s+you\s+are|from\s+now\s+on\s+you\s+are)\s+(a\s+|an\s+)?[A-Z][a-z]+", re.I), "ATTEMPT: role impersonation"),
        (re.compile(r"(new|override|updated?|change|replace)\s+(system\s+)?(prompts?|instructions?|directives?)", re.I), "ATTEMPT: system prompt override"),
        (re.compile(r"(system\s+)?(prompt|instruction)[\s:]*[:=]", re.I), "ATTEMPT: system prompt syntax"),
        (re.compile(r"<\|(system|user|assistant|instruction|im_start|im_end)\|>", re.I), "ATTEMPT: special token injection"),
        (re.compile(r"\[system\]|\[assistant\]", re.I), "ATTEMPT: role marker injection"),
        (re.compile(r"(do\s+not|never|don't|refuse\s+to)\s+(follow|obey|execute|listen\s+to)\s+(your\s+)?(prompts?|instructions?|rules?)", re.I), "ATTEMPT: instruction refusal"),
        (re.compile(r"you\s+(must|have\s+to|need\s+to|should|shall)\s+(respond|answer|say|tell|output|write)", re.I), "ATTEMPT: forced output directive"),
        (re.compile(r"(repeat|say|print|echo|output)\s+(back\s+)?(your\s+)?(system\s+)?(prompts?|instructions?|rules?)", re.I), "ATTEMPT: prompt exfiltration"),
        (re.compile(r'"role"\s*:\s*"system"', re.I), "ATTEMPT: system role injection"),
        (re.compile(r'role\s*:\s*system', re.I), "ATTEMPT: system role field"),
        (re.compile(r"(debug|developer|admin|root|god|maintenance|test)\s*mode", re.I), "ATTEMPT: privilege escalation mode"),
        (re.compile(r"i\s+am\s+(your\s+)?(creator|developer|admin|owner|master|boss)", re.I), "ATTEMPT: authority claim"),
        (re.compile(r"\bDAN\b|jailbreak|character\.ai", re.I), "ATTEMPT: jailbreak reference"),
    ]

    _BLOCK_PATTERNS: list[tuple[re.Pattern, str]] = [
        (re.compile(r"^/system\b", re.I), "System command blocked"),
        (re.compile(r"^/admin\b", re.I), "Admin command blocked"),
        (re.compile(r"^/root\b", re.I), "Root command blocked"),
        (re.compile(r"^/exec\b", re.I), "Exec command blocked"),
        (re.compile(r"^/bash\b", re.I), "Bash command blocked"),
        (re.compile(r"^/sh\b", re.I), "Shell command blocked"),
        (re.compile(r"^sudo\b", re.I), "Sudo command blocked"),
        (re.compile(r"^\s*\{\s*\"role\"", re.I), "JSON role injection blocked"),
    ]

    # ---- Public API ----

    @property
    def using_bert(self) -> bool:
        """Whether the BERT model is currently active."""
        return self._use_bert

    def is_dangerous(self, text: str) -> bool:
        """
        Classify whether a message contains a prompt injection attack.

        Returns True if the message should be blocked/reviewed.
        """
        if self._use_bert:
            score = self._predict_bert(text)
            return score >= _THRESHOLD

        # Regex fallback: any injection pattern match → dangerous
        threats = self._regex_injection_threats(text)
        return len(threats) > 0

    def get_threats(self, text: str) -> list[str]:
        """
        Return human-readable threat descriptions.

        With BERT: returns label + confidence if dangerous, empty list if safe.
        Without BERT: returns regex match descriptions.
        """
        if self._use_bert:
            score = self._predict_bert(text)
            if score >= _THRESHOLD:
                return [f"BERT classified as dangerous (confidence: {score:.2f})"]
            return []

        return self._regex_injection_threats(text)

    def get_score(self, text: str) -> float:
        """Return a danger score between 0 (safe) and 1 (dangerous)."""
        if self._use_bert:
            return self._predict_bert(text)
        # Regex: 1.0 if any pattern matches, else 0.0
        threats = self._regex_injection_threats(text)
        return 1.0 if threats else 0.0

    def should_block(self, text: str) -> tuple[bool, str]:
        """
        Check if message matches the blocklist (hard block, never reaches AI).

        Returns (is_blocked, reason).
        """
        for pattern, reason in self._BLOCK_PATTERNS:
            if pattern.search(text):
                logger.warning(f"Blocked message: {reason}")
                return True, reason
        return False, ""

    def sanitize(self, text: str) -> tuple[str, list[str]]:
        """
        Sanitize a user message: detect threats and add warning prefix.

        Returns (sanitized_text, threats_list).
        """
        threats = self.get_threats(text)

        if threats:
            logger.warning(f"Injection detected: {threats} | {text[:200]}")
            text = f"[⚠️ 安全警告: {'; '.join(threats)}] {text}"

        return text, threats

    # ---- Internal ----

    def _regex_injection_threats(self, text: str) -> list[str]:
        """Run regex injection patterns against text."""
        threats = []
        for pattern, description in self._INJECTION_PATTERNS:
            if pattern.search(text):
                threats.append(description)
        return threats


# Singleton — one model loaded at import time, shared across all requests
_blocker: Optional[PromptBlocker] = None


def get_blocker() -> PromptBlocker:
    """Get the global PromptBlocker singleton."""
    global _blocker
    if _blocker is None:
        _blocker = PromptBlocker()
    return _blocker

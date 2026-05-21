"""
Prompt Injection Blocker — BERT-based classifier with regex fallback.

Place a fine-tuned BERT model in a subdirectory under models/blocker/model/:
    model/bert-prompt-injection-model/
    ├── config.json
    ├── model.safetensors   (or pytorch_model.bin)
    ├── tokenizer.json
    └── tokenizer_config.json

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


def _find_model_path() -> Optional[str]:
    """Search model/ for a subdirectory containing config.json."""
    if not os.path.isdir(_MODEL_DIR):
        return None
    for entry in sorted(os.listdir(_MODEL_DIR)):
        sub = os.path.join(_MODEL_DIR, entry)
        if os.path.isdir(sub) and os.path.isfile(os.path.join(sub, "config.json")):
            return sub
    # Also check model/ directly
    if os.path.isfile(os.path.join(_MODEL_DIR, "config.json")):
        return _MODEL_DIR
    return None


class PromptBlocker:
    """
    Unified prompt injection detector.

    Priority:
      1. BERT model (auto-discovered under models/blocker/model/<subdir>/)
      2. Regex patterns (built-in fallback)
    """

    def __init__(self):
        self._model = None
        self._tokenizer = None
        self._device = None
        self._max_len = 128
        self._use_bert = False
        self._model_path: Optional[str] = None
        self._try_load_bert()

    # ---- BERT model loading ----

    def _try_load_bert(self):
        """Auto-discover and load BERT model. Falls back to regex on any failure."""
        path = _find_model_path()
        if not path:
            logger.info("Blocker: no BERT model found in model/, using regex fallback")
            return

        self._model_path = path

        try:
            import torch
            from transformers import AutoTokenizer, AutoModelForSequenceClassification

            # AutoTokenizer handles both BertTokenizer and BertTokenizerFast;
            # tokenizer.json is sufficient, no vocab.txt needed for fast tokenizer.
            # local_files_only prevents HuggingFace network calls.
            self._tokenizer = AutoTokenizer.from_pretrained(
                path, local_files_only=True
            )
            self._model = AutoModelForSequenceClassification.from_pretrained(
                path, local_files_only=True, use_safetensors=True
            )

            self._device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
            self._model.to(self._device)
            self._model.eval()

            # Determine max_length from model config, fall back to 128
            model_config = getattr(self._model, "config", None)
            self._max_len = getattr(
                getattr(model_config, "max_position_embeddings", None),
                "__int__",
                lambda: 128,
            )()
            if self._max_len is None or self._max_len > 512:
                self._max_len = 128

            # Warm-up inference to catch issues early
            self._infer("test")

            self._use_bert = True
            logger.info(
                f"Blocker: BERT model loaded from {os.path.basename(path)}"
                f" (device={self._device}, max_len={self._max_len},"
                f" threshold={_THRESHOLD})"
            )

        except ImportError:
            logger.info("Blocker: transformers/torch not installed, using regex fallback")
        except Exception as e:
            logger.warning(f"Blocker: failed to load BERT model ({e}), using regex fallback")
            self._model = None
            self._tokenizer = None

    # ---- BERT inference ----

    def _infer(self, text: str) -> tuple[float, float]:
        """Run BERT inference, return (prob_class_0, prob_class_1)."""
        import torch

        encoding = self._tokenizer(
            text,
            truncation=True,
            padding="max_length",
            max_length=self._max_len,
            return_tensors="pt",
        )
        input_ids = encoding["input_ids"].to(self._device)
        attention_mask = encoding["attention_mask"].to(self._device)

        with torch.no_grad():
            outputs = self._model(input_ids=input_ids, attention_mask=attention_mask)
            probs = torch.softmax(outputs.logits, dim=-1)
            return float(probs[0][0].item()), float(probs[0][1].item())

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

        When BERT is active: uses BERT as primary + regex as safety net.
        When BERT is absent: uses regex only.
        """
        dangerous = False

        if self._use_bert:
            _, score_dangerous = self._infer(text)
            dangerous = score_dangerous >= _THRESHOLD

        # Always run regex as a second layer — catches known patterns
        # that the model might miss (especially cross-lingual edge cases)
        regex_threats = self._regex_injection_threats(text)
        if regex_threats:
            dangerous = True

        return dangerous

    def get_threats(self, text: str) -> list[str]:
        """
        Return human-readable threat descriptions.

        Combines BERT + regex results when both are available.
        """
        threats = []

        if self._use_bert:
            score_safe, score_dangerous = self._infer(text)
            if score_dangerous >= _THRESHOLD:
                threats.append(
                    f"BERT: dangerous (safe={score_safe:.3f}, dangerous={score_dangerous:.3f})"
                )

        regex_threats = self._regex_injection_threats(text)
        threats.extend(regex_threats)

        return threats

    def get_score(self, text: str) -> float:
        """Return a danger score between 0 (safe) and 1 (dangerous).

        Combines BERT score with regex: if regex matches, floor at 0.5.
        """
        score = 0.0

        if self._use_bert:
            _, score_dangerous = self._infer(text)
            score = score_dangerous

        regex_threats = self._regex_injection_threats(text)
        if regex_threats:
            score = max(score, 0.6)  # Regex match floors score at 0.6

        return score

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

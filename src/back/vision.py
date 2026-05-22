"""
Vision module for image understanding.

MODEL_VISION env var:
  "true" → use API vision mode (passes base64 images to DECIDER model)
  any other value or unset → use local Qwen2-VL-2B model

Local model (~4GB fp16, fits on 8GB GPU alongside DeBERTa blocker):
  Qwen/Qwen2-VL-2B-Instruct
  Download: see project README
"""

import os
import logging
import base64
from io import BytesIO
from typing import Optional

logger = logging.getLogger(__name__)

MODEL_VISION = os.getenv("MODEL_VISION", "").lower()
USE_API_VISION = MODEL_VISION == "true"
VISION_MODEL_NAME = os.getenv("VISION_MODEL_NAME", "Qwen/Qwen3-VL-4B-Instruct")
VISION_MAX_TOKENS = int(os.getenv("VISION_MAX_TOKENS", "256"))
VISION_4BIT = os.getenv("VISION_LOAD_IN_4BIT", "true").lower() != "false"

_vision_model = None
_vision_processor = None


def _load_vision_model():
    """Lazy-load the local vision model on first use."""
    global _vision_model, _vision_processor
    if _vision_model is not None:
        return

    try:
        import torch
        from transformers import Qwen3VLForConditionalGeneration, AutoProcessor
    except ImportError:
        logger.warning("transformers/torch not installed, vision model unavailable")
        return

    try:
        model_path = VISION_MODEL_NAME
        # Resolve HF cache path for modelscope downloads
        cache_dir = os.path.expanduser(
            f"~/.cache/huggingface/hub/models--{model_path.replace('/', '--')}"
        )
        if os.path.isdir(cache_dir) and os.path.isfile(os.path.join(cache_dir, "config.json")):
            model_path = cache_dir

        logger.info(f"Loading vision model: {model_path} ...")
        model_kwargs = {"torch_dtype": torch.float16, "device_map": "auto"}
        if VISION_4BIT:
            from transformers import BitsAndBytesConfig
            model_kwargs["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_compute_dtype=torch.float16,
            )
        _vision_model = Qwen3VLForConditionalGeneration.from_pretrained(
            model_path, **model_kwargs
        )
        _vision_processor = AutoProcessor.from_pretrained(model_path)
        logger.info(f"Vision model loaded on {_vision_model.device}")
    except Exception as e:
        logger.warning(f"Failed to load vision model: {e}")
        _vision_model = None
        _vision_processor = None


def describe_image(image_bytes: bytes, prompt: str = "") -> Optional[str]:
    """
    Describe an image.
    - API mode (MODEL_VISION=true): returns base64 data URL for API processing
    - Local mode: runs Qwen2-VL and returns "[图片内容: ...]"
    """
    if not image_bytes:
        return None

    if USE_API_VISION:
        b64 = base64.b64encode(image_bytes).decode()
        # Detect MIME type from bytes
        mime = "image/jpeg"
        if image_bytes[:4] == b"\x89PNG":
            mime = "image/png"
        elif image_bytes[:6] in (b"GIF87a", b"GIF89a"):
            mime = "image/gif"
        return f"data:{mime};base64,{b64}"

    # Local vision model
    try:
        _load_vision_model()
        if _vision_model is None or _vision_processor is None:
            return None

        from PIL import Image

        image = Image.open(BytesIO(image_bytes)).convert("RGB")

        text_prompt = prompt or "请用中文简要描述这张图片的内容，包括图中的文字、人物、物体、场景等关键信息。如果图中有人物，描述外貌和动作；如果有文字，把文字内容说出来。"

        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": image},
                    {"type": "text", "text": text_prompt},
                ],
            }
        ]

        text = _vision_processor.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )

        import torch

        inputs = _vision_processor(
            text=[text], images=[image], return_tensors="pt"
        ).to(_vision_model.device)

        with torch.no_grad():
            generated_ids = _vision_model.generate(
                **inputs, max_new_tokens=VISION_MAX_TOKENS
            )

        generated_ids_trimmed = [
            out_ids[len(in_ids) :]
            for in_ids, out_ids in zip(inputs.input_ids, generated_ids)
        ]
        output = _vision_processor.batch_decode(
            generated_ids_trimmed, skip_special_tokens=True
        )[0]

        # Free GPU memory — vision model stays loaded for next use
        del inputs, generated_ids, generated_ids_trimmed
        torch.cuda.empty_cache()

        logger.info(f"Vision: {output[:200]}")
        return f"[图片内容: {output.strip()}]"

    except Exception as e:
        logger.warning(f"Vision model inference failed: {e}")
        return None

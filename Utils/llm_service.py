"""Lazy OpenAI-compatible LLM & Vision service plus lightweight signed auth tokens."""

import base64
import hashlib
import hmac
import json
import re
import time
from typing import Any, Optional

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from Utils.config import settings


class LLMNotConfiguredError(RuntimeError):
    """Raised when an LLM call is requested without a configured API key."""


class LLMService:
    """Manages lazy initialization of text, summary, and multimodal vision LLM clients."""

    def __init__(self) -> None:
        self._cache: dict[tuple[str, str, float], ChatOpenAI] = {}

    def is_configured(self) -> bool:
        return bool(settings.LLM_API_KEY)

    def _headers(self) -> dict[str, str]:
        if "openrouter.ai" in settings.LLM_BASE_URL.lower():
            return {
                "HTTP-Referer": "https://vitalstride.local",
                "X-Title": settings.APP_NAME,
            }
        return {}

    def get_model(
        self,
        role: str = "default",
        temperature: float = 0.5,
        model_override: Optional[str] = None,
    ) -> ChatOpenAI:
        if not self.is_configured():
            raise LLMNotConfiguredError(
                "No LLM API key configured. Please set OPENROUTER_API_KEY (or OPENAI_API_KEY) in apikey.env."
            )

        if model_override:
            model_name = model_override
        elif role == "vision":
            model_name = settings.VISION_LLM_MODEL
        elif role == "summary":
            model_name = settings.SUMMARY_LLM_MODEL
        else:
            model_name = settings.LLM_MODEL

        cache_key = (role, model_name, round(temperature, 2))
        if cache_key not in self._cache:
            self._cache[cache_key] = ChatOpenAI(
                temperature=temperature,
                model=model_name,
                base_url=settings.LLM_BASE_URL,
                api_key=settings.LLM_API_KEY,
                max_retries=settings.LLM_MAX_RETRIES,
                timeout=settings.LLM_TIMEOUT,
                default_headers=self._headers() or None,
            )
        return self._cache[cache_key]

    def invoke_messages(
        self,
        messages: list[BaseMessage],
        role: str = "default",
        temperature: float = 0.6,
        model_override: Optional[str] = None,
    ) -> str:
        model = self.get_model(role=role, temperature=temperature, model_override=model_override)
        response = model.invoke(messages)
        content = response.content if response else ""
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, dict) and "text" in item:
                    parts.append(item["text"])
                elif isinstance(item, str):
                    parts.append(item)
            content = "\n".join(parts)
        text = str(content).strip()
        if not text:
            raise ValueError("Received an empty response from the language model.")
        return text

    def invoke_text(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        role: str = "default",
        temperature: float = 0.6,
    ) -> str:
        messages: list[BaseMessage] = []
        if system_prompt:
            messages.append(SystemMessage(content=system_prompt))
        messages.append(HumanMessage(content=prompt))
        return self.invoke_messages(messages, role=role, temperature=temperature)

    def invoke_vision_json(
        self,
        prompt: str,
        images: list[dict[str, str]],
        system_prompt: Optional[str] = None,
        temperature: float = 0.1,
    ) -> dict[str, Any]:
        """Send text + base64 images to a multimodal model and parse structured JSON."""
        content_blocks: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        for img in images:
            mime = img.get("mime_type", "image/jpeg")
            b64 = img["data_base64"]
            content_blocks.append({
                "type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{b64}"},
            })

        messages: list[BaseMessage] = []
        if system_prompt:
            messages.append(SystemMessage(content=system_prompt))
        messages.append(HumanMessage(content=content_blocks))

        raw_text = self.invoke_messages(messages, role="vision", temperature=temperature)
        return extract_json_from_text(raw_text)

    def clear_cache(self) -> None:
        self._cache.clear()


def extract_json_from_text(text: str) -> dict[str, Any]:
    """Robustly extract a JSON object from LLM output (handles markdown fences & prose)."""
    if not text or not text.strip():
        raise ValueError("Empty text cannot be parsed as JSON.")

    cleaned = text.strip()

    # 1. Try direct parse
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # 2. Try markdown fenced ```json ... ```
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        candidate = fence_match.group(1)
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            # Remove trailing commas before closing braces/brackets
            fixed = re.sub(r",\s*([}\]])", r"\1", candidate)
            try:
                parsed = json.loads(fixed)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                pass

    # 3. Try outermost balanced braces
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        candidate = cleaned[start : end + 1]
        for attempt in (candidate, re.sub(r",\s*([}\]])", r"\1", candidate)):
            try:
                parsed = json.loads(attempt)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                continue

    raise ValueError("Could not parse a valid JSON object from model output.")


# --- Lightweight HMAC-SHA256 Signed Auth Tokens (stdlib only) ---

def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def create_auth_token(user_id: int, first_name: str = "") -> str:
    """Create a signed stateless bearer token valid for AUTH_TOKEN_TTL_DAYS."""
    now = int(time.time())
    payload = {
        "uid": int(user_id),
        "name": first_name,
        "iat": now,
        "exp": now + settings.AUTH_TOKEN_TTL_DAYS * 86400,
    }
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def verify_auth_token(token: str) -> Optional[dict[str, Any]]:
    """Verify signature and expiration of a bearer token; return payload dict or None."""
    if not token or "." not in token:
        return None
    parts = token.split(".")
    if len(parts) != 2:
        return None
    payload_b64, sig_b64 = parts
    expected_sig = hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    try:
        actual_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, actual_sig):
            return None
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        if not isinstance(payload.get("uid"), int):
            return None
        return payload
    except Exception:
        return None


llm_service = LLMService()

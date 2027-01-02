"""Runs one agent in its own session, with a timeout and contained errors."""

import asyncio
import logging
from dataclasses import dataclass
from uuid import uuid4

from google.adk.agents import Agent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types as genai_types

from app.llm.provider_factory import send_problem

try:
    import litellm
    litellm.suppress_debug_info = True
    litellm.set_verbose = False
except ImportError:
    pass

logger = logging.getLogger(__name__)


_RATE_LIMIT_PATTERNS = [
    "rate limit",
    "rate_limit",
    "429",
    "too many requests",
    "quota exceeded",
    "token exceeded",
    "request limited",
]


def _is_rate_limit_error(exc: Exception) -> bool:
    """Check if an exception is a rate-limit or quota error."""
    msg = str(exc).lower()
    for pat in _RATE_LIMIT_PATTERNS:
        if pat in msg:
            return True
    # Check exception type name
    type_name = type(exc).__name__.lower()
    if "ratelimit" in type_name or "rate limit" in type_name:
        return True
    return False


class RateLimitError(Exception):
    """Raised when a provider returns a rate-limit or quota error."""


@dataclass
class AgentResult:
    """Explicit result from _run_agent_isolated.

    `text` contains all collected text from the agent's response.
    `success` is True only when the call completed and produced content.
    Neither field is ambiguous: success=False with empty text = failure;
    success=True with empty text = valid empty response.
    """
    text: str = ""
    success: bool = False


def _new_request_id() -> str:
    return uuid4().hex[:16]


async def _run_agent_isolated(
    agent: Agent,
    text: str,
    image_bytes: bytes | None = None,
    mime_type: str = "image/jpeg",
    timeout: int = 120,
) -> AgentResult:
    """Run an agent in a fresh session — no conversation-history leakage.

    Each call creates its own InMemorySessionService, session, and Runner,
    so the agent receives ONLY its own prompt + media — nothing from prior
    stages.

    Collects text from ALL events in the stream (does not break on the first
    final event). Preserves all part types (text, function_call, inline_data,
    function_response, code_execution_result).

    Returns AgentResult with collected text and success/failure.
    Raises on errors (RateLimitError for rate limits, other exceptions propagate).
    """
    request_id = _new_request_id()
    session_service = InMemorySessionService()
    session = await session_service.create_session(
        app_name="deepguard",
        user_id=request_id,
        state={},
    )
    runner = Runner(
        agent=agent,
        app_name="deepguard",
        session_service=session_service,
        auto_create_session=True,
    )
    parts = [genai_types.Part.from_text(text=text)]
    if image_bytes:
        parts.append(genai_types.Part.from_bytes(data=image_bytes, mime_type=mime_type))
    content = genai_types.Content(role="user", parts=parts)

    collected_text = ""
    collected_parts: list[dict[str, str]] = []
    events_seen = 0

    agen = runner.run_async(
        user_id=request_id,
        session_id=session.id,
        new_message=content,
    )
    try:
        async for event in agen:
            events_seen += 1
            if event.content and event.content.parts:
                for p in event.content.parts:
                    if p.text:
                        collected_text += p.text
                    # Preserve every non-None part field
                    part_fields: dict[str, str] = {}
                    for field in ("text", "inline_data", "function_call",
                                  "function_response", "code_execution_result"):
                        val = getattr(p, field, None)
                        if val is not None:
                            part_fields[field] = str(val)[:500]
                    if part_fields:
                        collected_parts.append(part_fields)
            # Do NOT break on first final event — iterate entire stream
    except (asyncio.CancelledError, GeneratorExit):
        logger.warning("agent_cancelled", extra={"agent": agent.name})
        raise
    except RuntimeError as exc:
        logger.warning("agent_failed", extra={"agent": agent.name, "error": type(exc).__name__})
        if _is_rate_limit_error(exc):
            raise RateLimitError(str(exc))
        raise
    except Exception as exc:
        logger.warning("agent_failed", extra={"agent": agent.name, "error": type(exc).__name__})
        if _is_rate_limit_error(exc):
            raise RateLimitError(str(exc))
        raise  # All exceptions propagate — nothing is swallowed
    finally:
        try:
            await agen.aclose()
        except GeneratorExit:
            pass

    success = bool(collected_text.strip()) or bool(collected_parts)

    return AgentResult(text=collected_text, success=success)


async def run_agent_safe(
    agent: Agent,
    text: str,
    image_bytes: bytes | None = None,
    mime_type: str = "image/jpeg",
    timeout: int = 120,
    max_retries_on_rate_limit: int = 0,
) -> tuple[str, bool]:
    """Run an agent with safe error handling. Never raises.

    Providers that cannot work (offline mode, no key, bad model name) or that the
    user has not allowed for this request are skipped without a network call, and each call is limited to `timeout` seconds.

    Returns:
        (result_text, succeeded)
    """
    problem = send_problem(agent.model)
    if problem:
        logger.info("agent_skipped", extra={"agent": agent.name})
        return "", False
    for attempt in range(1 + max_retries_on_rate_limit):
        try:
            result: AgentResult = await asyncio.wait_for(
                _run_agent_isolated(agent, text, image_bytes, mime_type, timeout),
                timeout=timeout,
            )
            return result.text, result.success
        except asyncio.TimeoutError:
            logger.warning("agent_timed_out", extra={"agent": agent.name, "limit": timeout})
            return "", False
        except RateLimitError:
            if attempt < max_retries_on_rate_limit:
                logger.info("rate_limited", extra={"agent": agent.name, "attempt": attempt + 1})
                await asyncio.sleep(2 ** (attempt + 1))
                continue
            return "", False
        except GeneratorExit:
            await asyncio.sleep(0)  # yield so OTel can clean up its span context
            return "", False
        except asyncio.CancelledError:
            await asyncio.sleep(0)  # yield so OTel can clean up its span context
            return "", False
        except RuntimeError:
            return "", False
        except BaseException:
            return "", False

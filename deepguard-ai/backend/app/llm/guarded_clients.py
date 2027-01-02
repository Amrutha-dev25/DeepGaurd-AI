"""HTTP clients for the language models. They can reach one provider, and only with consent.

LiteLLM, the OpenAI library and the Gemini library all follow redirects by default, and all
accept another address from environment variables. So the check is made where a request leaves:
every attempt, whatever created it, passes through GuardedTransport.
"""

import logging
from functools import cached_property
from typing import Any

import httpx
from google.adk.models.google_llm import Gemini
from google.adk.models.lite_llm import LiteLLMClient
from google.adk.models.registry import LLMRegistry
from google.genai import Client
from google.genai import types as genai_types
from litellm.llms.custom_httpx.http_handler import AsyncHTTPHandler
from openai import AsyncOpenAI

from app.core.consent import ORIGINS, ExternalService, NotPermitted, check_request

logger = logging.getLogger(__name__)


def _refusal(request: httpx.Request, service: ExternalService, why: str) -> httpx.Response:
    """An answer instead of an exception: the libraries would repeat a request that raised."""
    logger.warning("request_refused", extra={"service": service.value})
    return httpx.Response(403, json={"error": {"message": f"Refused by DeepGuard: {why}"}}, request=request)


class GuardedTransport(httpx.AsyncBaseTransport):
    def __init__(self, service: ExternalService, inner: httpx.AsyncBaseTransport | None = None) -> None:
        self._service = service
        self._inner = inner or httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        try:
            check_request(self._service, str(request.url))
        except NotPermitted as exc:
            return _refusal(request, self._service, str(exc))
        response = await self._inner.handle_async_request(request)
        if 300 <= response.status_code < 400:
            await response.aclose()
            return _refusal(request, self._service, "the service answered with a redirect")
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


class _NoSyncRequests(httpx.BaseTransport):
    """The app makes asynchronous model calls only."""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": {"message": "Refused by DeepGuard."}}, request=request)


def guarded_client(service: ExternalService) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=GuardedTransport(service), follow_redirects=False, timeout=None)


class _Handler(AsyncHTTPHandler):
    """LiteLLM's own handler. It may create its client again after a connection error."""

    def __init__(self, service: ExternalService) -> None:
        self._service = service
        super().__init__()

    def create_client(self, *args: Any, **kwargs: Any) -> httpx.AsyncClient:
        return guarded_client(self._service)


class GuardedLiteLLMClient(LiteLLMClient):
    """Used by ADK for Groq and NVIDIA models."""

    def __init__(self, service: ExternalService) -> None:
        self._service = service

    async def acompletion(self, model: Any, messages: Any, tools: Any, **kwargs: Any) -> Any:
        if kwargs.get("stream"):
            raise NotPermitted("streaming is not supported")
        if self._service is ExternalService.NVIDIA:
            async with guarded_client(self._service) as http:
                client = AsyncOpenAI(
                    api_key=kwargs.get("api_key") or "missing", http_client=http,
                    base_url=kwargs.get("base_url") or f"{ORIGINS[self._service]}/v1")
                return await super().acompletion(model, messages, tools, **kwargs, client=client)
        handler = _Handler(self._service)
        try:
            return await super().acompletion(model, messages, tools, **kwargs, client=handler)
        finally:
            await handler.close()

    def completion(self, *args: Any, **kwargs: Any) -> Any:
        raise NotPermitted("only asynchronous calls are supported")


class GuardedGemini(Gemini):
    @cached_property
    def api_client(self) -> Client:
        return Client(vertexai=False, http_options=genai_types.HttpOptions(
            headers=self._tracking_headers(), retry_options=self.retry_options,
            base_url=ORIGINS[ExternalService.GEMINI],
            httpx_client=httpx.Client(transport=_NoSyncRequests()),
            httpx_async_client=guarded_client(ExternalService.GEMINI)))


# ADK turns a model name such as "gemini-..." into an object itself. From here on, into this one.
LLMRegistry.register(GuardedGemini)

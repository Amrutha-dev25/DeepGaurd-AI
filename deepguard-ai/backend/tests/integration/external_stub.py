"""Stands in for the internet. The real libraries run; only the last step is replaced.

Every request that would leave is recorded in `sent`, with the service that would get it and
a tag that the test gave the upload. Any other attempt to look up a host is recorded in `lookups`.
"""

import asyncio
import base64
import json
import socket
from contextvars import ContextVar
from types import SimpleNamespace

import aiohttp
import httpx
import requests

HOSTS = {"api.sightengine.com": "sightengine", "integrate.api.nvidia.com": "nvidia",
         "generativelanguage.googleapis.com": "gemini", "api.groq.com": "groq", "api.tavily.com": "tavily"}
KEYS = {"groq_api_key": "k", "google_api_key": "k", "primary_api_key": "k", "tavily_api_key": "k",
        "sightengine_api_user": "u", "sightengine_api_secret": "s", "sightengine_enabled": True,
        "enable_gemini_fallback": True, "max_retries_primary": 0}
SEEN = "TWO-PEOPLE-AT-A-DESK"  # what a model says about the picture
tag: ContextVar[str] = ContextVar("tag", default="")


class Internet:
    def __init__(self, monkeypatch, status=200, location=None):
        self.sent, self.lookups, self.status, self.location = [], [], status, location
        self.first_opinion = "large_multimodal_reasoning"  # whom the supervisor asks first: NVIDIA
        self.picture = None  # when set, `picture` of each request says whether it holds these bytes
        outer = self

        class Transport(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request):
                body = (await request.aread()).decode()
                await asyncio.sleep(0.01)  # lets parallel requests mix
                service = outer.note(request.url.host, str(request.url), body)
                return httpx.Response(outer.status, headers=outer.headers, json=outer.answer(service, body), request=request)

        class Reply:
            status = property(lambda _: outer.status)

            async def text(self):
                return json.dumps({"status": "success", "type": {"deepfake": 0.6, "ai_generated": 0.6}})

            async def __aenter__(self):
                await asyncio.sleep(0.01)
                return self

            async def __aexit__(self, *_):
                pass

        def post(_, url, data=None, **options):
            media = next(f[2] for f in data._fields if f[0].get("name") == "media")
            outer.note(httpx.URL(url).host, url, base64.b64encode(media).decode())
            outer.options = options
            return Reply()

        def adapter(_, request, **options):
            outer.note(httpx.URL(request.url).host, request.url, request.body or "")
            response = requests.Response()
            response.status_code, response.url, response.request = outer.status, request.url, request
            response.headers.update(outer.headers)
            response._content = b'{"results": [{"title": "t", "url": "u", "content": "c"}]}'
            return response

        def lookup(host, *_, **__):
            self.lookups.append(host)
            raise socket.gaierror("no network in tests")

        monkeypatch.setattr(httpx, "AsyncHTTPTransport", Transport)
        monkeypatch.setattr(aiohttp.ClientSession, "post", post)
        monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", adapter)
        monkeypatch.setattr(socket, "getaddrinfo", lookup)

    @property
    def headers(self):
        return {"Location": self.location} if self.location else {}

    def note(self, host, url, body):
        service = HOSTS.get(host, host)
        body = body.decode() if isinstance(body, bytes) else body
        self.sent.append(SimpleNamespace(
            service=service, url=url, body=body, tag=tag.get(),
            picture=bool(self.picture) and base64.b64encode(self.picture).decode()[:400] in body.replace("-", "+").replace("_", "/")))
        return service

    @property
    def services(self):
        return {s.service for s in self.sent}

    def answer(self, service, body):
        if self.status != 200:
            return {"error": {"message": "down"}}
        call, text = None, "A report."
        answered = '"role": "tool"' in body or '"role":"tool"' in body or "functionResponse" in body
        if "Classify this media" in body:
            text = '{"file_type": "image", "viable_for_analysis": true}'
        elif "EVIDENCE TABLE" in body:
            opinions = body.count("[source:")
            reply = ({"action": "CONCLUDE", "reasoning": "r"} if opinions > 2 else
                     {"action": "GET_SECOND_OPINION", "reasoning": "r",
                      "capability": self.first_opinion if opinions < 2 else "general_multimodal_verifier"})
            text = json.dumps(reply)
        elif "Examine this image" in body:
            text = json.dumps({"verdict": "fake", "confidence": 0.7, "analysis_summary": SEEN, "evidence": SEEN})
        elif "professional forensic report" in body and not answered:
            call = {"query": SEEN}
        if service == "gemini":
            part = {"functionCall": {"name": "search_web", "args": call}} if call else {"text": text}
            return {"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP"}]}
        message = {"role": "assistant", "content": None if call else text}
        if call:
            message["tool_calls"] = [{"id": "c1", "type": "function", "function": {
                "name": "search_web", "arguments": json.dumps(call)}}]
        return {"id": "x", "object": "chat.completion", "created": 1, "model": "stub", "service_tier": "on_demand",
                "choices": [{"index": 0, "finish_reason": "tool_calls" if call else "stop", "message": message}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}

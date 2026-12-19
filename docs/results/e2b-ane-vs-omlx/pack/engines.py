"""Pack engine: a loopback OpenAI-compatible server, connected the way Harbor connects a
"local app" (the local_provider endpoint, after Harbor's own tool-calling qualification).

Used as --engine e2b_compare.LocalApp --model <id> --port <port> --model-gb N.
Brief and Ideate call chat() (plain HTTP). Ask and Day call toolbench_client(), which
qualifies the server with service.inference.qualify, records it with set_local_provider and
returns the bench's own client bound to that endpoint.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
import time
import urllib.request

from scripts.modelbench.contracts import CallMetrics, Reply
from scripts.modelbench.engine import BaseEngine, EngineError, function_tools, parse_tool_calls

WINDOW = int(os.environ.get("E2B_COMPARE_WINDOW", "16384"))
_QUAL: dict = {}


class LocalApp(BaseEngine):
    mock = False

    def __init__(self, model: str = "", base_url: str | None = None, port: int | None = None,
                 timeout: float = 600.0, **_ignored) -> None:
        if base_url is None:
            base_url = f"http://127.0.0.1:{int(port)}"
        super().__init__(base_url=base_url)
        self.name = model
        self.port = self.base_port()
        self.timeout = float(timeout)

    def _post(self, payload: dict) -> dict:
        url = self.check_url(f"{self.base_url.rstrip('/')}/v1/chat/completions")
        req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:   # noqa: S310 - loopback only
            return json.loads(r.read().decode())

    async def chat(self, messages, *, tools=None, max_tokens=512, temperature=0.0,
                   thinking=False, surface="", scenario_id=""):
        m = CallMetrics(surface=surface or (self.current or {}).get("surface", ""))
        t0 = time.monotonic()
        payload = {"model": self.name, "messages": messages, "max_tokens": max_tokens, "stream": False}
        if temperature is not None:
            payload["temperature"] = temperature
        if not thinking:
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        if getattr(self, "seed", None) is not None:
            payload["seed"] = self.seed
        if tools:
            payload["tools"] = function_tools(tools)
        try:
            data = await asyncio.to_thread(self._post, payload)
            msg = (data.get("choices") or [{}])[0].get("message") or {}
            finish = (data.get("choices") or [{}])[0].get("finish_reason")
        except Exception as e:  # noqa: BLE001 - any failure is an engine error
            m.seconds = round(time.monotonic() - t0, 3)
            m.error = f"{type(e).__name__}: {e}"[:300]
            self.record(m)
            raise EngineError(m.error) from e
        m.seconds = round(time.monotonic() - t0, 3)
        usage = data.get("usage") or {}
        m.prompt_tokens, m.completion_tokens = usage.get("prompt_tokens"), usage.get("completion_tokens")
        calls = parse_tool_calls(msg)
        m.finish_reason = "tool_calls" if calls else ("length" if finish == "length" else "stop")
        self.record(m)
        return Reply(content=str(msg.get("content") or ""), tool_calls=calls, metrics=m)

    # ------------------------------------------------------------------ ask / day

    def _endpoint_cfg(self) -> dict:
        return {"base_url": self.base_url, "provider": "openai-compatible",
                "credential_ref": "none", "api_prefix": "/v1"}

    def _qualify(self) -> dict:
        key = (self.base_url, self.name)
        if key not in _QUAL:
            from service.config.endpoints import endpoint_from_config
            from service.inference import qualify as q
            ep = endpoint_from_config("local_provider", self._endpoint_cfg())

            def run():
                return asyncio.run(q.qualify(ep, self.name, WINDOW))
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                report = pool.submit(run).result()
            _QUAL[key] = report.as_dict()
            out = os.environ.get("E2B_COMPARE_QUAL_OUT")
            if out:
                with open(out, "a") as f:
                    f.write(json.dumps({"base_url": self.base_url, "model": self.name, **_QUAL[key]}) + "\n")
        return _QUAL[key]

    def toolbench_client(self, scenario):
        """The bench's own Ask client on production's model-led path.

        Production runs that path only on the managed engine, and its transport accepts only a
        genuine oMLX process. The data here is synthetic and the address is loopback, so the client
        keeps the managed code path but sends through a plain loopback HTTP client. Harbor's
        local-app qualification is run once and recorded for information; it does not gate the run.
        """
        import httpx
        from scripts.toolbench import runner as tb
        from service.config.endpoints import role_target
        try:
            self._qualify()
        except Exception as e:  # noqa: BLE001 - informational only
            _QUAL[(self.base_url, self.name)] = {"qualified": False, "error": repr(e)[:300]}
        target = role_target("agent")
        if target.model != self.name:
            tb.bind_model(self.name)
            target = role_target("agent")
        Base = tb.bench_client_class()
        only = self.name

        class AppClient(Base):
            """Nothing to load or evict: the server holds exactly one model."""

            async def ensure_only(self, model, **_kw):
                return None

            async def make_resident(self, model, **_kw):
                return None

            async def loaded_models(self):
                return [only]

            async def models(self):
                return [only]

        client = AppClient(timeout=self.timeout, target=target)
        if not client.base_url.endswith(f":{self.port}"):
            raise EngineError(f"agent target is {client.base_url}, not port {self.port}")
        client._client = httpx.AsyncClient(base_url=client.base_url, trust_env=False,
                                           timeout=httpx.Timeout(self.timeout, connect=5.0))
        client.seed = getattr(self, "seed", None)
        return client

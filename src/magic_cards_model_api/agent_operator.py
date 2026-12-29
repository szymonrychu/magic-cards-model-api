"""HTTP client for the session operator API (docs/api.md of any-agents-session-operator).

One pool token opens one pool only; it is read from the Secret `<pool>-token` over the
Kubernetes API, once, and again when the operator refuses it.
"""

from __future__ import annotations

import base64
import json
import threading
import time
from collections.abc import Callable
from typing import Any

import httpx

TIMEOUT_SECONDS = 10.0
#: The whole events read, which a stop waits on. One read may hang for half of it on top.
EVENTS_SECONDS = 10.0
_KEPT_EVENTS = ("agent.thinking", "agent.tool_use")


def secret_token_reader(namespace: str) -> Callable[[str], str]:
    def read(pool: str) -> str:
        from kubernetes import client, config

        configuration = client.Configuration()
        config.load_incluster_config(client_configuration=configuration)
        with client.ApiClient(configuration) as api:
            secret = client.CoreV1Api(api).read_namespaced_secret(f"{pool}-token", namespace)
        return base64.b64decode(secret.data["token"]).decode().strip()

    return read


def pool_reader(namespace: str) -> Callable[[str], dict[str, Any]]:
    def read(pool: str) -> dict[str, Any]:
        from kubernetes import client, config

        configuration = client.Configuration()
        config.load_incluster_config(client_configuration=configuration)
        configuration.retries = False  # urllib3's retries would make the timeout four times as long
        with client.ApiClient(configuration) as api:
            return client.CustomObjectsApi(api).get_namespaced_custom_object(
                "any-agents.io", "v1alpha1", namespace, "sessionpools", pool, _request_timeout=5
            )

    return read


class OperatorClient:
    def __init__(
        self,
        url: str,
        namespace: str,
        token_reader: Callable[[str], str],
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.namespace = namespace
        self._token_reader = token_reader
        self._tokens: dict[str, str] = {}
        self._lock = threading.Lock()
        self._http = httpx.Client(base_url=url, timeout=TIMEOUT_SECONDS, transport=transport)

    def _token(self, pool: str, *, fresh: bool = False) -> str:
        with self._lock:
            if fresh or pool not in self._tokens:
                self._tokens[pool] = self._token_reader(pool)
            return self._tokens[pool]

    def _request(
        self, method: str, path: str, pool: str, *, stream: bool = False, **kwargs: Any
    ) -> httpx.Response:
        for fresh in (False, True):
            headers = {"Authorization": f"Bearer {self._token(pool, fresh=fresh)}"}
            request = self._http.build_request(method, path, headers=headers, **kwargs)
            response = self._http.send(request, stream=stream)
            # A replaced token opens nothing, and the operator answers that with 404.
            if response.status_code not in (401, 404):
                break
            if not fresh:
                response.close()
        return response

    def send(
        self,
        *,
        pool: str,
        message_id: str,
        key: str,
        text: str,
        followup: str,
        labels: dict[str, str],
    ) -> dict[str, Any]:
        response = self._request(
            "POST",
            "/v1/messages",
            pool,
            json={
                "id": message_id,
                "namespace": self.namespace,
                "pool": pool,
                "key": key,
                "text": text,
                "followupText": followup,
                "labels": labels,
            },
        )
        response.raise_for_status()
        return response.json()

    def sessions(self, pool: str) -> list[dict[str, Any]]:
        response = self._request(
            "GET", "/v1/sessions", pool, params={"namespace": self.namespace, "pool": pool}
        )
        response.raise_for_status()
        return response.json()["sessions"]

    def events(self, pool: str, name: str) -> list[dict[str, Any]]:
        """The thinking and tool calls of the Session's main agent so far, over all its runs.

        Answers what arrived when `EVENTS_SECONDS` are over or the stream breaks.
        """
        deadline = time.monotonic() + EVENTS_SECONDS
        response = self._request(
            "GET",
            "/v1/events",
            pool,
            stream=True,
            timeout=EVENTS_SECONDS / 2,
            params={
                "namespace": self.namespace,
                "session": name,
                "follow": "false",
                "agent": "main",
            },
        )
        events: list[dict[str, Any]] = []
        buffer = bytearray()
        try:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                buffer += chunk
                if b"\n" in chunk:
                    # Server-sent events: split on "\n" alone, a text may hold other separators.
                    *lines, buffer = buffer.split(b"\n")
                    for line in lines:
                        # Not even parsed otherwise: tool results can be large.
                        if line.startswith(b"data:") and any(
                            k.encode() in line for k in _KEPT_EVENTS
                        ):
                            event = json.loads(line[5:])
                            if event.get("type") in _KEPT_EVENTS:
                                events.append(event)
                if time.monotonic() >= deadline:
                    break
        except httpx.TransportError:
            pass
        finally:
            response.close()
        return events

    def token(self, pool: str) -> str:
        """The pool token this process holds, for redaction."""
        return self._token(pool)

    def stop(self, pool: str, name: str) -> None:
        response = self._request("POST", f"/v1/sessions/{self.namespace}/{name}/stop", pool)
        if response.status_code != 404:
            response.raise_for_status()

    def item_state(self, pool: str, item: str) -> str | None:
        response = self._request("GET", f"/v1/queue/{item}", pool)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()["state"]

    def delete_item(self, pool: str, item: str) -> None:
        response = self._request("DELETE", f"/v1/queue/{item}", pool)
        if response.status_code not in (404, 409):
            response.raise_for_status()

import time
from typing import Any, Literal

import httpx

from evalcrest.config import Settings
from evalcrest.graph.state import CaseInput, Citation, TargetResponse


class StudyBuddyAuthError(Exception):
    """Login failed or was rejected. The configuration is wrong; stop the run"""

    pass


FailureStatus = Literal["timeout", "http_error", "transport_error"]


class StudyBuddyAdapter:
    """Talks to StudyBuddy API and returns normalized TargetResponse objects."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client = httpx.AsyncClient(
            base_url=settings.studybuddy_url,
            timeout=settings.studybuddy_timeout_s,
        )
        self._token: str | None = None

    async def __aenter__(self) -> "StudyBuddyAdapter":
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self._client.aclose()

    async def health(self) -> bool:
        try:
            response = await self._client.get("/", timeout=5)
        except httpx.HTTPError:
            return False
        return response.status_code == 200

    async def login(self) -> None:
        response = await self._client.post(
            "/auth/login",
            data={
                "username": self._settings.studybuddy_username,
                "password": self._settings.studybuddy_password.get_secret_value(),
            },
        )

        username = self._settings.studybuddy_username

        if response.status_code in (401, 403):
            raise StudyBuddyAuthError(
                f"login rejected for user '{username}' (HTTP {response.status_code})"
            )

        response.raise_for_status()
        self._token = response.json()["access_token"]

    async def ask(self, case_input: CaseInput) -> TargetResponse:
        start = time.perf_counter()
        try:
            conversation = await self._post(
                "/conversations/",
                {"document_id": self._settings.studybuddy_document_id},
            )
            if conversation.is_error:
                return self._http_error(conversation, start)

            conversation_id = conversation.json()["id"]
            message = await self._post(
                f"/conversations/{conversation_id}/messages",
                {"content": case_input.question},
            )
            if message.is_error:
                return self._http_error(message, start)
        except httpx.TimeoutException:
            timeout = self._settings.studybuddy_timeout_s
            return self._failure("timeout", f"timed out after {timeout}s", start)
        except httpx.TransportError as exc:
            return self._failure("transport_error", str(exc) or type(exc).__name__, start)
        except httpx.HTTPStatusError as exc:
            return self._http_error(exc.response, start)

        body = message.json()
        return TargetResponse(
            status="ok",
            http_status=message.status_code,
            answer=body["content"],
            citations=map_sources(body.get("sources", [])),
            latency_ms=_elapsed_ms(start),
        )

    def _failure(
        self, status: FailureStatus, error: str, start: float, http_status: int | None = None
    ) -> TargetResponse:
        return TargetResponse(
            status=status, http_status=http_status, error=error, latency_ms=_elapsed_ms(start)
        )

    def _http_error(self, response: httpx.Response, start: float) -> TargetResponse:
        error = f"HTTP {response.status_code}: {response.text[:200]}"
        return self._failure("http_error", error, start, http_status=response.status_code)

    async def _post(self, path: str, payload: dict[str, Any]) -> httpx.Response:
        """POST with the auth token; on 401/403 log in again once and retry."""
        if self._token is None:
            await self.login()

        headers = {"Authorization": f"Bearer {self._token}"}

        response = await self._client.post(path, json=payload, headers=headers)

        if response.status_code in (401, 403):
            await self.login()
            headers = {"Authorization": f"Bearer {self._token}"}
            response = await self._client.post(path, json=payload, headers=headers)
            if response.status_code in (401, 403):
                raise StudyBuddyAuthError(
                    f"{path} rejected after re-login (HTTP {response.status_code})"
                )

        return response


def map_sources(sources: list[dict[str, Any]]) -> list[Citation]:
    citations: list[Citation] = []
    for source in sources:
        source_type = source.get("source_type")
        if source_type == "pdf":
            page = source.get("page")
            citations.append(Citation(source_id=f"{source.get('filename')}:p{page}", page=page))
        elif source_type == "pptx":
            citations.append(Citation(source_id=f"slide{source.get('slide')}"))
        else:
            source_id = source.get("link") or source.get("source_url") or f"{source_type}:unknown"
            citations.append(Citation(source_id=source_id))
    return citations


def _elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)

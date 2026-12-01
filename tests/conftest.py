from collections.abc import Iterator

import httpx
import pytest
import respx

from evalcrest.config import Settings

BASE = "http://test"

NEWTON_REPLY = {
    "id": 9,
    "role": "assistant",
    "content": "Newton's Second Law states that F = ma.",
    "timestamp": "2026-10-26T08:09:15.769638",
    "sources": [
        {"source_type": "pdf", "filename": "physics_notes.pdf", "page": 2},
        {"source_type": "pdf", "filename": "physics_notes.pdf", "page": 5},
        {"source_type": "pdf", "filename": "physics_notes.pdf", "page": 1},
        {"source_type": "pdf", "filename": "physics_notes.pdf", "page": 4},
        {"source_type": "pdf", "filename": "physics_notes.pdf", "page": 3},
    ],
}

PASSWORD = "not-a-real-password"


@pytest.fixture
def settings() -> Settings:
    """Return a valid Settings object."""
    return Settings(
        _env_file=None,
        studybuddy_url=BASE,
        studybuddy_username="test-user",
        studybuddy_password=PASSWORD,
        studybuddy_document_id=4,
    )


@pytest.fixture
def studybuddy() -> Iterator[respx.MockRouter]:
    """A fake StudyBuddy that answers every call successfully."""
    with respx.mock(base_url=BASE, assert_all_called=False) as mock:
        mock.get("/", name="health").mock(return_value=httpx.Response(200))

        mock.post("/auth/login", name="login").mock(
            return_value=httpx.Response(
                201, json={"access_token": "abc123", "token_type": "bearer"}
            )
        )

        mock.post("/conversations/", name="conversation").mock(
            return_value=httpx.Response(201, json={"id": 17, "document_id": 4})
        )

        mock.post("/conversations/17/messages", name="message").mock(
            return_value=httpx.Response(201, json=NEWTON_REPLY)
        )

        yield mock

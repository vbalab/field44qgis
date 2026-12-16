# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The server the plugin is signed in to: its address, the client over QGIS's network stack (authenticated by the
authentication configuration that holds the key), and what sign-in read (``core.session.ServerState``)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..core.session import ServerState, connect, new_client
from ..core.version import user_agent_name
from ..core.words import Words
from ..geoved_client import Client
from ..net.adapter import QgisTransport
from ..net.tasks import ApiTask, TaskRegistry

__all__ = ["ServerSession"]


class ServerSession:
    """One signed-in server (the module docstring).

    Args:
        base_url: The server's address.
        authcfg: The authentication configuration holding the key.
    """

    def __init__(self, base_url: str, authcfg: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.authcfg = authcfg
        self.transport = QgisTransport(authcfg)
        self.client: Client = new_client(self.base_url, transport=self.transport, client=user_agent_name())
        self.state: ServerState | None = None

    def sign_in(
        self,
        tasks: TaskRegistry,
        *,
        done: Callable[[ServerState], None],
        failed: Callable[[BaseException], None],
    ) -> ApiTask:
        """Read the server (``core.session.connect``) in a task; ``done`` with what it read."""

        def run(_task: ApiTask) -> ServerState:
            return connect(self.client)

        def keep(state: Any) -> None:  # noqa: ANN401 - the task's result
            self.state = state
            done(state)

        return tasks.start("field44: sign in", run, done=keep, failed=failed)

    def words(self, lang: str, *, missing: Callable[[str], None] | None = None) -> Words:
        """The words in ``lang`` (the server's once signed in, the plugin's own before)."""
        return Words(lang, None if self.state is None else self.state.words, missing=missing)

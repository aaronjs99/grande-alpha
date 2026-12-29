from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from collections.abc import AsyncGenerator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import keyring
from mcp.client.auth import OAuthClientProvider, OAuthTokenError, TokenStorage
from mcp.shared.auth import (
    OAuthClientInformationFull,
    OAuthMetadata,
    OAuthToken,
    ProtectedResourceMetadata,
)

from grande_alpha.broker.base import LocalBrokerError
from grande_alpha.configuration.config import data_dir
from grande_alpha.execution.process_lock import ProcessLock

KEYRING_SERVICE = "GRANDEAlpha.RobinhoodMCP"
LEGACY_KEYRING_SERVICE = "MomentumTrader.RobinhoodMCP"
CHUNKED_CREDENTIAL_PREFIX = "GRANDE_ALPHA_CREDENTIAL_V1:"
# Windows Credential Manager limits generic credential blobs to 2,560 bytes. The Windows keyring
# backend stores two-byte Unicode text, so keep each base64 (ASCII) chunk below that boundary.
CHUNK_CHARACTERS = 900
# Refresh slightly early, so a token cannot lapse between the local check and the provider's.
EXPIRY_MARGIN_SECONDS = 60.0
SIGN_IN_LOCK_SECONDS = 20.0
SIGN_IN_SECONDS = 900  # The way of a phone's sign-in to a PC and back takes its time.
CALLBACK_PORT = 37654


class CredentialTokenStorage(TokenStorage):
    """Store OAuth material in Windows Credential Manager through keyring."""

    def __init__(self, profile: str = "default") -> None:
        self.profile = profile
        # Set by StoredOAuthProvider, so a saved token keeps what a later refresh needs.
        self.oauth_context: Any = None

    def _username(self, suffix: str) -> str:
        return f"{self.profile}:{suffix}"

    @staticmethod
    def _parse_manifest(raw: str | None) -> dict[str, Any] | None:
        if raw is None or not raw.startswith(CHUNKED_CREDENTIAL_PREFIX):
            return None
        try:
            manifest = json.loads(raw.removeprefix(CHUNKED_CREDENTIAL_PREFIX))
            version = str(manifest["version"])
            chunks = int(manifest["chunks"])
            digest = str(manifest["sha256"])
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise RuntimeError("Credential vault manifest is invalid") from exc
        if not version or chunks < 1 or len(digest) != 64:
            raise RuntimeError("Credential vault manifest is invalid")
        return {"version": version, "chunks": chunks, "sha256": digest}

    @staticmethod
    def _delete_password(service: str, username: str) -> None:
        try:
            keyring.delete_password(service, username)
        except keyring.errors.PasswordDeleteError:
            pass

    def _read_service(self, service: str, suffix: str) -> str | None:
        username = self._username(suffix)
        raw = keyring.get_password(service, username)
        manifest = self._parse_manifest(raw)
        if manifest is None:
            return raw

        parts = []
        for index in range(manifest["chunks"]):
            chunk_username = f"{username}:{manifest['version']}:{index:04d}"
            chunk = keyring.get_password(service, chunk_username)
            if chunk is None:
                raise RuntimeError("Credential vault record is incomplete")
            parts.append(chunk)
        encoded = "".join(parts)
        try:
            value = base64.b64decode(encoded, validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as exc:
            raise RuntimeError("Credential vault record cannot be decoded") from exc
        digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
        if not hmac.compare_digest(digest, manifest["sha256"]):
            raise RuntimeError("Credential vault record failed its integrity check")
        return value

    def _get(self, suffix: str) -> str | None:
        value = self._read_service(KEYRING_SERVICE, suffix)
        if value is None:
            value = self._read_service(LEGACY_KEYRING_SERVICE, suffix)
            if value is not None:
                self._set(suffix, value)
        return value

    def _set(self, suffix: str, value: str) -> None:
        username = self._username(suffix)
        old_raw = keyring.get_password(KEYRING_SERVICE, username)
        old_manifest = self._parse_manifest(old_raw)
        encoded = base64.b64encode(value.encode("utf-8")).decode("ascii")
        chunks = [
            encoded[start : start + CHUNK_CHARACTERS]
            for start in range(0, len(encoded), CHUNK_CHARACTERS)
        ] or [""]
        version = secrets.token_hex(8)
        written_usernames = []
        try:
            for index, chunk in enumerate(chunks):
                chunk_username = f"{username}:{version}:{index:04d}"
                keyring.set_password(KEYRING_SERVICE, chunk_username, chunk)
                written_usernames.append(chunk_username)
            manifest = CHUNKED_CREDENTIAL_PREFIX + json.dumps(
                {
                    "version": version,
                    "chunks": len(chunks),
                    "sha256": hashlib.sha256(value.encode("utf-8")).hexdigest(),
                },
                separators=(",", ":"),
            )
            keyring.set_password(KEYRING_SERVICE, username, manifest)
        except Exception:
            for chunk_username in written_usernames:
                self._delete_password(KEYRING_SERVICE, chunk_username)
            raise

        if old_manifest is not None:
            for index in range(old_manifest["chunks"]):
                old_username = f"{username}:{old_manifest['version']}:{index:04d}"
                self._delete_password(KEYRING_SERVICE, old_username)

    async def get_tokens(self) -> OAuthToken | None:
        raw = await asyncio.to_thread(self._get, "tokens")
        return OAuthToken.model_validate_json(raw) if raw else None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        record = tokens.model_dump(mode="json")
        context = self.oauth_context
        if context is not None:
            if tokens.expires_in is not None:
                margin = min(EXPIRY_MARGIN_SECONDS, tokens.expires_in / 2)
                context.token_expiry_time = record["expires_at"] = time.time() + tokens.expires_in - margin
            for name in ("oauth_metadata", "protected_resource_metadata"):
                metadata = getattr(context, name)
                if metadata is not None:
                    record[name] = metadata.model_dump(mode="json", exclude_none=True)
        await asyncio.to_thread(self._set, "tokens", json.dumps(record))

    async def restore_context(self, context: Any) -> None:
        """Load the expiry and endpoints that the SDK does not read from storage.

        Records saved by earlier versions lack them and keep working until the provider rejects them.
        """
        self.oauth_context = context
        raw = await asyncio.to_thread(self._get, "tokens")
        record = json.loads(raw) if raw else {}
        if not record.get("refresh_token"):
            return
        if "protected_resource_metadata" in record:
            context.protected_resource_metadata = ProtectedResourceMetadata.model_validate(
                record["protected_resource_metadata"]
            )
        if "oauth_metadata" in record:
            context.oauth_metadata = OAuthMetadata.model_validate(record["oauth_metadata"])
        if "expires_at" in record:
            context.token_expiry_time = float(record["expires_at"])
        elif context.oauth_metadata is not None:
            # The age is unknown but the refresh endpoint is not: renew before use.
            context.token_expiry_time = time.time() - 1

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        raw = await asyncio.to_thread(self._get, "client")
        return OAuthClientInformationFull.model_validate_json(raw) if raw else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        await asyncio.to_thread(self._set, "client", client_info.model_dump_json())

    def clear(self) -> bool:
        """Remove every stored record and return whether there was one."""
        found = False
        for service in (KEYRING_SERVICE, LEGACY_KEYRING_SERVICE):
            for suffix in ("tokens", "client"):
                username = self._username(suffix)
                raw = keyring.get_password(service, username)
                found = found or raw is not None
                manifest = self._parse_manifest(raw)
                chunks = [f"{username}:{manifest['version']}:{index:04d}"
                          for index in range(manifest["chunks"])] if manifest is not None else []
                # The manifest goes last, so a failed removal can be retried.
                for name in (*chunks, username):
                    self._delete_password(service, name)
                    if keyring.get_password(service, name) is not None:
                        raise RuntimeError("The stored sign-in could not be removed from the credential store")
        return found


def forget_sign_in() -> dict:
    """Remove the stored sign-in; refused while a worker runs, because it holds the sign-in in memory."""
    lock = ProcessLock(data_dir() / "app.lock")
    if not lock.acquire():
        raise RuntimeError("The local worker is running; use session shutdown, then forget the sign-in")
    # A refresh in another command would save the sign-in again after it was removed.
    sign_in = ProcessLock(data_dir() / "sign-in.lock")
    try:
        if not sign_in.acquire():
            raise RuntimeError("Another GRANDE Alpha command is renewing the sign-in; try again in a moment")
        removed = CredentialTokenStorage().clear()
    finally:
        sign_in.release()
        lock.release()
    return {"stored_sign_in_removed": removed, "provider_access_revoked": False, "orders_cancelled": False}


class StoredOAuthProvider(OAuthClientProvider):
    """Let the SDK refresh a cached sign-in instead of asking for a new browser login.

    Every process of this user shares one stored sign-in, and each refresh replaces it. The lock
    covers a refresh from reading the stored token until the new one is saved. The SDK runs these
    methods inside its own lock, so one provider never holds the file for two requests at once.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._shared = ProcessLock(data_dir() / "sign-in.lock")
        self._refresh_request: Any = None

    async def _lock_sign_in(self) -> None:
        deadline = time.monotonic() + SIGN_IN_LOCK_SECONDS
        while not self._shared.acquire():
            if time.monotonic() >= deadline:
                raise TimeoutError("Another GRANDE Alpha program is still renewing the Robinhood sign-in")
            await asyncio.sleep(.05)

    async def async_auth_flow(self, request: Any) -> AsyncGenerator[Any, Any]:
        """Run the SDK's flow, and free the shared sign-in if a refresh is abandoned."""
        flow = super().async_auth_flow(request)
        refreshing = False
        try:
            outgoing = await flow.__anext__()
            while True:
                renewal = outgoing is self._refresh_request
                refreshing = refreshing or renewal
                # The SDK gives its own requests no limit. A renewal given up too early can lose the stored sign-in, so a
                # new connection waits longer for it. In an open one the shorter limits of the tools still apply.
                outgoing.extensions.setdefault("timeout", httpx.Timeout(30, read=120 if renewal else 30).as_dict())
                response = yield outgoing
                outgoing = await flow.asend(response)
        except StopAsyncIteration:
            return
        finally:
            if refreshing:
                self._shared.release()
            await flow.aclose()

    async def _initialize(self) -> None:
        await self._lock_sign_in()
        try:
            await super()._initialize()
            await self.context.storage.restore_context(self.context)
        finally:
            self._shared.release()

    async def _handle_token_response(self, response: Any) -> None:
        await self._lock_sign_in()
        try:
            await super()._handle_token_response(response)
        except OAuthTokenError as exc:
            raise LocalBrokerError("Robinhood did not accept this sign-in. It may have waited too long; connect again") from exc
        finally:
            self._shared.release()

    async def _refresh_token(self) -> Any:
        """Refresh with the stored token when another process has already rotated ours."""
        await self._lock_sign_in()
        try:
            stored = await self.context.storage.get_tokens()
            if stored is None:
                raise LocalBrokerError("The Robinhood sign-in was removed from this computer; connect again")
            if (stored.refresh_token and self.context.current_tokens is not None
                    and stored.refresh_token != self.context.current_tokens.refresh_token):
                self.context.current_tokens = stored
            self._refresh_request = await super()._refresh_token()
        except BaseException:
            self._shared.release()
            raise
        return self._refresh_request

    async def _handle_refresh_response(self, response: Any) -> bool:
        try:
            if response.status_code == 429 or response.is_server_error:
                response.raise_for_status()  # An outage: the sign-in stays valid, so the connection reopens.
            previous = self.context.current_tokens
            refreshed = await super()._handle_refresh_response(response)
            tokens = self.context.current_tokens
            if refreshed and tokens is not None and not tokens.refresh_token and previous is not None:
                # An omitted refresh token means the current one stays valid (RFC 6749 section 6).
                tokens.refresh_token = previous.refresh_token
                await self.context.storage.set_tokens(tokens)
            return refreshed
        finally:
            self._shared.release()


class OAuthCallbackServer:
    def __init__(self, port: int = CALLBACK_PORT) -> None:
        self.port = port
        self.state: str | None = None  # The open sign-in's. Nothing else can answer it.
        self.data: dict[str, Any] = {"code": None, "state": None, "error": None}
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._event = threading.Event()

    def start(self) -> None:
        callback = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                params = parse_qs(urlparse(self.path).query)
                if params.get("state") != [callback.state]:  # An older tab, its icon, or another page.
                    self.send_error(404, "Not the sign-in GRANDE Alpha is waiting for")
                    return
                if "code" in params:
                    callback.data["code"] = params["code"][0]
                    callback.data["state"] = params.get("state", [None])[0]
                    status, title = 200, "Robinhood connected"
                else:
                    callback.data["error"] = params.get("error", ["OAuth callback failed"])[0]
                    status, title = 400, "Robinhood connection failed"
                callback._event.set()
                body = (
                    "<!doctype html><html><body style='font-family:Segoe UI;background:#0c1118;color:#f3f7fb;"
                    "display:grid;place-items:center;height:100vh'><main><h1>"
                    + title
                    + "</h1><p>You can close this tab and return to GRANDE Alpha.</p></main></body></html>"
                ).encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args: Any) -> None:
                return

        class Server(ThreadingHTTPServer):
            allow_reuse_address = os.name != "nt"  # Windows would let two programs share the port.

        self._server = Server(("127.0.0.1", self.port), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def wait(self, timeout: float = SIGN_IN_SECONDS) -> tuple[str, str | None]:
        if not self._event.wait(timeout):
            raise TimeoutError("Timed out waiting for Robinhood OAuth")
        if error := self.data["error"]:
            code = f" ({error})" if re.fullmatch("[a-z_]{1,40}", error) else ""  # Never another text of a provider.
            raise LocalBrokerError("The sign-in was cancelled on Robinhood's page; connect again" if error == "access_denied"
                                   else f"Robinhood ended this sign-in with an error{code}; connect again")
        return str(self.data["code"]), self.data["state"]

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        if not self._event.is_set():
            # Release wait(), which otherwise keeps the process alive until its timeout.
            self.data["error"] = "cancelled"
            self._event.set()
        self._server = None
        self._thread = None

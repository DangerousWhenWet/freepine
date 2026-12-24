"""Passwords of SQL sources, in the system keyring (ADR-0028). Never in the file."""

from __future__ import annotations

import keyring
from keyring.errors import KeyringError

from freepine.document.model import SqlSource

SERVICE = "Freepine"


class CredentialsError(Exception):
    """The keyring cannot be used. The message is for the user."""


def account(source: SqlSource) -> str:
    """The keyring entry of a connection: the driver, user and server, not the query. For
    ODBC also the driver name and the options: a password must not go to a connection with
    other settings (#418)."""
    port = source.port or ""
    text = (
        f"{source.driver}://{source.user or ''}@{source.host or ''}:{port}/{source.database or ''}"
    )
    if source.driver == "odbc" and (source.odbc_driver or source.options):
        text += f"?driver={source.odbc_driver or ''}&options={source.options or ''}"
    return text


def needs_password(source: SqlSource) -> bool:
    """A server connection with a user name has a password, which can be empty."""
    return source.driver != "sqlite" and bool(source.user)


def get(source: SqlSource) -> str | None:
    """The stored password, or None when there is none or the keyring cannot be used."""
    try:
        return keyring.get_password(SERVICE, account(source))
    except KeyringError:
        return None


def store(source: SqlSource, password: str) -> None:
    try:
        keyring.set_password(SERVICE, account(source), password)
    except KeyringError as error:
        raise CredentialsError(f"The password cannot be saved on this computer: {error}") from error

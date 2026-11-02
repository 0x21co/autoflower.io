"""Erzeugen und Prüfen von Geheimnissen (Spec §58, ADR-0008)."""

from __future__ import annotations

from core.secrets import TOKEN_BYTES, hash_token, new_token, verify_token


def test_a_token_is_long_enough_to_be_unguessable() -> None:
    """32 Byte sind 256 Bit. Der Grund, warum ADR-0008 keinen langsamen Hash braucht:
    es gibt nichts zu erraten."""
    token = new_token()
    # `token_urlsafe` erzeugt aus 32 Byte 43 Zeichen Base64 ohne Polster.
    assert len(token) >= TOKEN_BYTES
    assert token.isascii()


def test_two_tokens_are_never_the_same() -> None:
    assert len({new_token() for _ in range(100)}) == 100


def test_a_token_verifies_against_its_hash() -> None:
    token = new_token()
    assert verify_token(token, hash_token(token))


def test_a_wrong_token_does_not_verify() -> None:
    assert not verify_token("falsch", hash_token(new_token()))


def test_the_same_token_hashes_differently_each_time() -> None:
    """Salt je Token — die Speicherform verrät nicht, dass zwei Nodes dasselbe Token
    haben."""
    token = new_token()
    assert hash_token(token) != hash_token(token)
    # Beide sind trotzdem gültig.
    assert verify_token(token, hash_token(token))


def test_the_hash_does_not_contain_the_token() -> None:
    """Der offensichtliche Fehler, und darum geprüft."""
    token = new_token()
    assert token not in hash_token(token)


def test_the_algorithm_is_part_of_the_stored_value() -> None:
    """Damit ein Wechsel des Verfahrens möglich ist, ohne alle Tokens zu entwerten."""
    assert hash_token(new_token()).startswith("sha256$")


def test_nothing_verifies_against_a_missing_hash() -> None:
    """Ein Node ohne Token darf nicht durch Weglassen des Hashes zugelassen werden."""
    assert not verify_token(new_token(), None)
    assert not verify_token(new_token(), "")


def test_an_unreadable_stored_value_does_not_verify() -> None:
    """Ein Fehler beim Lesen des Hashes darf nie zu „stimmt" führen."""
    for broken in ("kaputt", "sha256$nur-zwei-teile", "md5$salt$hash", "$$"):
        assert not verify_token("egal", broken)


def test_an_empty_token_never_verifies() -> None:
    assert not verify_token("", hash_token(new_token()))
    assert not verify_token("", "")

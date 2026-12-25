"""The sealing helper's interface without its cryptography (tests only).

For tests of what is done WITH a gallery (which one is in effect, what a change does), not of the seal itself: nothing
is encrypted, no helper process runs and no ``python3-cryptography`` is needed, so these tests run everywhere. A file
still opens only with the secret it was written with (``authentication_failed`` otherwise), as a sealed one does.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Mapping
from typing import Any

from sentinel.identity.vault import Secret, VaultError


class PlainSealer:
    def check(self) -> str:
        return "plain (no cryptography: tests only)"

    def seal(self, plaintext: bytes, secret: Secret, associated: Mapping[str, Any]) -> bytes:
        return json.dumps({"secret": secret.reveal(), "associated": dict(associated),
                           "plaintext": base64.b64encode(plaintext).decode("ascii")}).encode("ascii")

    def open(self, sealed: bytes, secret: Secret) -> tuple[dict[str, Any], bytes]:
        try:
            document = json.loads(sealed)
        except ValueError:
            raise VaultError("sealed_file_invalid") from None
        if document.get("secret") != secret.reveal():
            raise VaultError("authentication_failed")
        return document["associated"], base64.b64decode(document["plaintext"])

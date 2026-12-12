"""AcuCalyx Software Patch Integrity & Rollback Protection Engine.

Enforces asymmetric Ed25519 digital signature verification, SHA-256 digest validation,
and semantic version monotonicity (anti-downgrade guard) per FD&C Act §524B.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Optional, Tuple

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import load_pem_public_key


@dataclass(frozen=True)
class SoftwarePatchPackage:
    """Represents an incoming software update archive (.acupkg)."""
    package_id: str
    target_version: str
    build_id: str
    payload_bytes: bytes
    sha256_digest: str
    digital_signature: str


@dataclass
class PatchVerificationResult:
    """Result of patch cryptographic and version validation."""
    is_valid: bool
    signature_verified: bool
    digest_verified: bool
    monotonicity_passed: bool
    failure_reasons: list[str]


class PatchVerifier:
    """Audits software update packages via asymmetric Ed25519 signatures prior to installation."""

    VERSION_PATTERN = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)")

    def __init__(
        self,
        current_installed_version: str = "1.0.0",
        trusted_public_key: Optional[Ed25519PublicKey | bytes] = None,
        signing_private_key: Optional[Ed25519PrivateKey] = None,
    ) -> None:
        self.current_version = current_installed_version
        self._private_key: Optional[Ed25519PrivateKey] = signing_private_key

        if isinstance(trusted_public_key, Ed25519PublicKey):
            self._public_key = trusted_public_key
        elif isinstance(trusted_public_key, (bytes, bytearray)):
            raw = bytes(trusted_public_key)
            if raw.startswith(b"-----BEGIN"):
                loaded = load_pem_public_key(raw)
                if not isinstance(loaded, Ed25519PublicKey):
                    raise TypeError("trusted_public_key must be an Ed25519 public key.")
                self._public_key = loaded
            else:
                self._public_key = Ed25519PublicKey.from_public_bytes(raw)
        elif signing_private_key is not None:
            self._public_key = signing_private_key.public_key()
        else:
            # Generate an ephemeral per-instance Ed25519 keypair for local/test workflows
            # (never a hardcoded static symmetric secret).
            self._private_key = Ed25519PrivateKey.generate()
            self._public_key = self._private_key.public_key()

    def parse_semver(self, version_str: str) -> Tuple[int, int, int]:
        """Parse major, minor, patch from version string."""
        match = self.VERSION_PATTERN.match(version_str)
        if not match:
            raise ValueError(f"Invalid semantic version string: '{version_str}'")
        return int(match.group(1)), int(match.group(2)), int(match.group(3))

    def compute_sha256(self, payload: bytes) -> str:
        """Compute hexadecimal SHA-256 digest of payload bytes."""
        return hashlib.sha256(payload).hexdigest()

    def compute_signature(self, payload: bytes, build_id: str) -> str:
        """Compute Ed25519 asymmetric digital signature over payload and build ID."""
        if self._private_key is None:
            raise PermissionError("Cannot sign patch package: verifier was initialized with public verification key only.")
        msg = payload + b"|" + build_id.encode("utf-8")
        return self._private_key.sign(msg).hex()

    def verify_patch(self, patch: SoftwarePatchPackage) -> PatchVerificationResult:
        """Audit patch signature, SHA-256 digest, and version monotonicity.

        Blocks corrupted packages and prohibits downgrade attacks.
        """
        reasons: list[str] = []

        # 1. Digest Verification
        actual_digest = self.compute_sha256(patch.payload_bytes)
        digest_verified = (actual_digest == patch.sha256_digest)
        if not digest_verified:
            reasons.append(
                f"DIGEST_MISMATCH: Computed {actual_digest} does not match claimed {patch.sha256_digest}"
            )

        # 2. Asymmetric Ed25519 Digital Signature Verification
        msg = patch.payload_bytes + b"|" + patch.build_id.encode("utf-8")
        try:
            sig_bytes = bytes.fromhex(patch.digital_signature)
            self._public_key.verify(sig_bytes, msg)
            signature_verified = True
        except (ValueError, InvalidSignature):
            signature_verified = False
            reasons.append("INVALID_SIGNATURE: Asymmetric Ed25519 signature verification failed.")

        # 3. Version Monotonicity Guard (Anti-Downgrade)
        try:
            curr_v = self.parse_semver(self.current_version)
            target_v = self.parse_semver(patch.target_version)
            monotonicity_passed = (target_v >= curr_v)
            if not monotonicity_passed:
                reasons.append(
                    f"DOWNGRADE_PROHIBITED: Cannot downgrade from installed {self.current_version} "
                    f"to older version {patch.target_version}."
                )
        except ValueError as e:
            monotonicity_passed = False
            reasons.append(str(e))

        is_valid = digest_verified and signature_verified and monotonicity_passed

        return PatchVerificationResult(
            is_valid=is_valid,
            signature_verified=signature_verified,
            digest_verified=digest_verified,
            monotonicity_passed=monotonicity_passed,
            failure_reasons=reasons,
        )

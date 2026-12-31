"""Quantum-ready hash-based identity for ForgeRobo (Keccak-256 WOTS).

No Ed25519/secp256k1: elliptic-curve signatures fall to Shor; WOTS over
Keccak-256 rests only on hash preimage resistance (~128-bit post-quantum
at 256-bit output). See wots.py for parameters and honest limits.
"""
from .keccak import keccak256
from .wots import (
    QuantumIdentityRegistry,
    QuantumSigner,
    WotsKey,
    signature_from_hex,
    signature_to_hex,
    wots_verify,
)

__all__ = [
    "keccak256", "WotsKey", "wots_verify", "QuantumSigner",
    "QuantumIdentityRegistry", "signature_to_hex", "signature_from_hex",
]

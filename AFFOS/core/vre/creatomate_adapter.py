"""AFFOS-VRE-001 — Creatomate provider (FIRST adapter). Isolated behind the provider-neutral contract.

Creatomate is the preferred first provider but AFFOS is NOT hard-coupled to it: this module only wires the
generic LiveRenderClient to the Creatomate id ("creatomate") and that provider's env-var/credential name.
The real wire-contract (endpoints, signatures, response fields) is operator-supplied via config.endpoints
from CURRENT official Creatomate documentation — never hardcoded or guessed here. With no verified
EndpointSpec + transport, the provider is inert (mock resolution happens in adapter.py).
"""
from __future__ import annotations

import time
from typing import Callable, Mapping, Optional

from .client import LiveRenderClient
from .config import VreConfig
from .metering import VreMeter

PROVIDER_ID = "creatomate"


class CreatomateProvider(LiveRenderClient):
    """Creatomate-flavoured live client. Inert until an operator supplies verified endpoints + transport."""

    def __init__(self, config: VreConfig, *, transport=None, env: Optional[Mapping[str, str]] = None,
                 meter: Optional[VreMeter] = None, sleeper: Callable[[float], None] = time.sleep):
        super().__init__(config, transport=transport, env=env, meter=meter, sleeper=sleeper,
                         name=PROVIDER_ID)

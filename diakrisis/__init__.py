"""Diakrisis — an agent-to-agent firewall as an MCP gateway."""

__version__ = "0.1.0"

from .gateway import Gateway
from .store import GatewayStore

__all__ = ["Gateway", "GatewayStore", "__version__"]

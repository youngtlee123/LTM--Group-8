"""Client cho máy chủ mẫu: thư viện (client.connection) và dòng lệnh (client.cli)."""

from client.connection import ChatClient, ChatError

__all__ = ["ChatClient", "ChatError"]

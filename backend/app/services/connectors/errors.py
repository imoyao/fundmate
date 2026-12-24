# -*- coding: utf-8 -*-
"""连接器域错误（统一用户可读文案；上游报文与凭据不进异常）。"""


class ConnectorError(Exception):
    """连接器可预期失败；``user_message`` 可直接展示给用户。"""

    def __init__(self, user_message: str, *, provider: str = '', code: str = 'connector_error'):
        super().__init__(user_message)
        self.user_message = user_message
        self.provider = provider
        self.code = code


class ConnectorAuthError(ConnectorError):
    """需要用户重新扫码 / 凭据失效。"""

    def __init__(self, user_message: str, *, provider: str = '', code: str = 'auth_required'):
        super().__init__(user_message, provider=provider, code=code)


class ConnectorNotFound(ConnectorError):
    """未登记的连接器（视图层转 404/422）。"""


class LoginSessionNotFound(ConnectorError):
    """扫码会话不存在或不属于当前用户（视图层一律 404，不泄露存在性）。"""

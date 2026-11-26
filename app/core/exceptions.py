"""业务异常。

继承内置异常，使 admin.py 等已有的 `except LookupError/ValueError` 仍然有效；
API 层由 main.py 中注册的处理器统一转换为 {code, message, data} 响应。
只处理这三个子类，不会把无关的 KeyError/ValueError 误报成 404/400。
"""


class NotFoundError(LookupError):
    """资源不存在（HTTP 404）。"""


class BadRequestError(ValueError):
    """请求不合法（HTTP 400）。"""


class NicknameTakenError(BadRequestError):
    """账本内昵称已被占用（HTTP 409），携带建议昵称供客户端预填。"""

    def __init__(self, message: str, suggested: str):
        super().__init__(message)
        self.suggested = suggested


class ForbiddenError(PermissionError):
    """无权执行（HTTP 403）。"""

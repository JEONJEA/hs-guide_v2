class ApiError(Exception):
    def __init__(self, status, code, message, **extra):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra


def conflict(field, message=None):
    return ApiError(
        400,
        "QUERY_FILTER_CONFLICT",
        message or f"질문과 검색 조건의 {field} 값이 서로 다릅니다.",
        field=field,
    )

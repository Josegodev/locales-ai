LLM_HTTP_STATUS_BY_CODE = {
    "invalid_provider_model_pair": 400,
    "llm_auth_error": 401,
    "llm_model_not_available": 404,
    "llm_rate_limited": 429,
    "llm_unavailable": 503,
    "llm_network_error": 503,
    "llm_timeout": 504,
}


class LLMClientError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)

    @property
    def http_status(self) -> int:
        return LLM_HTTP_STATUS_BY_CODE.get(self.code, 502)

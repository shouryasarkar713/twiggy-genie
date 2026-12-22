class TwiggyError(Exception):
    """A refusal with a stable machine-readable code, shown to API, MCP and agent callers."""

    def __init__(self, code: str, message: str, status: int = 400, **details):
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "details": self.details}

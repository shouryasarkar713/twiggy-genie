class TwiggyError(Exception):
    """A refusal with a stable machine-readable code, shown to API, MCP and agent callers.

    `committed` marks the one kind that also wrote something meant to be kept: a request for a second confirmation."""

    committed = False

    def __init__(self, code: str, message: str, status: int = 400, **details):
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "details": self.details}

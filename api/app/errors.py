from typing import Any


class Refusal(Exception):
    """An expected 'no' from the ordering service.

    `message` is one sentence a person can read. `hint` tells an assistant what to do next.
    """

    def __init__(self, code: str, message: str, hint: str | None = None, **details: Any):
        super().__init__(message)
        self.code, self.message, self.hint, self.details = code, message, hint, details

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code, "message": self.message, "hint": self.hint, "details": self.details
        }

class MessageError(Exception):
    default_message: str | None = None

    def __init__(self, message: str | None = None) -> None:
        self.message = (
            message
            if message is not None
            else self.default_message or self.__class__.__name__
        )
        super().__init__(self.message)

    def __str__(self) -> str:
        return self.message

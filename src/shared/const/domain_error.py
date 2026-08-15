class DomainError(Exception):
    def __init__(self, message: str | None = None) -> None:
        if message is None:
            self.message = self.__class__.__name__
        else:
            self.message = message
        super().__init__(self.message)

    def __str__(self) -> str:
        return self.message

from ....infra import TodoRepo


def get_repo() -> TodoRepo:
    return TodoRepo()
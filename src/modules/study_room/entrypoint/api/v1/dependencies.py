from ....infra import CategoryRepo, RoomRepo


def get_room_repo() -> RoomRepo:
    return RoomRepo()


def get_category_repo() -> CategoryRepo:
    return CategoryRepo()

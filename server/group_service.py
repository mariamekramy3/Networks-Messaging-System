from server.repositories import (
    create_group,
    get_user_groups,
    get_conversation_members
)


def get_group_members(conversation_id: int):
    members = get_conversation_members(conversation_id)

    return members if members else None
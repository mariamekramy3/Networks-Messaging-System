# Temporary group storage until Student 2 implements the database

_groups = {}
_next_group_id = 1


def create_group(name: str, member_ids: list[int], creator_id: int):
    global _next_group_id

    if not name or not name.strip():
        return None

    if not isinstance(member_ids, list):
        return None

    # Include the creator automatically
    members = list(dict.fromkeys([creator_id] + member_ids))

    group = {
        "conversation_id": _next_group_id,
        "name": name.strip(),
        "member_ids": members
    }

    _groups[_next_group_id] = group
    _next_group_id += 1

    return group


def get_user_groups(user_id: int):
    return [
        group for group in _groups.values()
        if user_id in group["member_ids"]
    ]

def get_group_members(conversation_id: int):
    group = _groups.get(conversation_id)

    if group is None:
        return None

    return group["member_ids"]

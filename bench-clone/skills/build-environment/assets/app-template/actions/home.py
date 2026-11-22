"""Actions for the home screen: ACTIONS maps an /api/act "type" to fn(state, body), which mutates state in place.
One file per screen id, so screen builders never edit server.py. Raise ValueError for a bad request."""


def mark_done(state: dict, body: dict) -> None:
    item = next((i for i in state.get("items", []) if i["id"] == body.get("id")), None)
    if item is None:
        raise ValueError(f"unknown item {body.get('id')!r}")
    item["status"] = "done"


ACTIONS = {"mark_done": mark_done}

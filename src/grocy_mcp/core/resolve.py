"""Name-to-ID resolution for Grocy entities."""

from __future__ import annotations

from grocy_mcp.client import GrocyClient
from grocy_mcp.exceptions import GrocyResolveError


def is_numeric_id(text: str) -> bool:
    """True for plain ASCII digits. ``str.isdigit()`` is also true for characters such as
    ``'²'`` that ``int()`` cannot parse, which would crash instead of being looked up by name."""
    return text.isascii() and text.isdigit()


async def resolve_entity(
    client: GrocyClient,
    entity: str,
    name_or_id: str,
    name_field: str = "name",
    *,
    exact: bool = False,
) -> int:
    """Find the ID for a name or numeric ID.

    An exact name (ignoring case) always wins; otherwise a single partial match is accepted.
    With ``exact=True``, for anything that changes data, a partial match is refused and offered
    as a suggestion instead: "cream" must not quietly consume the ice cream.
    """
    if is_numeric_id(name_or_id):
        return int(name_or_id)

    items = await client.get_recipes() if entity == "recipes" else await client.get_objects(entity)
    query_lower = name_or_id.strip().lower()

    matches = [item for item in items if query_lower in item.get(name_field, "").lower()]

    if not matches:
        all_names = [item.get(name_field, "?") for item in items[:10]]
        suggestion = ", ".join(all_names)
        raise GrocyResolveError(
            f"No {entity} found matching '{name_or_id}'. Available: {suggestion}"
        )

    same_name = [m for m in matches if m.get(name_field, "").strip().lower() == query_lower]
    if len(same_name) == 1:
        return same_name[0]["id"]
    if len(matches) == 1 and not exact:
        return matches[0]["id"]

    if len(matches) == 1:
        match = matches[0]
        raise GrocyResolveError(
            f"No {entity} named exactly '{name_or_id}'. Did you mean "
            f"{match.get(name_field)} (ID {match['id']})? Nothing was changed."
        )

    names = [f"{m.get(name_field)} (ID {m['id']})" for m in matches]
    raise GrocyResolveError(
        f"Multiple {entity} match '{name_or_id}': {', '.join(names)}. Please be more specific."
    )


async def resolve_product(client: GrocyClient, name_or_id: str, *, exact: bool = False) -> int:
    return await resolve_entity(client, "products", name_or_id, exact=exact)


async def resolve_recipe(client: GrocyClient, name_or_id: str, *, exact: bool = False) -> int:
    return await resolve_entity(client, "recipes", name_or_id, exact=exact)


async def resolve_chore(client: GrocyClient, name_or_id: str, *, exact: bool = False) -> int:
    return await resolve_entity(client, "chores", name_or_id, exact=exact)


async def resolve_location(client: GrocyClient, name_or_id: str, *, exact: bool = False) -> int:
    return await resolve_entity(client, "locations", name_or_id, exact=exact)


async def resolve_battery(client: GrocyClient, name_or_id: str, *, exact: bool = False) -> int:
    return await resolve_entity(client, "batteries", name_or_id, exact=exact)


async def resolve_equipment(client: GrocyClient, name_or_id: str, *, exact: bool = False) -> int:
    return await resolve_entity(client, "equipment", name_or_id, exact=exact)

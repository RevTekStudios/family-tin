def recipe_permissions(recipe, tin, user_id, *, member=False, guest=False):
    """Return whether the viewer can read or edit this recipe."""
    if not recipe or not tin or recipe["tin"] != tin["id"]:
        return False, False
    contributor = tin["owner"] == user_id or member
    editor = contributor and recipe["author"] == user_id
    return editor or (not recipe["shush"] and (contributor or guest)), editor

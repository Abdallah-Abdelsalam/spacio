from django import template

register = template.Library()


@register.filter
def get_item(d, key):
    """Dictionary lookup by key, for template use."""
    if d is None:
        return []
    try:
        return d.get(key, [])
    except AttributeError:
        try:
            return d[key]
        except (KeyError, TypeError):
            return []

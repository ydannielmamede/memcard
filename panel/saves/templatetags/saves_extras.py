from django import template

register = template.Library()


@register.filter
def human_bytes(value) -> str:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    for unit in units:
        if abs(num) < 1024.0 or unit == units[-1]:
            if unit == "B":
                return f"{int(num)} B"
            return f"{num:.1f} {unit}"
        num /= 1024.0
    return f"{num:.1f} TB"


@register.filter
def get_item(mapping, key):
    if isinstance(mapping, dict):
        return mapping.get(key, 0)
    return 0


@register.filter
def display_platform(value) -> str:
    text = (value or "").strip()
    if text.lower() in {"nintendo switch", "switch"}:
        return "Recompilados"
    return text

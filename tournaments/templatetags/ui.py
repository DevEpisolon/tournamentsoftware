from django import template

register = template.Library()


@register.inclusion_tag("_avatar.html")
def avatar(player, size=""):
    """The player's picture, or their initials on a color of their own."""
    words = player.displayname.split()
    letters = "".join(w[0] for w in words[:2] if w[0].isalnum()) or "?"
    return {"player": player, "size": size, "letters": letters.upper(), "hue": player.pk * 67 % 360}

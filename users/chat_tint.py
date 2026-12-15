"""Fond des messages : pastel tiré de la photo, sinon crème du thème.

Les teintes restent très claires (forte clarté, saturation douce). Deux photos
proches reçoivent des teintes écartées pour qu’on distingue les auteurs.
"""

from __future__ import annotations

import colorsys
import logging
import math
import re

from PIL import Image, UnidentifiedImageError

logger = logging.getLogger(__name__)

# Pêche très claire, dans la famille crème / cuivre du site.
THEME_TINT = "#f6e7db"
# Assez teinté pour se lire sur le fond crème #f5f2ec, encore très clair.
PASTEL_L = 0.91
PASTEL_S = 0.82
MIN_HUE_GAP = 16.0
# Sans teinte franche (photo grise), on reste dans les chauds du thème.
NEUTRAL_HUE = 22.0

_HEX = re.compile(r"^#[0-9a-f]{6}$")
_CACHE: dict[tuple[int, str], str] = {}


def tint_for_user(user) -> str:
    """Couleur de fond des messages de cet auteur."""
    if not user or not getattr(user, "pk", None):
        return THEME_TINT
    name = _avatar_name(user)
    key = (user.pk, name)
    cached = _CACHE.get(key)
    if cached:
        return cached
    if not name:
        _CACHE[key] = THEME_TINT
        return THEME_TINT
    stored = (getattr(user, "chat_tint", "") or "").strip().lower()
    if _HEX.fullmatch(stored):
        _CACHE[key] = stored
        return stored
    tint = assign_avatar_tint(user)
    _CACHE[key] = tint
    return tint


def assign_avatar_tint(user) -> str:
    """Calcule et mémorise la teinte. Sans photo, retourne le thème."""
    _forget(getattr(user, "pk", None))
    name = _avatar_name(user)
    if not user or not name:
        return THEME_TINT
    try:
        with user.avatar.open("rb") as handle:
            img = Image.open(handle)
            img.load()
        hue = dominant_hue(img)
    except (OSError, UnidentifiedImageError, ValueError) as exc:
        logger.warning("Teinte d’avatar ignorée pour %s: %s", user.pk, exc)
        return THEME_TINT
    if hue is None:
        hue = NEUTRAL_HUE
    tint = pastel_hex(choose_hue(hue, _taken_hues(user.pk)))
    _store(user, tint)
    return tint


def clear_stored_tint(user) -> None:
    """Oublie la teinte personnelle (photo retirée)."""
    pk = getattr(user, "pk", None)
    _forget(pk)
    if not pk:
        return
    from django.contrib.auth import get_user_model

    get_user_model().objects.filter(pk=pk).update(chat_tint="")
    user.chat_tint = ""


def dominant_hue(img: Image.Image) -> float | None:
    """Teinte dominante en degrés, en ignorant le gris et le blanc."""
    small = img.convert("RGB").resize((32, 32), Image.Resampling.BOX)
    bins = [0.0] * 36
    for r, g, b in small.getdata():
        hue, light, sat = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        if light < 0.07 or light > 0.96 or sat < 0.10:
            continue
        weight = 0.35 + sat
        bins[int(hue * 36) % 36] += weight
    if max(bins) <= 0:
        return None
    peak = max(range(36), key=lambda i: bins[i])
    acc_x = acc_y = 0.0
    for delta in (-1, 0, 1):
        idx = (peak + delta) % 36
        weight = bins[idx]
        ang = math.radians((idx + 0.5) * 10)
        acc_x += math.cos(ang) * weight
        acc_y += math.sin(ang) * weight
    if acc_x == 0 and acc_y == 0:
        return None
    return (math.degrees(math.atan2(acc_y, acc_x)) + 360) % 360


def pastel_hex(hue_deg: float) -> str:
    red, green, blue = colorsys.hls_to_rgb(hue_deg / 360, PASTEL_L, PASTEL_S)
    return "#{:02x}{:02x}{:02x}".format(
        int(round(red * 255)),
        int(round(green * 255)),
        int(round(blue * 255)),
    )


def choose_hue(preferred: float, taken: list[float]) -> float:
    """Reste près de la teinte demandée, en s’écartant des teintes déjà prises."""
    preferred %= 360
    gap = MIN_HUE_GAP
    while gap >= 8:
        found = _first_free(preferred, taken, gap)
        if found is not None:
            return found
        gap -= 2
    return preferred


def hue_of_hex(value: str) -> float | None:
    if not _HEX.fullmatch(value or ""):
        return None
    red = int(value[1:3], 16) / 255
    green = int(value[3:5], 16) / 255
    blue = int(value[5:7], 16) / 255
    hue, _light, sat = colorsys.rgb_to_hls(red, green, blue)
    if sat < 0.05:
        return None
    return hue * 360


def _first_free(preferred: float, taken: list[float], gap: float) -> float | None:
    if _is_free(preferred, taken, gap):
        return preferred
    step = 8.0
    shift = step
    while shift < 360:
        for sign in (1, -1):
            cand = (preferred + sign * shift) % 360
            if _is_free(cand, taken, gap):
                return cand
        shift += step
    return None


def _is_free(hue: float, taken: list[float], gap: float) -> bool:
    return all(_hue_delta(hue, other) >= gap - 0.01 for other in taken)


def _hue_delta(a: float, b: float) -> float:
    delta = abs(a - b) % 360
    return min(delta, 360 - delta)


def _taken_hues(exclude_pk: int) -> list[float]:
    from django.contrib.auth import get_user_model

    rows = (
        get_user_model()
        .objects.exclude(pk=exclude_pk)
        .exclude(chat_tint="")
        .values_list("chat_tint", flat=True)
    )
    hues = []
    for raw in rows:
        hue = hue_of_hex((raw or "").strip().lower())
        if hue is not None:
            hues.append(hue)
    return hues


def _store(user, tint: str) -> None:
    from django.contrib.auth import get_user_model

    get_user_model().objects.filter(pk=user.pk).update(chat_tint=tint)
    user.chat_tint = tint
    name = _avatar_name(user)
    if name:
        _CACHE[(user.pk, name)] = tint


def _avatar_name(user) -> str:
    avatar = getattr(user, "avatar", None)
    if not avatar or not getattr(avatar, "name", ""):
        return ""
    return avatar.name


def _forget(user_id) -> None:
    if not user_id:
        return
    for key in [key for key in _CACHE if key[0] == user_id]:
        _CACHE.pop(key, None)

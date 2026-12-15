"""Petite photo de profil : recadrée, ré-encodée, servie aux musiciens."""

from __future__ import annotations

import uuid
from io import BytesIO

from django.core.files.base import ContentFile
from django.urls import reverse
from PIL import Image, ImageOps, UnidentifiedImageError

AVATAR_PX = 128
AVATAR_MAX_BYTES = 5 * 1024 * 1024


def avatar_url(user) -> str:
    """URL authentifiée, vide s’il n’y a pas de photo."""
    if not user or not getattr(user, "avatar", None) or not user.avatar.name:
        return ""
    try:
        rev = int(user.avatar.storage.get_modified_time(user.avatar.name).timestamp())
    except Exception:
        rev = int(getattr(user, "pk", 0) or 0)
    return reverse("account_avatar", kwargs={"user_id": user.pk}) + f"?v={rev}"


def prepare_avatar(uploaded) -> ContentFile:
    size = getattr(uploaded, "size", None)
    if size is not None and size > AVATAR_MAX_BYTES:
        raise ValueError("Photo trop lourde (5 Mo maximum).")
    raw = uploaded.read()
    if len(raw) > AVATAR_MAX_BYTES:
        raise ValueError("Photo trop lourde (5 Mo maximum).")
    if not raw:
        raise ValueError("Fichier vide.")
    try:
        probe = Image.open(BytesIO(raw))
        probe.verify()
        img = Image.open(BytesIO(raw))
        img.load()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValueError("Choisissez une photo JPEG, PNG ou WebP.") from exc
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA")
    width, height = img.size
    side = min(width, height)
    if side < 1:
        raise ValueError("Image trop petite.")
    left = (width - side) // 2
    top = (height - side) // 2
    img = img.crop((left, top, left + side, top + side))
    img = img.resize((AVATAR_PX, AVATAR_PX), Image.Resampling.LANCZOS)
    if img.mode == "RGBA":
        flat = Image.new("RGB", img.size, (255, 255, 255))
        flat.paste(img, mask=img.getchannel("A"))
        img = flat
    else:
        img = img.convert("RGB")
    out = BytesIO()
    img.save(out, format="WEBP", quality=80, method=4)
    return ContentFile(out.getvalue())


def save_avatar(user, uploaded) -> str:
    content = prepare_avatar(uploaded)
    if user.avatar:
        user.avatar.delete(save=False)
    # Nom imprévisible : le fichier ne doit pas être devinable sous /media/.
    name = f"u{user.pk}-{uuid.uuid4().hex[:12]}.webp"
    user.avatar.save(name, content, save=True)
    from users.chat_tint import assign_avatar_tint

    assign_avatar_tint(user)
    return avatar_url(user)


def clear_avatar(user) -> None:
    if user.avatar:
        user.avatar.delete(save=False)
    user.avatar = ""
    user.chat_tint = ""
    user.save(update_fields=["avatar", "chat_tint"])
    from users.chat_tint import clear_stored_tint

    clear_stored_tint(user)

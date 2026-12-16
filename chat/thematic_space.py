"""Espace fichiers des salons thématiques : dépôt, notes, étiquettes, #mots."""

from __future__ import annotations

import re
import unicodedata

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import Avg, Count, Exists, OuterRef, Q, Subquery
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from chat.models import (
    ChatAttachment,
    ChatMessage,
    ChatMessageTag,
    ChatRoom,
    ThematicDocument,
    ThematicDocumentRating,
    ThematicDocumentTag,
    ThematicTag,
)
from chat.services import (
    _reject_oversized_chat_file,
    _validate_chat_file,
    is_thematic_room,
    post_message,
    user_can_access_room,
)

User = get_user_model()

# Jeton #mot : le # est en tête du mot (pas forcément en début de message).
# Garder la même règle dans formatBodyHtml (chat/static/chat/room.js).
HASHTAG_RE = re.compile(
    r"(?<![\w#/])#([^\W\d_][\w-]{0,40})",
    re.UNICODE,
)
_TAG_SPLIT_RE = re.compile(r"[,;\s]+")


def tag_slug(raw: str) -> str:
    """Slug ASCII partagé par #Répétition et #repetition."""
    text = unicodedata.normalize("NFKC", raw or "").strip().casefold()
    return slugify(text)[:80]


def normalize_tag_label(raw: str) -> str:
    text = unicodedata.normalize("NFKC", raw or "").strip()
    text = re.sub(r"\s+", " ", text)
    return text[:80]


def get_or_create_tag(raw: str) -> ThematicTag | None:
    label = normalize_tag_label(raw.lstrip("#") if raw else "")
    slug = tag_slug(label)
    if not slug or not label:
        return None
    try:
        tag, _created = ThematicTag.objects.get_or_create(
            slug=slug,
            defaults={"label": label},
        )
    except IntegrityError:
        tag = ThematicTag.objects.get(slug=slug)
    return tag


def parse_tag_list(raw: str) -> list[ThematicTag]:
    tags: list[ThematicTag] = []
    seen: set[int] = set()
    for part in _TAG_SPLIT_RE.split(raw or ""):
        token = part.strip().lstrip("#").strip()
        if not token:
            continue
        tag = get_or_create_tag(token)
        if tag is None or tag.pk in seen:
            continue
        seen.add(tag.pk)
        tags.append(tag)
    return tags


def sync_message_tags(message: ChatMessage) -> None:
    """Aligne les #mots du corps. Les messages supprimés ou système sortent de l’index."""
    if message.is_deleted or message.kind != ChatMessage.Kind.NORMAL:
        ChatMessageTag.objects.filter(message=message).delete()
        return
    wanted: list[ThematicTag] = []
    seen: set[int] = set()
    for token in HASHTAG_RE.findall(message.body or ""):
        tag = get_or_create_tag(token)
        if tag is None or tag.pk in seen:
            continue
        seen.add(tag.pk)
        wanted.append(tag)
    ChatMessageTag.objects.filter(message=message).exclude(
        tag_id__in=[tag.pk for tag in wanted]
    ).delete()
    existing = set(
        ChatMessageTag.objects.filter(message=message).values_list("tag_id", flat=True)
    )
    ChatMessageTag.objects.bulk_create(
        [
            ChatMessageTag(message=message, tag=tag)
            for tag in wanted
            if tag.pk not in existing
        ]
    )


def list_accessible_thematic_rooms(user) -> list[dict]:
    """Salons thématiques où l’utilisateur peut déposer un fichier."""
    if not getattr(user, "is_authenticated", False):
        return []
    qs = ChatRoom.objects.filter(kind=ChatRoom.Kind.THEMATIC, is_active=True)
    if not (user.is_staff or user.is_superuser):
        qs = qs.filter(
            memberships__user=user,
            memberships__left_at__isnull=True,
        )
    return [
        {"id": room.pk, "title": room.title}
        for room in qs.distinct().order_by("title", "pk")
    ]


def visible_rooms(user):
    """Salons dont le lecteur peut voir messages et fichiers."""
    qs = ChatRoom.objects.filter(is_active=True)
    if not getattr(user, "is_authenticated", False):
        return qs.none()
    if user.is_staff or user.is_superuser:
        hidden_private = ChatRoom.objects.filter(
            kind=ChatRoom.Kind.EVENT,
            event__isnull=True,
        ).exclude(
            memberships__user=user,
            memberships__left_at__isnull=True,
        )
        return qs.exclude(pk__in=hidden_private.values("pk"))
    return qs.filter(
        memberships__user=user,
        memberships__left_at__isnull=True,
    ).exclude(kind=ChatRoom.Kind.STAFF).distinct()


def _actor_name(user) -> str:
    name = (user.get_full_name() or user.username or "").strip()
    return name or "Quelqu’un"


def _link_label(name: str) -> str:
    label = re.sub(r"\s+", " ", name or "fichier").strip()
    label = label.replace("[", "").replace("]", "")
    return (label or "fichier")[:180]


def _post_deposit_notice(doc: ThematicDocument, actor) -> None:
    url = reverse("chat:thematic_document_file", kwargs={"pk": doc.pk})
    body = (
        f"{_actor_name(actor)} a déposé [{_link_label(doc.original_name)}]"
        f"({url}) dans l’espace."
    )
    post_message(
        room=doc.room,
        author=None,
        body=body,
        kind=ChatMessage.Kind.SYSTEM,
    )


def set_document_tags(doc: ThematicDocument, raw: str) -> list[ThematicTag]:
    tags = parse_tag_list(raw)
    ThematicDocumentTag.objects.filter(document=doc).exclude(
        tag_id__in=[tag.pk for tag in tags]
    ).delete()
    existing = set(
        ThematicDocumentTag.objects.filter(document=doc).values_list("tag_id", flat=True)
    )
    ThematicDocumentTag.objects.bulk_create(
        [
            ThematicDocumentTag(document=doc, tag=tag)
            for tag in tags
            if tag.pk not in existing
        ]
    )
    return tags


def user_can_delete_document(user, doc: ThematicDocument) -> bool:
    if not getattr(user, "is_authenticated", False):
        return False
    if user.is_staff or user.is_superuser:
        return True
    return doc.uploaded_by_id == user.pk


@transaction.atomic
def deposit_thematic_document(*, room: ChatRoom, user, uploaded_file, tags_raw: str = ""):
    if not is_thematic_room(room) or not room.is_active:
        raise ValueError("Cet espace n’existe pas.")
    if not user_can_access_room(user, room):
        raise ValueError("Vous n’avez pas accès à cet espace.")
    if uploaded_file is None:
        raise ValueError("Choisissez un fichier.")
    max_bytes = getattr(settings, "CHAT_ATTACHMENT_MAX_BYTES", 20 * 1024 * 1024)
    _reject_oversized_chat_file(uploaded_file, max_bytes)
    _ext, content_type = _validate_chat_file(uploaded_file)
    name = (getattr(uploaded_file, "name", "") or "fichier")[:255]
    doc = ThematicDocument.objects.create(
        room=room,
        file=uploaded_file,
        original_name=name,
        content_type=content_type,
        size=int(getattr(uploaded_file, "size", 0) or 0),
        uploaded_by=user,
    )
    set_document_tags(doc, tags_raw)
    _post_deposit_notice(doc, user)
    return doc


@transaction.atomic
def send_attachment_to_space(
    *,
    attachment: ChatAttachment,
    target_room: ChatRoom,
    user,
    tags_raw: str = "",
) -> tuple[ThematicDocument, bool]:
    """Copie une pièce jointe vers un espace. (document, créé)."""
    message = attachment.message
    if message is None or message.is_deleted or not message.room.is_active:
        raise ValueError("Ce message n’est plus disponible.")
    if not user_can_access_room(user, message.room):
        raise ValueError("Vous n’avez pas accès à ce fichier.")
    if not is_thematic_room(target_room) or not target_room.is_active:
        raise ValueError("Choisissez un salon thématique.")
    if not user_can_access_room(user, target_room):
        raise ValueError("Vous n’avez pas accès à cet espace.")

    existing = (
        ThematicDocument.objects.filter(room=target_room, source_attachment=attachment)
        .order_by("pk")
        .first()
    )
    if existing is not None:
        return existing, False

    if not attachment.file:
        raise ValueError("Fichier introuvable.")
    try:
        with attachment.file.open("rb") as handle:
            payload = handle.read()
    except OSError as exc:
        raise ValueError("Fichier introuvable.") from exc
    name = (attachment.original_name or "fichier")[:255]
    try:
        doc = ThematicDocument.objects.create(
            room=target_room,
            file=ContentFile(payload, name=name),
            original_name=name,
            content_type=attachment.content_type or "",
            size=int(attachment.size or len(payload)),
            uploaded_by=user,
            source_message=message,
            source_attachment=attachment,
        )
    except IntegrityError:
        existing = ThematicDocument.objects.get(
            room=target_room, source_attachment=attachment
        )
        return existing, False
    set_document_tags(doc, tags_raw)
    _post_deposit_notice(doc, user)
    return doc, True


def set_document_rating(doc: ThematicDocument, user, stars: int) -> ThematicDocumentRating:
    if not user_can_access_room(user, doc.room):
        raise ValueError("Vous n’avez pas accès à cet espace.")
    try:
        stars = int(stars)
    except (TypeError, ValueError):
        stars = 0
    if stars < 1 or stars > 5:
        raise ValueError("La note doit être entre 1 et 5.")
    rating, _created = ThematicDocumentRating.objects.update_or_create(
        document=doc,
        user=user,
        defaults={"stars": stars},
    )
    return rating


def delete_thematic_document(doc: ThematicDocument, user) -> None:
    if not user_can_delete_document(user, doc):
        raise ValueError("Vous ne pouvez pas retirer ce fichier.")
    if doc.file:
        doc.file.delete(save=False)
    doc.delete()


def _file_type_q(file_type: str) -> Q:
    image = Q(content_type__startswith="image/") & ~Q(content_type="image/svg+xml")
    pdf = Q(content_type="application/pdf") | Q(original_name__iendswith=".pdf")
    audio = Q(content_type__startswith="audio/")
    if file_type == "image":
        return image
    if file_type == "pdf":
        return pdf
    if file_type == "audio":
        return audio
    if file_type == "other":
        return ~(image | pdf | audio)
    return Q()


def _fmt_avg(value) -> str:
    if value is None:
        return ""
    return f"{float(value):.1f}".replace(".", ",")


def _fmt_size(n: int) -> str:
    n = int(n or 0)
    if n < 1024:
        return f"{n} o"
    if n < 1024 * 1024:
        return f"{round(n / 1024)} Ko"
    return f"{n / (1024 * 1024):.1f} Mo".replace(".", ",")


def _person_name(user) -> str:
    if user is None:
        return "Compte supprimé"
    return (user.get_full_name() or user.username or "").strip() or "Compte supprimé"


def message_permalink(message: ChatMessage) -> str:
    url = reverse("chat:room", kwargs={"room_id": message.room_id})
    if message.thread_event_id:
        return f"{url}?thread={message.thread_event_id}&msg={message.pk}"
    return f"{url}?msg={message.pk}"


def _document_payload(doc: ThematicDocument, *, include_room: bool = False) -> dict:
    tags = []
    for link in doc.doc_tags.all():
        tag = link.tag
        tags.append({"slug": tag.slug, "label": tag.label})
    tags.sort(key=lambda item: (item["label"].casefold(), item["slug"]))
    avg = getattr(doc, "avg_stars", None)
    count = int(getattr(doc, "rating_count", 0) or 0)
    my_stars = getattr(doc, "my_stars", None)
    source_label = ""
    source_url = ""
    source = getattr(doc, "source_message", None)
    if source is not None and source.deleted_at is None:
        if source.room_id != doc.room_id:
            source_label = f"Depuis « {source.room.title} »"
        else:
            source_label = "Message d’origine"
        source_url = message_permalink(source)
    payload = {
        "id": doc.pk,
        "name": doc.original_name,
        "url": reverse("chat:thematic_document_file", kwargs={"pk": doc.pk}),
        "is_image": doc.is_image,
        "is_pdf": doc.is_pdf,
        "size_label": _fmt_size(doc.size),
        "author_name": _person_name(doc.uploaded_by),
        "created_label": timezone.localtime(doc.created_at).strftime("%d/%m/%Y"),
        "avg_label": _fmt_avg(avg),
        "rating_count": count,
        "my_stars": int(my_stars) if my_stars else 0,
        "tags": tags,
        "tags_text": " ".join(item["label"] for item in tags),
        "source_label": source_label,
        "source_url": source_url,
        "can_delete": False,
    }
    if include_room:
        payload["room_id"] = doc.room_id
        payload["room_title"] = doc.room.title
        payload["space_url"] = reverse("chat:thematic_space", kwargs={"room_id": doc.room_id})
    return payload


def _annotated_documents(qs, user):
    mine = ThematicDocumentRating.objects.filter(
        document_id=OuterRef("pk"),
        user_id=user.pk,
    ).values("stars")[:1]
    return qs.annotate(
        avg_stars=Avg("ratings__stars"),
        rating_count=Count("ratings", distinct=True),
        my_stars=Subquery(mine),
    )


def filter_space_documents(
    room: ChatRoom,
    user,
    *,
    q: str = "",
    tag_slugs: list[str] | None = None,
    min_stars: int = 0,
    file_type: str = "",
    author_id: int = 0,
) -> dict:
    base = ThematicDocument.objects.filter(room=room)
    has_any = base.exists()
    tag_choices = list(
        ThematicTag.objects.filter(document_links__document__room=room)
        .distinct()
        .order_by("label", "slug")
    )
    authors = list(
        User.objects.filter(thematic_documents__room=room)
        .distinct()
        .order_by("last_name", "first_name", "username")
    )
    qs = _annotated_documents(base, user)
    text = (q or "").strip()[:80]
    if text:
        qs = qs.filter(original_name__icontains=text)
    slugs = []
    for raw in tag_slugs or []:
        slug = tag_slug(raw)
        if slug and slug not in slugs:
            slugs.append(slug)
    for slug in slugs:
        qs = qs.filter(
            Exists(
                ThematicDocumentTag.objects.filter(
                    document_id=OuterRef("pk"),
                    tag__slug=slug,
                )
            )
        )
    if min_stars in {1, 2, 3, 4, 5}:
        qs = qs.filter(avg_stars__gte=min_stars)
    if file_type in {"image", "pdf", "audio", "other"}:
        qs = qs.filter(_file_type_q(file_type))
    author_ids = {author.pk for author in authors}
    if author_id and author_id in author_ids:
        qs = qs.filter(uploaded_by_id=author_id)
    else:
        author_id = 0
    docs = list(
        qs.select_related("uploaded_by", "source_message", "source_message__room")
        .prefetch_related("doc_tags__tag")
        .order_by("-created_at", "-pk")
    )
    cards = []
    for doc in docs:
        card = _document_payload(doc)
        card["can_delete"] = user_can_delete_document(user, doc)
        cards.append(card)
    return {
        "documents": cards,
        "has_any": has_any,
        "tag_choices": [{"slug": tag.slug, "label": tag.label} for tag in tag_choices],
        "authors": [{"id": author.pk, "name": _person_name(author)} for author in authors],
        "q": text,
        "tag_slugs": slugs,
        "min_stars": min_stars if min_stars in {1, 2, 3, 4, 5} else 0,
        "file_type": file_type if file_type in {"image", "pdf", "audio", "other"} else "",
        "author_id": author_id,
    }


def tag_page_context(tag: ThematicTag, user) -> dict:
    rooms = visible_rooms(user)
    docs = list(
        _annotated_documents(
            ThematicDocument.objects.filter(room__in=rooms).filter(
                Exists(
                    ThematicDocumentTag.objects.filter(
                        document_id=OuterRef("pk"),
                        tag=tag,
                    )
                )
            ),
            user,
        )
        .select_related("uploaded_by", "room", "source_message", "source_message__room")
        .prefetch_related("doc_tags__tag")
        .order_by("-created_at", "-pk")
    )
    files = []
    for doc in docs:
        card = _document_payload(doc, include_room=True)
        card["can_delete"] = user_can_delete_document(user, doc)
        files.append(card)
    messages = list(
        ChatMessage.objects.filter(
            deleted_at__isnull=True,
            room__in=rooms,
            hashtags__tag=tag,
            kind=ChatMessage.Kind.NORMAL,
        )
        .select_related("author", "room")
        .order_by("-created_at", "-pk")[:80]
    )
    rows = []
    for message in messages:
        body = (message.body or "").strip().replace("\n", " ")
        if len(body) > 180:
            body = body[:177].rstrip() + "…"
        rows.append(
            {
                "id": message.pk,
                "body": body,
                "author_name": _person_name(message.author),
                "room_title": message.room.title,
                "url": message_permalink(message),
                "created_label": timezone.localtime(message.created_at).strftime("%d/%m/%Y"),
            }
        )
    return {"tag": tag, "files": files, "tag_messages": rows}

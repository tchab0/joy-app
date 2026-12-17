from __future__ import annotations

import uuid
from pathlib import Path

from django.conf import settings
from django.db import models
from django.utils import timezone


class ChatRoom(models.Model):
    class Kind(models.TextChoices):
        ORCHESTRA = "orchestra", "Orchestre"
        REHEARSALS = "rehearsals", "Répétitions"
        EVENT = "event", "Événement"
        THEMATIC = "thematic", "Thématique"
        PIECE = "piece", "Morceau"
        STAFF = "staff", "Staff"
        SECTION = "section", "Pupitre"

    kind = models.CharField(
        "Type",
        max_length=20,
        choices=Kind.choices,
        db_index=True,
    )
    title = models.CharField("Titre", max_length=200)
    section_key = models.CharField(
        "Clé pupitre",
        max_length=40,
        blank=True,
        default="",
        db_index=True,
        help_text="Identifiant stable du salon pupitre (ex. sax, trompettes).",
    )
    event = models.OneToOneField(
        "events.Event",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="chat_room",
        verbose_name="Événement",
    )
    piece = models.OneToOneField(
        "repertoire.Piece",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="chat_room",
        verbose_name="Morceau",
    )
    is_active = models.BooleanField("Actif", default=True)
    created_at = models.DateTimeField("Créé le", auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "salon"
        verbose_name_plural = "salons"
        constraints = [
            models.UniqueConstraint(
                fields=["kind"],
                condition=models.Q(kind="orchestra"),
                name="unique_orchestra_chat_room",
            ),
            models.UniqueConstraint(
                fields=["kind"],
                condition=models.Q(kind="rehearsals"),
                name="unique_rehearsals_chat_room",
            ),
            models.UniqueConstraint(
                fields=["kind"],
                condition=models.Q(kind="staff"),
                name="unique_staff_chat_room",
            ),
            models.UniqueConstraint(
                fields=["section_key"],
                condition=models.Q(kind="section") & ~models.Q(section_key=""),
                name="unique_section_chat_room_key",
            ),
        ]

    def __str__(self) -> str:
        return self.title

    @property
    def channel_group(self) -> str:
        return f"chat.room.{self.pk}"


class ChatMembership(models.Model):
    room = models.ForeignKey(
        ChatRoom,
        on_delete=models.CASCADE,
        related_name="memberships",
        verbose_name="Salon",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="chat_memberships",
        verbose_name="Utilisateur",
    )
    subscribed = models.BooleanField(
        "Alertes",
        default=True,
        help_text="Reçoit les alertes (push ou e-mail) des nouveaux messages.",
    )
    notify_frequency_override = models.CharField(
        "Fréquence (salon)",
        max_length=20,
        blank=True,
        default="",
        help_text="Vide = suivre le défaut. « realtime » ou « daily » pour forcer.",
    )
    notify_digest_hour = models.PositiveSmallIntegerField(
        "Heure du récap (salon)",
        null=True,
        blank=True,
    )
    notify_digest_last_sent_at = models.DateTimeField(
        "Dernier récap (salon)",
        null=True,
        blank=True,
    )
    joined_at = models.DateTimeField("Rejoint le", auto_now_add=True)
    left_at = models.DateTimeField("Quitté le", null=True, blank=True)
    last_read_at = models.DateTimeField("Dernière lecture", null=True, blank=True)
    last_digested_message_id = models.PositiveBigIntegerField(
        "Dernier message digéré",
        default=0,
        help_text="ID du dernier message inclus dans un digest d’alertes.",
    )

    class Meta:
        ordering = ["room_id", "user_id"]
        verbose_name = "appartenance salon"
        verbose_name_plural = "appartenances salon"
        constraints = [
            models.UniqueConstraint(
                fields=["room", "user"],
                name="unique_chat_membership",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user} @ {self.room}"

    @property
    def is_active_member(self) -> bool:
        return self.left_at is None

    def leave(self) -> None:
        if self.left_at is None:
            self.left_at = timezone.now()
            self.subscribed = False
            self.save(update_fields=["left_at", "subscribed"])

    def rejoin(self, *, subscribed: bool | None = None) -> None:
        self.left_at = None
        if subscribed is not None:
            self.subscribed = subscribed
        self.save(
            update_fields=["left_at", "subscribed"]
            if subscribed is not None
            else ["left_at"]
        )


class ChatMessage(models.Model):
    class Kind(models.TextChoices):
        NORMAL = "normal", "Message"
        POLL_LAUNCH = "poll_launch", "Lancement de sondage"
        SYSTEM = "system", "Système"

    room = models.ForeignKey(
        ChatRoom,
        on_delete=models.CASCADE,
        related_name="messages",
        verbose_name="Salon",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="chat_messages",
        verbose_name="Auteur",
    )
    kind = models.CharField(
        "Type",
        max_length=20,
        choices=Kind.choices,
        default=Kind.NORMAL,
        db_index=True,
    )
    body = models.TextField("Message", blank=True)
    related_proposal = models.ForeignKey(
        "planning.DateProposal",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="chat_messages",
        verbose_name="Sondage lié",
    )
    thread_event = models.ForeignKey(
        "events.Event",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="chat_thread_messages",
        verbose_name="Fil répétition",
        help_text="Dans le salon Répétitions : messages rattachés à une date.",
    )
    reply_to = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="replies",
        verbose_name="Réponse à",
    )
    created_at = models.DateTimeField("Envoyé le", auto_now_add=True, db_index=True)
    edited_at = models.DateTimeField("Modifié le", null=True, blank=True)
    deleted_at = models.DateTimeField("Supprimé le", null=True, blank=True)

    class Meta:
        ordering = ["created_at"]
        verbose_name = "message"
        verbose_name_plural = "messages"
        indexes = [
            models.Index(
                fields=["room", "created_at"],
                name="chat_msg_room_created_idx",
            ),
            models.Index(
                fields=["room", "deleted_at", "created_at"],
                name="chat_msg_room_del_created_idx",
            ),
            models.Index(
                fields=["room", "thread_event", "created_at"],
                name="chat_msg_thread_created_idx",
            ),
        ]

    def __str__(self) -> str:
        preview = (self.body or "")[:40]
        return f"#{self.pk} {preview}"

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None

    @property
    def is_highlight(self) -> bool:
        return self.kind == self.Kind.POLL_LAUNCH


def chat_attachment_upload_to(instance: "ChatAttachment", filename: str) -> str:
    ext = Path(filename or "").suffix.lower()[:16]
    if ext not in {
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".webp",
        ".pdf",
        ".mp3",
        ".wav",
        ".ogg",
        ".m4a",
        ".mp4",
        ".webm",
        ".txt",
        ".doc",
        ".docx",
    }:
        ext = ""
    return f"chat/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{ext}"


class ChatAttachment(models.Model):
    message = models.ForeignKey(
        ChatMessage,
        on_delete=models.CASCADE,
        related_name="attachments",
        verbose_name="Message",
    )
    file = models.FileField("Fichier", upload_to=chat_attachment_upload_to)
    original_name = models.CharField("Nom original", max_length=255)
    content_type = models.CharField("Type MIME", max_length=120, blank=True)
    size = models.PositiveBigIntegerField("Taille (octets)", default=0)
    created_at = models.DateTimeField("Ajouté le", auto_now_add=True)

    class Meta:
        ordering = ["id"]
        verbose_name = "pièce jointe"
        verbose_name_plural = "pièces jointes"

    def __str__(self) -> str:
        return self.original_name

    @property
    def is_image(self) -> bool:
        ct = (self.content_type or "").lower()
        if not ct.startswith("image/"):
            return False
        # Never treat SVG as displayable image (XSS vector).
        return ct != "image/svg+xml"

    @property
    def is_pdf(self) -> bool:
        ct = (self.content_type or "").lower()
        if ct == "application/pdf":
            return True
        name = (self.original_name or "").lower()
        return name.endswith(".pdf")


class ChatMessageReaction(models.Model):
    """
    Réaction d'un participant sur un message.
    - up : pouce levé (compteur visible pour tous)
    - down : pouce baissé (masque le message uniquement pour l'auteur de la réaction)
    """

    class Value(models.TextChoices):
        UP = "up", "Pouce levé"
        DOWN = "down", "Pouce baissé"

    message = models.ForeignKey(
        ChatMessage,
        on_delete=models.CASCADE,
        related_name="reactions",
        verbose_name="Message",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="chat_reactions",
        verbose_name="Utilisateur",
    )
    value = models.CharField(
        "Réaction",
        max_length=8,
        choices=Value.choices,
        db_index=True,
    )
    created_at = models.DateTimeField("Créé le", auto_now_add=True)
    updated_at = models.DateTimeField("Modifié le", auto_now=True)

    class Meta:
        verbose_name = "réaction chat"
        verbose_name_plural = "réactions chat"
        constraints = [
            models.UniqueConstraint(
                fields=["message", "user"],
                name="unique_chat_message_reaction",
            ),
        ]
        indexes = [
            models.Index(
                fields=["message", "value"],
                name="chat_react_msg_value_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} {self.value} on #{self.message_id}"


class ChatMessagePin(models.Model):
    """
    Message épinglé pour tout le salon.
    Une seule épingle par message ; la liste est partagée par les membres.
    """

    message = models.OneToOneField(
        ChatMessage,
        on_delete=models.CASCADE,
        related_name="pin",
        verbose_name="Message",
    )
    room = models.ForeignKey(
        ChatRoom,
        on_delete=models.CASCADE,
        related_name="pins",
        verbose_name="Salon",
    )
    pinned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="chat_pins",
        verbose_name="Épinglé par",
    )
    created_at = models.DateTimeField("Épinglé le", auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "message épinglé"
        verbose_name_plural = "messages épinglés"
        indexes = [
            models.Index(
                fields=["room", "created_at"],
                name="chat_pin_room_created_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"pin #{self.message_id} in room #{self.room_id}"


def thematic_document_upload_to(instance: "ThematicDocument", filename: str) -> str:
    ext = Path(filename or "").suffix.lower()[:16]
    if ext not in {
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".webp",
        ".pdf",
        ".mp3",
        ".wav",
        ".ogg",
        ".m4a",
        ".mp4",
        ".webm",
        ".txt",
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".ppt",
        ".pptx",
        ".odt",
        ".ods",
        ".zip",
    }:
        ext = ""
    return f"chat/espaces/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{ext}"


class ThematicTag(models.Model):
    """Étiquette partagée (fichiers d’espace et #mots des messages)."""

    slug = models.SlugField("Identifiant", max_length=80, unique=True)
    label = models.CharField("Libellé", max_length=80)
    created_at = models.DateTimeField("Créée le", auto_now_add=True)

    class Meta:
        ordering = ["label", "slug"]
        verbose_name = "étiquette"
        verbose_name_plural = "étiquettes"

    def __str__(self) -> str:
        return self.label or self.slug


class ThematicDocument(models.Model):
    """Fichier déposé dans l’espace d’un salon thématique."""

    room = models.ForeignKey(
        ChatRoom,
        on_delete=models.CASCADE,
        related_name="thematic_documents",
        verbose_name="Salon",
    )
    file = models.FileField("Fichier", upload_to=thematic_document_upload_to)
    original_name = models.CharField("Nom original", max_length=255)
    content_type = models.CharField("Type MIME", max_length=120, blank=True)
    size = models.PositiveBigIntegerField("Taille (octets)", default=0)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="thematic_documents",
        verbose_name="Déposé par",
    )
    source_message = models.ForeignKey(
        ChatMessage,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="space_documents",
        verbose_name="Message d’origine",
    )
    source_attachment = models.ForeignKey(
        ChatAttachment,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="space_copies",
        verbose_name="Pièce jointe d’origine",
    )
    created_at = models.DateTimeField("Déposé le", auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "fichier d’espace"
        verbose_name_plural = "fichiers d’espace"
        constraints = [
            models.UniqueConstraint(
                fields=["room", "source_attachment"],
                condition=models.Q(source_attachment__isnull=False),
                name="uniq_thematic_doc_source_att",
            ),
        ]
        indexes = [
            models.Index(
                fields=["room", "created_at"],
                name="chat_space_room_created_idx",
            ),
        ]

    def __str__(self) -> str:
        return self.original_name

    @property
    def is_image(self) -> bool:
        ct = (self.content_type or "").lower()
        if not ct.startswith("image/"):
            return False
        return ct != "image/svg+xml"

    @property
    def is_pdf(self) -> bool:
        ct = (self.content_type or "").lower()
        if ct == "application/pdf":
            return True
        name = (self.original_name or "").lower()
        return name.endswith(".pdf")


class ThematicDocumentTag(models.Model):
    document = models.ForeignKey(
        ThematicDocument,
        on_delete=models.CASCADE,
        related_name="doc_tags",
        verbose_name="Fichier",
    )
    tag = models.ForeignKey(
        ThematicTag,
        on_delete=models.CASCADE,
        related_name="document_links",
        verbose_name="Étiquette",
    )

    class Meta:
        verbose_name = "étiquette de fichier"
        verbose_name_plural = "étiquettes de fichier"
        constraints = [
            models.UniqueConstraint(
                fields=["document", "tag"],
                name="uniq_thematic_doc_tag",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tag} @ {self.document_id}"


class ThematicDocumentRating(models.Model):
    document = models.ForeignKey(
        ThematicDocument,
        on_delete=models.CASCADE,
        related_name="ratings",
        verbose_name="Fichier",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="thematic_document_ratings",
        verbose_name="Musicien",
    )
    stars = models.PositiveSmallIntegerField("Étoiles")
    updated_at = models.DateTimeField("Modifiée le", auto_now=True)

    class Meta:
        verbose_name = "note de fichier"
        verbose_name_plural = "notes de fichier"
        constraints = [
            models.UniqueConstraint(
                fields=["document", "user"],
                name="uniq_thematic_doc_rating",
            ),
            models.CheckConstraint(
                condition=models.Q(stars__gte=1, stars__lte=5),
                name="thematic_rating_stars_1_5",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} {self.stars}★ #{self.document_id}"


class ChatMessageTag(models.Model):
    """#mot repéré dans un message, pour la page étiquette."""

    message = models.ForeignKey(
        ChatMessage,
        on_delete=models.CASCADE,
        related_name="hashtags",
        verbose_name="Message",
    )
    tag = models.ForeignKey(
        ThematicTag,
        on_delete=models.CASCADE,
        related_name="message_links",
        verbose_name="Étiquette",
    )

    class Meta:
        verbose_name = "étiquette de message"
        verbose_name_plural = "étiquettes de message"
        constraints = [
            models.UniqueConstraint(
                fields=["message", "tag"],
                name="uniq_chat_message_tag",
            ),
        ]
        indexes = [
            models.Index(fields=["tag", "message"], name="chat_msg_tag_idx"),
        ]

    def __str__(self) -> str:
        return f"#{self.tag_id} msg {self.message_id}"

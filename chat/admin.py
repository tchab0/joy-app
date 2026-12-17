from django.contrib import admin

from chat.models import (
    ChatAttachment,
    ChatMembership,
    ChatMessage,
    ChatMessagePin,
    ChatMessageReaction,
    ChatMessageTag,
    ChatRoom,
    ThematicDocument,
    ThematicDocumentRating,
    ThematicDocumentTag,
    ThematicTag,
)


class ChatAttachmentInline(admin.TabularInline):
    model = ChatAttachment
    extra = 0
    readonly_fields = ("original_name", "content_type", "size", "created_at")


class ChatMembershipInline(admin.TabularInline):
    model = ChatMembership
    extra = 0
    autocomplete_fields = ("user",)
    readonly_fields = ("joined_at",)


@admin.register(ChatRoom)
class ChatRoomAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "section_key", "event", "piece", "is_active", "created_at")
    list_filter = ("kind", "is_active")
    search_fields = ("title", "section_key")
    autocomplete_fields = ("event", "piece")
    inlines = [ChatMembershipInline]


@admin.register(ChatMembership)
class ChatMembershipAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "room",
        "subscribed",
        "notify_frequency_override",
        "joined_at",
        "left_at",
        "last_read_at",
    )
    list_filter = ("subscribed", "notify_frequency_override", "room__kind")
    search_fields = ("user__username", "user__first_name", "user__last_name", "room__title")
    autocomplete_fields = ("user", "room")


@admin.register(ChatMessage)
class ChatMessageAdmin(admin.ModelAdmin):
    list_display = ("id", "room", "author", "reply_to", "created_at", "edited_at", "deleted_at")
    list_filter = ("room__kind",)
    search_fields = ("body", "author__username")
    autocomplete_fields = ("author", "room", "reply_to")
    readonly_fields = ("created_at", "edited_at")
    inlines = [ChatAttachmentInline]


@admin.register(ChatAttachment)
class ChatAttachmentAdmin(admin.ModelAdmin):
    list_display = ("original_name", "message", "content_type", "size", "created_at")
    search_fields = ("original_name",)


@admin.register(ChatMessagePin)
class ChatMessagePinAdmin(admin.ModelAdmin):
    list_display = ("id", "room", "message", "pinned_by", "created_at")
    search_fields = ("message__body", "pinned_by__username", "room__title")
    autocomplete_fields = ("message", "pinned_by", "room")
    readonly_fields = ("created_at",)


@admin.register(ChatMessageReaction)
class ChatMessageReactionAdmin(admin.ModelAdmin):
    list_display = ("id", "message", "user", "value", "updated_at")
    list_filter = ("value",)
    search_fields = (
        "user__username",
        "user__first_name",
        "user__last_name",
        "message__body",
    )
    autocomplete_fields = ("user", "message")


@admin.register(ThematicTag)
class ThematicTagAdmin(admin.ModelAdmin):
    list_display = ("label", "slug", "created_at")
    search_fields = ("label", "slug")


@admin.register(ThematicDocument)
class ThematicDocumentAdmin(admin.ModelAdmin):
    list_display = ("original_name", "room", "uploaded_by", "created_at")
    list_filter = ("room",)
    search_fields = ("original_name",)
    autocomplete_fields = ("room", "uploaded_by", "source_message", "source_attachment")
    readonly_fields = ("created_at",)


@admin.register(ThematicDocumentTag)
class ThematicDocumentTagAdmin(admin.ModelAdmin):
    list_display = ("document", "tag")
    autocomplete_fields = ("document", "tag")


@admin.register(ThematicDocumentRating)
class ThematicDocumentRatingAdmin(admin.ModelAdmin):
    list_display = ("document", "user", "stars", "updated_at")
    autocomplete_fields = ("document", "user")


@admin.register(ChatMessageTag)
class ChatMessageTagAdmin(admin.ModelAdmin):
    list_display = ("message", "tag")
    autocomplete_fields = ("message", "tag")

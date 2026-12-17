from django.urls import path

from chat import views

app_name = "chat"

urlpatterns = [
    path("", views.room_list, name="list"),
    path("staff/", views.staff_room, name="staff"),
    path("thematique/nouveau/", views.thematic_create, name="thematic_create"),
    path("prive/nouveau/", views.private_create, name="private_create"),
    path("preferences/", views.account_prefs, name="prefs"),
    path("pj/<int:pk>/", views.attachment_download, name="attachment"),
    path(
        "pj/<int:pk>/vers-espace/",
        views.attachment_to_space,
        name="attachment_to_space",
    ),
    path("etiquette/<slug:slug>/", views.tag_detail, name="tag"),
    path(
        "espace/doc/<int:pk>/fichier/",
        views.thematic_document_file,
        name="thematic_document_file",
    ),
    path(
        "espace/doc/<int:pk>/note/",
        views.thematic_document_rate,
        name="thematic_document_rate",
    ),
    path(
        "espace/doc/<int:pk>/etiquettes/",
        views.thematic_document_tags,
        name="thematic_document_tags",
    ),
    path(
        "espace/doc/<int:pk>/supprimer/",
        views.thematic_document_delete,
        name="thematic_document_delete",
    ),
    path("<int:room_id>/espace/", views.thematic_space, name="thematic_space"),
    path("<int:room_id>/", views.room_detail, name="room"),
    path("<int:room_id>/embed/", views.room_embed_fragment, name="room_embed"),
    path("<int:room_id>/rejoindre/", views.room_rejoin, name="rejoin"),
    path("<int:room_id>/devenir-membre/", views.thematic_join, name="thematic_join"),
    path(
        "<int:room_id>/membres/ajouter/",
        views.thematic_member_add,
        name="thematic_member_add",
    ),
    path(
        "<int:room_id>/membres/retirer/",
        views.thematic_member_remove,
        name="thematic_member_remove",
    ),
    path(
        "<int:room_id>/prive/membres/ajouter/",
        views.private_member_add,
        name="private_member_add",
    ),
    path(
        "<int:room_id>/prive/membres/retirer/",
        views.private_member_remove,
        name="private_member_remove",
    ),
    path("<int:room_id>/api/send/", views.api_send, name="api_send"),
    path("<int:room_id>/api/poll/", views.api_poll, name="api_poll"),
    path("<int:room_id>/api/polls/", views.api_polls, name="api_polls"),
    path(
        "<int:room_id>/api/polls/<int:poll_id>/",
        views.api_poll_update,
        name="api_poll_update",
    ),
    path(
        "<int:room_id>/api/polls/<int:poll_id>/close/",
        views.api_poll_close,
        name="api_poll_close",
    ),
    path(
        "<int:room_id>/api/polls/<int:poll_id>/remind/",
        views.api_poll_remind,
        name="api_poll_remind",
    ),
    path(
        "<int:room_id>/api/polls/<int:poll_id>/delete/",
        views.api_poll_delete,
        name="api_poll_delete",
    ),
    path("<int:room_id>/api/edit/", views.api_edit, name="api_edit"),
    path("<int:room_id>/api/rename/", views.api_rename, name="api_rename"),
    path("<int:room_id>/api/delete/", views.api_delete, name="api_delete"),
    path("<int:room_id>/api/members/", views.api_members, name="api_members"),
    path("<int:room_id>/api/react/", views.api_react, name="api_react"),
    path("<int:room_id>/api/pin/", views.api_pin, name="api_pin"),
    path("<int:room_id>/api/pins/", views.api_pins, name="api_pins"),
    path("<int:room_id>/api/read/", views.api_read, name="api_read"),
    path("<int:room_id>/api/archive/", views.api_archive, name="api_archive"),
]

"""Flags de navigation (haut = public/musicien, bas = staff) + config guides."""

from django.core.cache import cache

from users.nav_cache import NAV_BANNER_CACHE_TTL, nav_banner_cache_key
from users.page_leads import get_dismissed_page_leads, pending_feature_announce
from users.roles import user_can_access_planning

# Namespaces du menu Coulisses (lien nav → planning).
_COULISSES_NAMESPACES = frozenset({"planning", "repertoire", "repetitions", "chat"})

# Pages entièrement staff → teinte slate (CTA, page-lead, etc.).
_PLANNING_STAFF_URLS = frozenset(
    {
        "admin",
        "admin_musicians",
        "admin_musician_add",
        "admin_musician_edit",
        "admin_musician_remove",
        "event_roster",
        "event_publication",
        "event_roadmap_edit",
        "create_event",
        "create_poll",
        "launch_poll",
        "lock_poll",
        "invite_musician",
        "invite_titulaires",
        "add_event_equipment",
        "create_equipment",
        "update_poll_deadline",
        "resend_poll_notifications",
    }
)


def _is_staff_surface(*, namespace: str, url_name: str) -> bool:
    if not url_name:
        return False
    if url_name.startswith("admin_") or url_name == "admin_hub":
        return True
    if namespace == "planning" and url_name in _PLANNING_STAFF_URLS:
        return True
    if namespace in {"repertoire", "repetitions"} and url_name.startswith("staff_"):
        return True
    if namespace == "chat" and url_name == "staff":
        return True
    if namespace == "stats":
        return True
    return False


def nav_access(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {
            "show_musician_nav": False,
            "show_staff_nav": False,
            "is_staff_surface": False,
            "product_tour_config": None,
            "dismissed_page_leads": set(),
            "feature_announce": None,
            "pending_polls": [],
            "pending_polls_count": 0,
            "unread_inbox": [],
            "unread_inbox_count": 0,
            "unread_inbox_banner": {
                "action": [],
                "chat_groups": [],
                "chat_total": 0,
                "other": [],
                "chips": [],
            },
            "show_coulisses_unread_banner": False,
            "pending_media_count": 0,
            "joy_chat_fab": None,
        }

    from users.tour_service import build_tour_config

    show_musician_nav = user_can_access_planning(user)
    pending_polls = []
    unread_inbox: list = []
    unread_inbox_count = 0
    unread_inbox_banner = {
        "action": [],
        "chat_groups": [],
        "chat_total": 0,
        "other": [],
        "chips": [],
    }
    match = getattr(request, "resolver_match", None)
    ns = getattr(match, "namespace", None) or ""
    url_name = getattr(match, "url_name", None) or ""
    in_coulisses = ns in _COULISSES_NAMESPACES
    # La page de détail affiche déjà le sondage complet.
    show_poll_banner = not (ns == "planning" and url_name == "poll_detail")

    if show_musician_nav:
        from planning.services import pending_polls_for_user
        from users.notify import (
            group_unread_inbox_for_banner,
            unread_notification_count_for_user,
            unread_notifications_for_user,
        )

        cache_key = nav_banner_cache_key(user.pk)
        banner_payload = cache.get(cache_key)
        if banner_payload is None:
            unread_inbox_count = unread_notification_count_for_user(user)
            # Toujours calculer + cacher les IDs ; masquer seulement le rendu
            # sur la page détail du sondage (déjà affiché en plein).
            pending_polls = pending_polls_for_user(user)
            banner_payload = {
                "poll_ids": [poll.pk for poll in pending_polls],
                "unread_inbox_count": unread_inbox_count,
            }
            cache.set(cache_key, banner_payload, NAV_BANNER_CACHE_TTL)
        else:
            unread_inbox_count = int(banner_payload.get("unread_inbox_count", 0))
            pending_polls = pending_polls_for_user(
                user,
                proposal_ids=banner_payload.get("poll_ids", []),
            )
        if not show_poll_banner:
            pending_polls = []

        if in_coulisses and unread_inbox_count:
            unread_inbox, unread_inbox_count = unread_notifications_for_user(
                user,
                total=unread_inbox_count,
            )
            unread_inbox_banner = group_unread_inbox_for_banner(unread_inbox)

    joy_chat_fab = None
    if show_musician_nav and not (ns == "chat" and url_name == "room"):
        from chat.services import joy_chat_fab_for_user

        joy_chat_fab = joy_chat_fab_for_user(user)

    is_staff = bool(user.is_staff or user.is_superuser)
    force_staff_surface = bool(getattr(request, "joy_force_staff_surface", False))
    pending_media_count = 0
    if is_staff:
        from core.media_pending import pending_media_count as count_pending_media

        pending_media_count = count_pending_media()
    return {
        "show_musician_nav": show_musician_nav,
        "show_staff_nav": is_staff,
        "is_staff_surface": bool(
            is_staff
            and (
                force_staff_surface
                or _is_staff_surface(namespace=ns, url_name=url_name)
            )
        ),
        "product_tour_config": build_tour_config(request),
        "dismissed_page_leads": get_dismissed_page_leads(user),
        "feature_announce": pending_feature_announce(user),
        "pending_polls": pending_polls,
        "pending_polls_count": len(pending_polls),
        "unread_inbox": unread_inbox,
        "unread_inbox_count": unread_inbox_count,
        "unread_inbox_banner": unread_inbox_banner,
        "show_coulisses_unread_banner": bool(
            show_musician_nav and unread_inbox and in_coulisses
        ),
        "pending_media_count": pending_media_count,
        "joy_chat_fab": joy_chat_fab,
    }

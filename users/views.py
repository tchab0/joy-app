from __future__ import annotations

import logging

from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import ensure_csrf_cookie
from django.http import FileResponse, HttpRequest, HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST

from .avatars import avatar_url, clear_avatar, save_avatar
from .forms import (
    IdentifierAuthenticationForm,
    NewPasswordForm,
    OTPVerifyForm,
    PasswordlessStartForm,
    ProfileSecurityForm,
    StaffContactNotifyPrefsForm,
    TwoFactorChannelForm,
)
from .models import AuthChallenge, User
from .otp import (
    available_2fa_channels,
    challenge_public_payload,
    create_challenge,
    generate_totp_secret,
    pick_2fa_channel,
    sign_pending_2fa,
    totp_provisioning_uri,
    unsign_pending_2fa,
    verify_challenge,
    verify_totp,
)
from .roles import (
    ROLE_LABELS,
    get_user_roles,
    user_can_access_member_area,
    user_can_access_planning,
)

logger = logging.getLogger(__name__)

SESSION_PENDING_2FA = "auth_pending_2fa"
SESSION_PENDING_LOGIN_CHALLENGE = "auth_login_challenge"


def _safe_next(request: HttpRequest) -> str:
    nxt = request.POST.get("next") or request.GET.get("next") or ""
    if nxt.startswith("/") and not nxt.startswith("//"):
        return nxt
    if user_can_access_planning(request.user):
        return reverse("planning:dashboard")
    return reverse("account_home")


@ensure_csrf_cookie
@require_http_methods(["GET", "POST"])
def login_view(request: HttpRequest) -> HttpResponse:
    if request.user.is_authenticated:
        return redirect(_safe_next(request))

    password_form = IdentifierAuthenticationForm(
        request, data=request.POST if request.method == "POST" and request.POST.get("mode") == "password" else None
    )
    otp_form = PasswordlessStartForm(
        data=request.POST if request.method == "POST" and request.POST.get("mode") == "otp" else None
    )

    if request.method == "POST":
        mode = request.POST.get("mode")
        if mode == "password" and password_form.is_valid():
            user = password_form.get_user()
            if user.two_factor_enabled:
                return _begin_two_factor(request, user)
            login(request, user)
            messages.success(request, "Connexion réussie.")
            return redirect(_safe_next(request))

        if mode == "otp" and otp_form.is_valid():
            user = otp_form.cleaned_data["user"]
            channel = otp_form.cleaned_data["channel"]
            if user is None:
                messages.info(
                    request,
                    "Si un compte correspond, un code vient d’être envoyé.",
                )
                return redirect("account_login")
            try:
                if not request.session.session_key:
                    request.session.create()
                challenge, _ = create_challenge(
                    user=user,
                    purpose=AuthChallenge.Purpose.LOGIN,
                    channel=channel,
                    session_key=request.session.session_key or "",
                )
            except ValueError as exc:
                messages.error(request, str(exc))
            else:
                request.session[SESSION_PENDING_LOGIN_CHALLENGE] = str(challenge.id)
                messages.info(
                    request,
                    f"Un code a été envoyé ({challenge_public_payload(challenge)['destination_masked']}).",
                )
                return redirect("account_login_otp")

    return render(
        request,
        "users/login.html",
        {
            "password_form": password_form,
            "otp_form": otp_form,
            "next": request.GET.get("next", ""),
        },
    )


def _begin_two_factor(request: HttpRequest, user: User) -> HttpResponse:
    try:
        channel = pick_2fa_channel(user)
        challenge, _ = create_challenge(
            user=user,
            purpose=AuthChallenge.Purpose.TWO_FACTOR,
            channel=channel,
            session_key=request.session.session_key or "",
            send=channel != AuthChallenge.Channel.APP,
        )
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("account_login")

    token = sign_pending_2fa(user.pk, str(challenge.id))
    request.session[SESSION_PENDING_2FA] = token
    return redirect("account_login_2fa")


@require_http_methods(["GET", "POST"])
def login_otp_view(request: HttpRequest) -> HttpResponse:
    challenge_id = request.session.get(SESSION_PENDING_LOGIN_CHALLENGE)
    if not challenge_id:
        messages.error(request, "Session de connexion expirée. Recommencez.")
        return redirect("account_login")

    challenge = get_object_or_404(AuthChallenge, pk=challenge_id)
    form = OTPVerifyForm(
        data=request.POST or None,
        initial={"challenge_id": challenge.id},
    )

    if request.method == "POST" and form.is_valid():
        if str(form.cleaned_data["challenge_id"]) != str(challenge.id):
            messages.error(request, "Défi invalide.")
            return redirect("account_login")
        if verify_challenge(challenge, form.cleaned_data["code"]):
            login(request, challenge.user, backend="django.contrib.auth.backends.ModelBackend")
            request.session.pop(SESSION_PENDING_LOGIN_CHALLENGE, None)
            if challenge.user.two_factor_enabled and challenge.purpose == AuthChallenge.Purpose.LOGIN:
                # OTP login already proves possession of email/phone; skip 2FA if same channel
                pass
            messages.success(request, "Connexion réussie.")
            return redirect(_safe_next(request))
        messages.error(request, "Code incorrect ou expiré.")

    return render(
        request,
        "users/verify_otp.html",
        {
            "form": form,
            "challenge": challenge_public_payload(challenge),
            "title": "Entrez le code reçu",
            "resend_url": reverse("account_login"),
        },
    )


@require_http_methods(["GET", "POST"])
def login_2fa_view(request: HttpRequest) -> HttpResponse:
    token = request.session.get(SESSION_PENDING_2FA)
    payload = unsign_pending_2fa(token) if token else None
    if not payload:
        messages.error(request, "Session de double authentification expirée.")
        return redirect("account_login")

    user = get_object_or_404(User, pk=payload["uid"], is_active=True)
    challenge = get_object_or_404(AuthChallenge, pk=payload["cid"], user=user)

    channel_form = TwoFactorChannelForm(user, data=request.POST if request.POST.get("action") == "switch" else None)
    otp_form = OTPVerifyForm(
        data=request.POST if request.POST.get("action") != "switch" else None,
        initial={"challenge_id": challenge.id, "pending_token": token},
    )

    if request.method == "POST" and request.POST.get("action") == "switch" and channel_form.is_valid():
        try:
            channel = pick_2fa_channel(user, channel_form.cleaned_data["channel"])
            challenge, _ = create_challenge(
                user=user,
                purpose=AuthChallenge.Purpose.TWO_FACTOR,
                channel=channel,
                session_key=request.session.session_key or "",
                send=channel != AuthChallenge.Channel.APP,
            )
            request.session[SESSION_PENDING_2FA] = sign_pending_2fa(user.pk, str(challenge.id))
            messages.info(request, "Nouveau code envoyé." if channel != "app" else "Utilisez votre application.")
            return redirect("account_login_2fa")
        except ValueError as exc:
            messages.error(request, str(exc))

    if request.method == "POST" and request.POST.get("action") != "switch" and otp_form.is_valid():
        if verify_challenge(challenge, otp_form.cleaned_data["code"]):
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            request.session.pop(SESSION_PENDING_2FA, None)
            messages.success(request, "Connexion réussie.")
            return redirect(_safe_next(request))
        messages.error(request, "Code incorrect ou expiré.")

    return render(
        request,
        "users/verify_2fa.html",
        {
            "otp_form": otp_form,
            "channel_form": channel_form,
            "challenge": challenge_public_payload(challenge),
            "channels": available_2fa_channels(user),
        },
    )


@require_POST
def logout_view(request: HttpRequest) -> HttpResponse:
    logout(request)
    messages.info(request, "Vous êtes déconnecté.")
    return redirect("home")


def _wants_json(request: HttpRequest) -> bool:
    accept = request.headers.get("Accept", "")
    return "application/json" in accept


@login_required
@require_POST
def avatar_upload(request: HttpRequest) -> HttpResponse:
    """Enregistre ou retire la petite photo du compte."""
    wants_json = _wants_json(request)
    if request.POST.get("action") == "clear":
        clear_avatar(request.user)
        if wants_json:
            from users.chat_tint import THEME_TINT

            return JsonResponse({"ok": True, "url": "", "tint": THEME_TINT})
        messages.success(request, "Photo retirée.")
        return redirect("account_home")

    uploaded = request.FILES.get("avatar")
    if not uploaded:
        error = "Choisissez une photo."
        if wants_json:
            return JsonResponse({"ok": False, "error": error}, status=400)
        messages.error(request, error)
        return redirect("account_home")
    try:
        url = save_avatar(request.user, uploaded)
    except ValueError as exc:
        if wants_json:
            return JsonResponse({"ok": False, "error": str(exc)}, status=400)
        messages.error(request, str(exc))
        return redirect("account_home")
    if wants_json:
        from users.chat_tint import tint_for_user

        return JsonResponse({"ok": True, "url": url, "tint": tint_for_user(request.user)})
    messages.success(request, "Photo enregistrée.")
    return redirect("account_home")


@login_required
def avatar_image(request: HttpRequest, user_id: int) -> HttpResponse:
    """Sert la photo. Réservée au propriétaire et aux accès planning."""
    if request.user.pk != user_id and not user_can_access_planning(request.user):
        return HttpResponseForbidden("Accès refusé.")
    user = get_object_or_404(User, pk=user_id)
    if not user.avatar:
        return HttpResponse(status=404)
    try:
        handle = user.avatar.open("rb")
    except OSError:
        return HttpResponse(status=404)
    response = FileResponse(handle, content_type="image/webp")
    response["Cache-Control"] = "private, max-age=86400"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'"
    return response


@login_required
def account_home(request: HttpRequest) -> HttpResponse:
    from feedback.services.page_feedback import (
        build_page_feedback_author_responses_context,
        build_page_feedback_threads_context,
        build_page_feedback_vote_requests_context,
    )

    from users.page_leads import (
        dismissed_page_leads_for_account,
        restore_all_page_leads,
    )

    staff_notify_form = None
    if request.user.is_staff or request.user.is_superuser:
        if (
            request.method == "POST"
            and request.POST.get("action") == "staff_notify"
        ):
            staff_notify_form = StaffContactNotifyPrefsForm(
                request.POST, instance=request.user
            )
            if staff_notify_form.is_valid():
                staff_notify_form.save()
                messages.success(
                    request, "Préférence de notification enregistrée."
                )
                return redirect("account_home")
        else:
            staff_notify_form = StaffContactNotifyPrefsForm(
                instance=request.user
            )

    if (
        request.method == "POST"
        and request.POST.get("action") == "restore_page_leads"
    ):
        n = restore_all_page_leads(request.user)
        if n:
            messages.success(
                request,
                "Les textes d’aide sont de nouveau visibles sur les pages.",
            )
        else:
            messages.info(request, "Aucun texte d’aide n’était masqué.")
        return redirect("account_home")

    if (
        request.method == "POST"
        and request.POST.get("action") == "regenerate_calendar_feed"
    ):
        if not user_can_access_planning(request.user):
            messages.error(request, "Accès planning requis.")
            return redirect("account_home")
        from planning.services import regenerate_calendar_feed_token

        regenerate_calendar_feed_token(request.user)
        messages.success(
            request,
            "Nouveau lien d’abonnement généré. "
            "Mettez à jour Google Agenda / Apple / Outlook avec le nouveau lien.",
        )
        return redirect(f"{reverse('account_home')}#agenda-perso")

    from users.tour_service import build_tour_config

    unread_notifications = 0
    try:
        from users.models import UserNotification

        unread_notifications = UserNotification.objects.filter(
            user=request.user, read_at__isnull=True, archived_at__isnull=True
        ).count()
    except Exception:
        unread_notifications = 0

    roles = get_user_roles(request.user)
    tour_cfg = build_tour_config(request)
    can_planning = user_can_access_planning(request.user)
    calendar_feeds = None
    if can_planning:
        from planning.services import (
            absolute_ics_url,
            ensure_calendar_feed_token,
            webcal_url,
        )

        token = ensure_calendar_feed_token(request.user)
        orch_path = reverse("planning:ics_orchestra", kwargs={"token": token})
        mine_path = reverse("planning:ics_mine", kwargs={"token": token})
        orch_https = absolute_ics_url(orch_path)
        mine_https = absolute_ics_url(mine_path)
        calendar_feeds = {
            "orchestra_https": orch_https,
            "orchestra_webcal": webcal_url(orch_https),
            "mine_https": mine_https,
            "mine_webcal": webcal_url(mine_https),
        }
    context = {
        "roles": [ROLE_LABELS[r] for r in roles if r in ROLE_LABELS],
        "avatar_src": avatar_url(request.user),
        "can_planning": can_planning,
        "can_members": user_can_access_member_area(request.user),
        "staff_notify_form": staff_notify_form,
        "dismissed_leads": dismissed_page_leads_for_account(request.user),
        "unread_notifications": unread_notifications,
        "calendar_feeds": calendar_feeds,
        "can_replay_musician_tour": bool(
            tour_cfg and tour_cfg.get("can_replay", {}).get("musician")
        ),
        "can_replay_staff_tour": bool(
            tour_cfg and tour_cfg.get("can_replay", {}).get("staff")
        ),
    }
    context.update(build_page_feedback_author_responses_context(request.user))
    context.update(build_page_feedback_vote_requests_context(request.user))
    context.update(build_page_feedback_threads_context(request.user))
    return render(request, "users/account.html", context)


@login_required
@require_POST
def page_lead_dismiss(request: HttpRequest) -> HttpResponse:
    """Masque un texte d’aide (carte en haut de page)."""
    import json

    from django.http import JsonResponse

    from users.page_leads import dismiss_page_lead

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        payload = {}
    key = (payload.get("key") or request.POST.get("key") or "").strip()
    ok = dismiss_page_lead(request.user, key)
    if not ok:
        return JsonResponse({"ok": False, "error": "cle_invalide"}, status=400)
    return JsonResponse({"ok": True})


@login_required
@require_POST
def tour_complete(request: HttpRequest) -> HttpResponse:
    """Marque un guide comme terminé (version courante)."""
    import json

    from django.http import JsonResponse

    from users.tour_service import mark_tour_complete

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        payload = {}
    audience = (payload.get("audience") or request.POST.get("audience") or "").strip()
    try:
        version = int(payload.get("version") or request.POST.get("version") or 0)
    except (TypeError, ValueError):
        version = 0
    ok = mark_tour_complete(request.user, audience, version)
    if not ok:
        return JsonResponse({"ok": False, "error": "audience_invalide"}, status=400)
    return JsonResponse({"ok": True})


@login_required
@require_http_methods(["GET", "POST"])
def password_change_view(request: HttpRequest) -> HttpResponse:
    """Définition d’un nouveau mot de passe — obligatoire si ``must_change_password``."""
    user = request.user
    forced = bool(getattr(user, "must_change_password", False))
    form = NewPasswordForm(user, data=request.POST or None)

    if request.method == "POST" and form.is_valid():
        form.save()
        if forced:
            user.must_change_password = False
            user.save(update_fields=["must_change_password"])
        update_session_auth_hash(request, user)
        messages.success(request, "Mot de passe enregistré.")
        return redirect(_safe_next(request) if forced else reverse("account_security"))

    return render(
        request,
        "users/password_change.html",
        {
            "form": form,
            "forced": forced,
            "next": request.POST.get("next") or request.GET.get("next", ""),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def security_view(request: HttpRequest) -> HttpResponse:
    user = request.user
    form = ProfileSecurityForm(request.POST or None, instance=user)

    if request.method == "POST" and request.POST.get("action") == "save" and form.is_valid():
        form.save()
        messages.success(request, "Préférences de sécurité enregistrées.")
        return redirect("account_security")

    pending_secret = request.session.get("pending_totp_secret")
    return render(
        request,
        "users/security.html",
        {
            "form": form,
            "totp_enabled": user.totp_enabled,
            "pending_secret": pending_secret,
            "pending_uri": totp_provisioning_uri(user, pending_secret) if pending_secret else "",
            "channels": available_2fa_channels(user),
        },
    )


@login_required
@require_POST
def totp_setup_start(request: HttpRequest) -> HttpResponse:
    secret = generate_totp_secret()
    request.session["pending_totp_secret"] = secret
    messages.info(request, "Scannez le secret dans votre application, puis validez avec un code.")
    return redirect("account_security")


@login_required
@require_POST
def totp_setup_confirm(request: HttpRequest) -> HttpResponse:
    secret = request.session.get("pending_totp_secret")
    code = (request.POST.get("code") or "").strip()
    if not secret:
        messages.error(request, "Aucune configuration en cours.")
        return redirect("account_security")
    if not verify_totp(secret, code):
        messages.error(request, "Code application incorrect.")
        return redirect("account_security")

    user = request.user
    user.totp_secret = secret
    user.totp_enabled = True
    user.preferred_2fa_channel = User.Preferred2FA.APP
    user.save(update_fields=["totp_secret", "totp_enabled", "preferred_2fa_channel"])
    request.session.pop("pending_totp_secret", None)
    messages.success(request, "Application d’authentification activée.")
    return redirect("account_security")


@login_required
@require_POST
def totp_disable(request: HttpRequest) -> HttpResponse:
    user = request.user
    user.totp_secret = ""
    user.totp_enabled = False
    if user.preferred_2fa_channel == User.Preferred2FA.APP:
        user.preferred_2fa_channel = User.Preferred2FA.EMAIL
    user.save(update_fields=["totp_secret", "totp_enabled", "preferred_2fa_channel"])
    messages.success(request, "Application d’authentification désactivée.")
    return redirect("account_security")


@login_required
def member_area(request: HttpRequest) -> HttpResponse:
    if not user_can_access_member_area(request.user):
        messages.error(request, "Espace réservé aux adhérents.")
        return redirect("account_home")
    return render(request, "users/member_area.html")


@login_required
def account_notifications(request: HttpRequest) -> HttpResponse:
    """Inbox des notifications de l’utilisateur connecté."""
    from django.db.models import Q

    from users.models import UserNotification
    from users.notify import is_staff_destined_notification

    show_archives = request.GET.get("vue") == "archives"
    base = UserNotification.objects.filter(user=request.user)
    if show_archives:
        qs = base.filter(archived_at__isnull=False)
    else:
        # Salon : actives seulement (non archivées, encore utiles).
        qs = base.filter(archived_at__isnull=True).filter(
            Q(read_at__isnull=True)
            | Q(requires_response=True, responded_at__isnull=True)
        )
    unread = base.filter(read_at__isnull=True, archived_at__isnull=True)
    unanswered = base.filter(
        requires_response=True,
        responded_at__isnull=True,
        archived_at__isnull=True,
    )
    archived_count = base.filter(archived_at__isnull=False).count()
    notifications = list(qs[:100])
    for item in notifications:
        item.is_staff_destined = is_staff_destined_notification(item)
    return render(
        request,
        "users/notifications.html",
        {
            "notifications": notifications,
            "unread_count": unread.count(),
            "unanswered_count": unanswered.count(),
            "archived_count": archived_count,
            "show_archives": show_archives,
            "can_planning": user_can_access_planning(request.user),
        },
    )


def _salon_still_has_items(user) -> bool:
    """Notifications encore au salon : non lues, ou lues mais encore à répondre."""
    from django.db.models import Q

    from users.models import UserNotification

    return (
        UserNotification.objects.filter(user=user, archived_at__isnull=True)
        .filter(
            Q(read_at__isnull=True)
            | Q(requires_response=True, responded_at__isnull=True)
        )
        .exists()
    )


def _coulisses_home_if_salon_empty(request: HttpRequest) -> str | None:
    """Accueil Coulisses quand le salon n’a plus rien à lire ni à répondre."""
    if _salon_still_has_items(request.user):
        return None
    if not user_can_access_planning(request.user):
        return None
    return reverse("planning:dashboard")


def _notifications_redirect(request: HttpRequest) -> str:
    """Retour inbox, ou ``next`` relatif sûr (ex. planning après bannière Coulisses).

    Salon vide → accueil Coulisses (calendrier).
    """
    nxt = request.POST.get("next") or request.GET.get("next") or ""
    if nxt.startswith("/") and not nxt.startswith("//"):
        return nxt
    if request.POST.get("vue") == "archives" or request.GET.get("vue") == "archives":
        return reverse("account_notifications") + "?vue=archives"
    return _coulisses_home_if_salon_empty(request) or reverse("account_notifications")


def _wants_json(request: HttpRequest) -> bool:
    accept = request.headers.get("Accept", "")
    return (
        "application/json" in accept
        or request.headers.get("X-Requested-With") == "XMLHttpRequest"
    )


def _notif_action_response(
    request: HttpRequest, *, ok: bool, action: str, message: str
) -> HttpResponse:
    from django.http import JsonResponse

    if _wants_json(request):
        return JsonResponse({"ok": ok, "action": action, "message": message})
    if ok:
        messages.success(request, message)
    else:
        messages.info(request, message)
    return redirect(_notifications_redirect(request))


@login_required
@require_POST
def account_notification_mark_read(request: HttpRequest, pk: int) -> HttpResponse:
    from users.models import UserNotification

    notif = get_object_or_404(UserNotification, pk=pk, user=request.user)
    notif.mark_read()
    return _notif_action_response(
        request,
        ok=True,
        action="mark_read",
        message="Notification marquée comme lue.",
    )


@login_required
@require_POST
def account_notification_archive(request: HttpRequest, pk: int) -> HttpResponse:
    from users.models import UserNotification

    notif = get_object_or_404(UserNotification, pk=pk, user=request.user)
    notif.archive()
    return _notif_action_response(
        request,
        ok=True,
        action="archive",
        message="Notification archivée.",
    )


@login_required
@require_POST
def account_notification_unarchive(request: HttpRequest, pk: int) -> HttpResponse:
    from users.models import UserNotification

    notif = get_object_or_404(UserNotification, pk=pk, user=request.user)
    if notif.unarchive():
        return _notif_action_response(
            request,
            ok=True,
            action="unarchive",
            message="Notification remise dans le salon.",
        )
    return _notif_action_response(
        request,
        ok=False,
        action="unarchive",
        message="Cette notification n’était pas archivée.",
    )


@login_required
@require_POST
def account_notification_mark_responded(request: HttpRequest, pk: int) -> HttpResponse:
    from users.models import UserNotification

    notif = get_object_or_404(UserNotification, pk=pk, user=request.user)
    if notif.mark_responded():
        return _notif_action_response(
            request,
            ok=True,
            action="mark_responded",
            message="Notification marquée comme répondue.",
        )
    return _notif_action_response(
        request,
        ok=False,
        action="mark_responded",
        message="Cette notification n’attend pas de réponse.",
    )


@login_required
@require_POST
def account_notifications_mark_all_read(request: HttpRequest) -> HttpResponse:
    from django.utils import timezone

    from users.models import UserNotification

    n = UserNotification.objects.filter(
        user=request.user, read_at__isnull=True, archived_at__isnull=True
    ).update(read_at=timezone.now())
    if n:
        from users.notify import invalidate_nav_banner

        invalidate_nav_banner(request.user)
        msg = (
            f"{n} notification{'s' if n != 1 else ''} "
            f"marquée{'s' if n != 1 else ''} comme lue{'s' if n != 1 else ''}."
        )
        return _notif_action_response(
            request, ok=True, action="mark_all_read", message=msg
        )
    return _notif_action_response(
        request,
        ok=False,
        action="mark_all_read",
        message="Aucune notification non lue.",
    )


@login_required
@ensure_csrf_cookie
def account_notification_open(request: HttpRequest, pk: int) -> HttpResponse:
    """Marque comme lue puis redirige vers le lien de la notification."""
    from users.models import UserNotification

    notif = get_object_or_404(UserNotification, pk=pk, user=request.user)
    notif.mark_read()
    target = (notif.url or "").strip()
    if target.startswith("/") and not target.startswith("//"):
        return redirect(target)
    home = _coulisses_home_if_salon_empty(request)
    if home:
        return redirect(home)
    return redirect("account_notifications")

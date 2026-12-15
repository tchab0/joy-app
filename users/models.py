from __future__ import annotations

import uuid

from django.contrib.auth.models import AbstractUser
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


class User(AbstractUser):
    """Compte unique pour musiciens, adhérents et staff."""

    class Preferred2FA(models.TextChoices):
        APP = "app", "Application d’authentification"
        NOTIFICATION = "sms", "Notification"
        EMAIL = "email", "E-mail"

    phone = models.CharField(
        "Téléphone",
        max_length=20,
        blank=True,
        db_index=True,
        help_text="Format international recommandé (ex. +33612345678).",
    )
    phone_verified = models.BooleanField("Téléphone vérifié", default=False)
    email_verified = models.BooleanField("E-mail vérifié", default=False)

    must_change_password = models.BooleanField(
        "Doit changer de mot de passe",
        default=False,
        db_index=True,
        help_text=(
            "Mot de passe provisoire : la navigation est bloquée sur "
            "« Nouveau mot de passe » jusqu’au changement."
        ),
    )

    is_musician = models.BooleanField(
        "Musicien de l’orchestre",
        default=False,
        db_index=True,
        help_text="Accès planning et outils musiciens.",
    )
    is_association_member = models.BooleanField(
        "Membre de l’association",
        default=False,
        db_index=True,
        help_text="Accès espace adhérents.",
    )
    membership_expires_at = models.DateField(
        "Fin d’adhésion",
        null=True,
        blank=True,
    )

    totp_secret = models.CharField(
        "Secret TOTP",
        max_length=64,
        blank=True,
        help_text="Secret base32 pour l’application d’authentification.",
    )
    totp_enabled = models.BooleanField("2FA application activée", default=False)
    two_factor_enabled = models.BooleanField(
        "Double authentification obligatoire",
        default=False,
        help_text="Après le mot de passe, exige un second facteur (app, notification ou e-mail).",
    )
    preferred_2fa_channel = models.CharField(
        "Canal 2FA préféré",
        max_length=10,
        choices=Preferred2FA.choices,
        default=Preferred2FA.EMAIL,
    )
    chat_auto_subscribe = models.BooleanField(
        "Abonnement auto aux salons chat",
        default=True,
        help_text=(
            "À la création d’un événement, s’abonner automatiquement "
            "aux alertes (push ou e-mail) du salon associé."
        ),
    )
    notify_contact_messages = models.BooleanField(
        "Alertes messages de contact",
        default=True,
        help_text=(
            "Recevoir une notification (push ou e-mail) lorsqu’un message "
            "de contact ou une demande de prestation arrive."
        ),
    )

    class NotifyFrequency(models.TextChoices):
        REALTIME = "realtime", "Temps réel"
        DAILY = "daily", "Une fois par jour"
        EVERY_2_DAYS = "every_2_days", "Tous les deux jours"
        EVERY_3_DAYS = "every_3_days", "Tous les trois jours"
        WEEKLY = "weekly", "Une fois par semaine"

    notify_frequency = models.CharField(
        "Fréquence des notifications",
        max_length=20,
        choices=NotifyFrequency.choices,
        default=NotifyFrequency.REALTIME,
        help_text=(
            "Choix par défaut pour les alertes push / e-mail. "
            "L’historique in-app reste à jour dans tous les cas."
        ),
    )
    notify_digest_hour = models.PositiveSmallIntegerField(
        "Heure du récap",
        default=18,
        validators=[MinValueValidator(0), MaxValueValidator(23)],
        help_text="Heure locale (0–23) pour les récaps (pas le temps réel).",
    )
    notify_digest_weekday = models.PositiveSmallIntegerField(
        "Jour du récap hebdo",
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(6)],
        help_text="0 = lundi … 6 = dimanche. Utilisé si fréquence hebdomadaire.",
    )
    notify_digest_last_sent_at = models.DateTimeField(
        "Dernier récap (défaut)",
        null=True,
        blank=True,
    )

    last_seen_at = models.DateTimeField(
        "Dernière activité",
        null=True,
        blank=True,
        db_index=True,
        help_text=(
            "Dernière visite authentifiée (session), distincte de last_login "
            "qui ne se met à jour qu’au formulaire de connexion."
        ),
    )

    tour_musician_version = models.PositiveSmallIntegerField(
        "Version guide musicien terminée",
        default=0,
        help_text="0 = jamais terminé. Comparé à la version du guide actif.",
    )
    tour_staff_version = models.PositiveSmallIntegerField(
        "Version guide staff terminée",
        default=0,
        help_text="0 = jamais terminé. Comparé à la version du guide actif.",
    )
    dismissed_page_leads = models.JSONField(
        "Aides de page masquées",
        default=list,
        blank=True,
        help_text="Clés des textes d’aide masqués en haut de page.",
    )
    avatar = models.ImageField(
        "Photo",
        upload_to="avatars/",
        blank=True,
        help_text="Petite photo affichée dans les salons de chat.",
    )
    chat_tint = models.CharField(
        "Teinte des messages",
        max_length=7,
        blank=True,
        default="",
        help_text="Fond pastel des messages, dérivé de la photo. Vide sans photo.",
    )

    calendar_feed_token = models.CharField(
        "Jeton abonnement agenda",
        max_length=64,
        blank=True,
        null=True,
        unique=True,
        db_index=True,
        help_text=(
            "Secret pour les flux ICS (orchestre / mes dates). "
            "Régénérable depuis Mon compte."
        ),
    )

    class Meta:
        verbose_name = "utilisateur"
        verbose_name_plural = "utilisateurs"
        permissions = [
            ("access_planning", "Peut accéder au planning musiciens"),
            ("access_member_area", "Peut accéder à l’espace adhérents"),
        ]

    def __str__(self) -> str:
        full = self.get_full_name().strip()
        return full or self.username

    @property
    def membership_active(self) -> bool:
        if not self.is_association_member:
            return False
        if self.membership_expires_at is None:
            return True
        return self.membership_expires_at >= timezone.localdate()

    def clear_role_cache(self) -> None:
        for attr in (
            "_cached_roles",
            "_cached_perm_codes",
            "_perm_cache",
            "_user_perm_cache",
            "_group_perm_cache",
        ):
            if hasattr(self, attr):
                delattr(self, attr)


class AuthChallenge(models.Model):
    """Défi OTP pour connexion, 2FA ou vérification de contact."""

    class Purpose(models.TextChoices):
        LOGIN = "login", "Connexion"
        TWO_FACTOR = "2fa", "Double authentification"
        VERIFY_EMAIL = "verify_email", "Vérification e-mail"
        VERIFY_PHONE = "verify_phone", "Vérification téléphone"

    class Channel(models.TextChoices):
        EMAIL = "email", "E-mail"
        NOTIFICATION = "sms", "Notification"
        APP = "app", "Application"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="auth_challenges",
        verbose_name="Utilisateur",
    )
    purpose = models.CharField(max_length=20, choices=Purpose.choices)
    channel = models.CharField(max_length=10, choices=Channel.choices)
    code_hash = models.CharField(max_length=128)
    destination = models.CharField(
        max_length=254,
        blank=True,
        help_text="E-mail ou numéro ciblé (masqué côté UI).",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=5)
    session_key = models.CharField(max_length=40, blank=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "défi d’authentification"
        verbose_name_plural = "défis d’authentification"
        indexes = [
            models.Index(fields=["user", "purpose", "consumed_at"]),
            models.Index(fields=["expires_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.purpose}/{self.channel} → {self.user_id}"

    @property
    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at

    @property
    def is_consumed(self) -> bool:
        return self.consumed_at is not None

    @property
    def is_usable(self) -> bool:
        return (
            not self.is_consumed
            and not self.is_expired
            and self.attempts < self.max_attempts
        )


class PushSubscription(models.Model):
    """Abonnement Web Push d’un appareil / navigateur."""

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="push_subscriptions",
        verbose_name="Utilisateur",
    )
    endpoint = models.URLField("Endpoint", max_length=500, unique=True)
    p256dh = models.CharField("Clé p256dh", max_length=200)
    auth = models.CharField("Clé auth", max_length=100)
    user_agent = models.CharField("User-Agent", max_length=300, blank=True)
    created_at = models.DateTimeField("Créé le", auto_now_add=True)
    updated_at = models.DateTimeField("Mis à jour le", auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = "abonnement push"
        verbose_name_plural = "abonnements push"

    def __str__(self) -> str:
        return f"PushSubscription({self.user_id}, {self.endpoint[:48]}…)"


class UserNotification(models.Model):
    """Notification in-app (historique + non-lu / non-répondu), en plus du push / e-mail."""

    class RelatedType(models.TextChoices):
        EVENT = "event", "Événement"
        PARTICIPATION = "participation", "Participation"
        PROPOSAL = "proposal", "Sondage"

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="notifications",
        verbose_name="Destinataire",
    )
    title = models.CharField("Titre", max_length=200)
    body = models.TextField("Message")
    url = models.CharField(
        "Lien",
        max_length=500,
        blank=True,
        help_text="Chemin relatif ou URL absolue (ex. /planning/).",
    )
    created_at = models.DateTimeField("Créée le", auto_now_add=True, db_index=True)
    read_at = models.DateTimeField("Lue le", null=True, blank=True, db_index=True)
    archived_at = models.DateTimeField(
        "Archivée le",
        null=True,
        blank=True,
        db_index=True,
        help_text="Masquée du salon tant que non consultée via la vue Archives.",
    )
    requires_response = models.BooleanField(
        "Attend une réponse",
        default=False,
        db_index=True,
        help_text="Invitation, sondage, relance… — distinct de la lecture.",
    )
    responded_at = models.DateTimeField(
        "Répondue le",
        null=True,
        blank=True,
        db_index=True,
    )
    related_type = models.CharField(
        "Objet lié",
        max_length=20,
        blank=True,
        choices=RelatedType.choices,
        help_text="Pour marquer « répondue » quand le musicien agit.",
    )
    related_id = models.PositiveIntegerField(
        "ID objet lié",
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "notification"
        verbose_name_plural = "notifications"
        indexes = [
            models.Index(fields=["user", "read_at", "-created_at"]),
            models.Index(fields=["user", "archived_at", "-created_at"]),
            models.Index(
                fields=["requires_response", "responded_at", "-created_at"]
            ),
            models.Index(fields=["related_type", "related_id", "user"]),
        ]

    def __str__(self) -> str:
        return f"{self.title} → {self.user_id}"

    @property
    def is_unread(self) -> bool:
        return self.read_at is None

    @property
    def is_archived(self) -> bool:
        return self.archived_at is not None

    @property
    def is_unanswered(self) -> bool:
        return self.requires_response and self.responded_at is None

    def mark_read(self) -> bool:
        """Marque comme lue. Retourne True si un changement a été fait."""
        if self.read_at is not None:
            return False
        self.read_at = timezone.now()
        self.save(update_fields=["read_at"])
        from users.notify import invalidate_nav_banner

        invalidate_nav_banner(self.user)
        return True

    def archive(self) -> bool:
        """Archive la notification (hors salon). Retourne True si changement."""
        if self.archived_at is not None:
            return False
        now = timezone.now()
        fields = ["archived_at"]
        self.archived_at = now
        if self.read_at is None:
            self.read_at = now
            fields.append("read_at")
        self.save(update_fields=fields)
        from users.notify import invalidate_nav_banner

        invalidate_nav_banner(self.user)
        return True

    def unarchive(self) -> bool:
        """Remet la notification dans le salon (non lue). Retourne True si changement."""
        if self.archived_at is None:
            return False
        self.archived_at = None
        self.read_at = None
        self.save(update_fields=["archived_at", "read_at"])
        from users.notify import invalidate_nav_banner

        invalidate_nav_banner(self.user)
        return True

    def mark_responded(self) -> bool:
        """Marque comme répondue. Retourne True si un changement a été fait."""
        if not self.requires_response or self.responded_at is not None:
            return False
        self.responded_at = timezone.now()
        self.save(update_fields=["responded_at"])
        return True


class NotificationTypePref(models.Model):
    """Contournement du défaut pour un type de notification (temps réel ou quotidien)."""

    class Frequency(models.TextChoices):
        REALTIME = "realtime", "Temps réel"
        DAILY = "daily", "Une fois par jour"

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="notify_type_prefs",
        verbose_name="Utilisateur",
    )
    notify_type = models.CharField("Type", max_length=20, db_index=True)
    frequency = models.CharField(
        "Fréquence",
        max_length=20,
        choices=Frequency.choices,
    )
    digest_hour = models.PositiveSmallIntegerField(
        "Heure du récap",
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(23)],
    )
    last_sent_at = models.DateTimeField(
        "Dernier récap",
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = "préférence de notification (type)"
        verbose_name_plural = "préférences de notification (types)"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "notify_type"],
                name="uniq_user_notify_type_pref",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} {self.notify_type}={self.frequency}"


# Guides coach marks (éditables en admin) — importés pour découverte Django.
from .tour_models import ProductTour, ProductTourStep  # noqa: E402, F401

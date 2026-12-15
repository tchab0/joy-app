from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import AuthChallenge
from .otp import create_challenge, generate_totp_secret, hash_code, verify_challenge, verify_totp
from .phone import normalize_phone
from .roles import (
    user_can_access_member_area,
    user_can_access_planning,
)

User = get_user_model()


class PhoneTests(TestCase):
    def test_normalize_fr_mobile(self):
        self.assertEqual(normalize_phone("06 12 34 56 78"), "+33612345678")
        self.assertEqual(normalize_phone("+33 6 12 34 56 78"), "+33612345678")


class RoleTests(TestCase):
    def test_musician_access(self):
        user = User.objects.create_user(username="m1", password="x", is_musician=True)
        self.assertTrue(user_can_access_planning(user))
        self.assertFalse(user_can_access_member_area(user))

    def test_member_access_with_expiry(self):
        user = User.objects.create_user(
            username="a1",
            password="x",
            is_association_member=True,
            membership_expires_at=date.today() + timedelta(days=30),
        )
        self.assertTrue(user_can_access_member_area(user))
        user.membership_expires_at = date.today() - timedelta(days=1)
        user.save()
        user.clear_role_cache()
        self.assertFalse(user_can_access_member_area(user))


class OTPTests(TestCase):
    def test_email_challenge_roundtrip(self):
        user = User.objects.create_user(
            username="otp1",
            email="otp1@example.com",
            password="x",
        )
        challenge, code = create_challenge(
            user=user,
            purpose=AuthChallenge.Purpose.LOGIN,
            channel=AuthChallenge.Channel.EMAIL,
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertTrue(verify_challenge(challenge, code))
        challenge.refresh_from_db()
        self.assertIsNotNone(challenge.consumed_at)
        user.refresh_from_db()
        self.assertTrue(user.email_verified)

    def test_totp_verify(self):
        secret = generate_totp_secret()
        # regenerate by verifying known algorithm against itself
        from .otp import _totp_at

        code = _totp_at(secret)
        self.assertTrue(verify_totp(secret, code))
        self.assertFalse(verify_totp(secret, "000000"))


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    SMS_BACKEND="console",
)
class LoginFlowTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.musician = User.objects.create_user(
            username="joy_m",
            email="m@example.com",
            password="SecretPass123!",
            is_musician=True,
        )
        self.member = User.objects.create_user(
            username="joy_a",
            email="a@example.com",
            password="SecretPass123!",
            is_association_member=True,
        )

    def test_password_login_and_account(self):
        r = self.client.post(
            reverse("account_login"),
            {
                "mode": "password",
                "username": "m@example.com",
                "password": "SecretPass123!",
            },
        )
        self.assertEqual(r.status_code, 302)
        r = self.client.get(reverse("account_home"))
        self.assertEqual(r.status_code, 200)

    def test_planning_requires_musician(self):
        self.client.login(username="joy_a", password="SecretPass123!")
        r = self.client.get(reverse("planning:upcoming_12_months"))
        self.assertIn(r.status_code, (302, 403))

        self.client.login(username="joy_m", password="SecretPass123!")
        r = self.client.get(reverse("planning:upcoming_12_months"))
        self.assertEqual(r.status_code, 200)

    def test_2fa_gate(self):
        self.musician.two_factor_enabled = True
        self.musician.save()
        r = self.client.post(
            reverse("account_login"),
            {
                "mode": "password",
                "username": "joy_m",
                "password": "SecretPass123!",
            },
        )
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.url, reverse("account_login_2fa"))

        challenge = AuthChallenge.objects.filter(
            user=self.musician,
            purpose=AuthChallenge.Purpose.TWO_FACTOR,
        ).latest("created_at")
        # Inject known code
        code = "654321"
        challenge.code_hash = hash_code(code)
        challenge.channel = AuthChallenge.Channel.EMAIL
        challenge.save()

        r = self.client.post(
            reverse("account_login_2fa"),
            {
                "action": "verify",
                "challenge_id": str(challenge.id),
                "code": code,
            },
        )
        self.assertEqual(r.status_code, 302)
        self.assertTrue(self.client.session.get("_auth_user_id"))


class CalendarSyncFeatureAnnounceTests(TestCase):
    def setUp(self):
        self.musician = User.objects.create_user(
            username="announce_musi",
            password="pass12345",
            is_musician=True,
        )
        self.outsider = User.objects.create_user(
            username="announce_out",
            password="pass12345",
        )
        self.client = Client()

    def test_announce_shown_for_musician_once(self):
        self.client.login(username="announce_musi", password="pass12345")
        r = self.client.get(reverse("account_home"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "joy-feature-announce")
        self.assertContains(r, "synchro avec votre agenda")
        self.assertContains(r, "feature.calendar_sync")

        dismiss = self.client.post(
            reverse("account_page_lead_dismiss"),
            data='{"key":"feature.calendar_sync"}',
            content_type="application/json",
        )
        self.assertEqual(dismiss.status_code, 200)

        r2 = self.client.get(reverse("account_home"))
        self.assertEqual(r2.status_code, 200)
        self.assertNotContains(r2, "joy-feature-announce")
        self.musician.refresh_from_db()
        self.assertIn("feature.calendar_sync", self.musician.dismissed_page_leads or [])

    def test_announce_hidden_for_non_musician(self):
        self.client.login(username="announce_out", password="pass12345")
        r = self.client.get(reverse("account_home"))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "joy-feature-announce")

    def test_restore_page_leads_keeps_feature_announce_dismissed(self):
        from users.page_leads import dismiss_page_lead, restore_all_page_leads

        dismiss_page_lead(self.musician, "planning.dashboard")
        dismiss_page_lead(self.musician, "feature.calendar_sync")
        n = restore_all_page_leads(self.musician)
        self.assertEqual(n, 1)
        self.musician.refresh_from_db()
        self.assertIn("feature.calendar_sync", self.musician.dismissed_page_leads)
        self.assertNotIn("planning.dashboard", self.musician.dismissed_page_leads)


class AvatarTests(TestCase):
    def setUp(self):
        import tempfile

        self._media = tempfile.TemporaryDirectory()
        self._override = override_settings(MEDIA_ROOT=self._media.name)
        self._override.enable()
        from django.core.cache import cache
        cache.clear()
        self.musician = User.objects.create_user(
            username="ava_m",
            password="pass",
            first_name="Ada",
            last_name="Lovelace",
            is_musician=True,
        )
        self.other = User.objects.create_user(
            username="ava_o",
            password="pass",
            first_name="Bea",
            last_name="Bop",
            is_musician=True,
        )
        self.outsider = User.objects.create_user(
            username="ava_x",
            password="pass",
        )

    def tearDown(self):
        self._override.disable()
        self._media.cleanup()

    def _png(self, name="face.png"):
        from io import BytesIO

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        img = Image.new("RGB", (60, 30), (180, 70, 40))
        buf = BytesIO()
        img.save(buf, format="PNG")
        return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")

    def test_upload_square_webp_and_view(self):
        from PIL import Image

        client = Client()
        client.login(username="ava_m", password="pass")
        r = client.post(
            reverse("account_avatar_upload"),
            {"avatar": self._png()},
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertIn(f"/compte/photo/{self.musician.pk}/", data["url"])
        self.musician.refresh_from_db()
        with self.musician.avatar.open("rb") as fh:
            img = Image.open(fh)
            self.assertEqual(img.size, (128, 128))
            self.assertEqual(img.format, "WEBP")

        seen = client.get(reverse("account_avatar", args=[self.musician.pk]))
        self.assertEqual(seen.status_code, 200)
        self.assertEqual(seen["Content-Type"], "image/webp")

        other = Client()
        other.login(username="ava_o", password="pass")
        self.assertEqual(
            other.get(reverse("account_avatar", args=[self.musician.pk])).status_code,
            200,
        )
        outsider = Client()
        outsider.login(username="ava_x", password="pass")
        self.assertEqual(
            outsider.get(reverse("account_avatar", args=[self.musician.pk])).status_code,
            403,
        )
        self.assertEqual(
            outsider.get(reverse("account_avatar", args=[self.outsider.pk])).status_code,
            404,
        )

        home = client.get(reverse("account_home"))
        self.assertContains(home, "Choisir une photo")
        self.assertContains(home, "Retirer la photo")

        from users.avatars import avatar_url

        self.assertIn(str(self.musician.pk), avatar_url(self.musician))

    def test_rejects_non_image_and_clears(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        client = Client()
        client.login(username="ava_m", password="pass")
        bad = SimpleUploadedFile("note.txt", b"hello", content_type="text/plain")
        r = client.post(
            reverse("account_avatar_upload"),
            {"avatar": bad},
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.json()["ok"])

        ok = client.post(
            reverse("account_avatar_upload"),
            {"avatar": self._png()},
            HTTP_ACCEPT="application/json",
        )
        self.assertTrue(ok.json()["ok"])
        cleared = client.post(
            reverse("account_avatar_upload"),
            {"action": "clear"},
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(cleared.json()["url"], "")
        self.musician.refresh_from_db()
        self.assertFalse(self.musician.avatar)

from __future__ import annotations

import json
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from chat.models import (
    ChatMembership,
    ChatMessage,
    ChatMessagePin,
    ChatMessageReaction,
    ChatRoom,
)
from chat.services import (
    assign_mention_handles,
    chat_room_url,
    create_private_room,
    create_thematic_room,
    delete_message,
    ensure_event_room,
    ensure_orchestra_room,
    ensure_rehearsal_setlist_tip,
    ensure_rehearsal_thread_opener,
    ensure_rehearsals_room,
    ensure_section_rooms,
    ensure_staff_room,
    edit_message,
    extract_mention_tokens,
    is_private_adhoc_room,
    is_thematic_room,
    list_discoverable_thematic_rooms,
    join_thematic_room,
    list_orchestra_archive,
    list_room_pins,
    list_rehearsal_threads,
    musician_section_keys,
    orchestra_archived_q,
    partition_rehearsal_threads,
    post_message,
    remove_private_member,
    remove_thematic_member,
    rename_room,
    replies_prefetch,
    resolve_mentioned_users,
    room_mention_members,
    serialize_mention_members,
    serialize_message,
    sync_musician_to_orchestra,
    sync_musician_to_section_rooms,
    sync_user_to_staff_room,
    toggle_pin,
    toggle_reaction,
    unread_count,
    user_can_access_room,
    user_can_rename_room,
    REHEARSAL_SETLIST_TIP_PREFIX,
    REHEARSAL_THREAD_OPENER_PREFIX,
)
from events.models import Event, EventType, Venue
from planning.models import DateOption, DateProposal, DateVote, EventParticipation, MusicianProfile
from planning.services import ensure_participation_statuses, get_status

User = get_user_model()


@override_settings(
    CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}},
    SMS_BACKEND="console",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class ChatCoreTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_participation_statuses()
        cls.venue = Venue.objects.create(nom="Salle Test", ville="La Roche-sur-Yon")
        cls.etype = EventType.objects.create(nom="Répétition", is_rehearsal=True)
        cls.concert_type = EventType.objects.create(nom="Concert", is_rehearsal=False)
        cls.musician = User.objects.create_user(
            username="chat_musi",
            password="pass",
            email="chat_musi@example.com",
            is_musician=True,
            phone="+33601020304",
            chat_auto_subscribe=True,
        )
        profile = cls.musician.musician_profile
        profile.poste_titulaire = MusicianProfile.Poste.TROMPETTE_1
        profile.save()
        cls.other = User.objects.create_user(
            username="chat_other",
            password="pass",
            email="chat_other@example.com",
            is_musician=True,
            phone="+33601020305",
            chat_auto_subscribe=True,
        )
        other_profile = cls.other.musician_profile
        other_profile.poste_titulaire = MusicianProfile.Poste.TROMPETTE_2
        other_profile.save()

    def test_orchestra_room_on_musician(self):
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        m = ChatMembership.objects.get(room=room, user=self.musician)
        self.assertIsNone(m.left_at)
        self.assertTrue(m.subscribed)

    def test_joy_chat_fab_orchestra_and_unread_conversations(self):
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)
        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("account_home"))
        self.assertContains(r, "joy-chat-fab")
        self.assertContains(r, reverse("chat:room", args=[room.pk]))
        self.assertContains(r, "salon orchestre")
        self.assertNotContains(r, "conversation non lue")

        post_message(room=room, author=self.other, body="Salut l’orchestre")
        r = client.get(reverse("account_home"))
        self.assertContains(r, "joy-chat-fab__count")
        self.assertContains(r, ">1<")
        self.assertContains(r, "1 conversation non lue")

        theme = create_thematic_room(
            "Balade",
            musician_users=[self.musician, self.other],
            created_by=self.other,
        )
        post_message(room=theme, author=self.other, body="On y va ?")
        r = client.get(reverse("account_home"))
        self.assertContains(r, ">2<")
        self.assertContains(r, "2 conversations non lues")

        inside = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(inside.status_code, 200)
        self.assertNotContains(inside, "aria-label=\"Joy Chat")

        outsider = User.objects.create_user(username="chat_out", password="pass")
        client.login(username="chat_out", password="pass")
        r = client.get(reverse("account_home"))
        self.assertNotContains(r, "aria-label=\"Joy Chat")

    def test_staff_room_staff_only(self):
        staff = User.objects.create_user(
            username="chat_staff_room",
            password="pass",
            is_staff=True,
            is_musician=True,
        )
        room = ensure_staff_room()
        self.assertEqual(room.kind, ChatRoom.Kind.STAFF)
        staff_m = ChatMembership.objects.get(room=room, user=staff, left_at__isnull=True)
        self.assertTrue(staff_m.subscribed)
        self.assertFalse(
            ChatMembership.objects.filter(room=room, user=self.musician).exists()
        )
        self.assertTrue(user_can_access_room(staff, room))
        self.assertFalse(user_can_access_room(self.musician, room))

        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:staff"))
        self.assertEqual(r.status_code, 403)
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 403)

        client.login(username="chat_staff_room", password="pass")
        r = client.get(reverse("chat:staff"))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.url, reverse("chat:room", args=[room.pk]))
        sync_user_to_staff_room(staff)
        r = client.get(reverse("chat:list"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Staff")
        self.assertContains(r, reverse("chat:room", args=[room.pk]))

    def test_section_rooms_by_poste_and_chant_in_all(self):
        rooms = {r.section_key: r for r in ensure_section_rooms()}
        self.assertEqual(
            set(rooms),
            {"sax", "trompettes", "trombones", "rythmique"},
        )
        self.assertEqual(rooms["trompettes"].title, "Trompettes & clarinette")

        # Trompettistes → salon trompettes seulement
        sync_musician_to_section_rooms(self.musician)
        sync_musician_to_section_rooms(self.other)
        self.assertEqual(musician_section_keys(self.musician), {"trompettes"})
        self.assertTrue(
            ChatMembership.objects.filter(
                room=rooms["trompettes"],
                user=self.musician,
                left_at__isnull=True,
            ).exists()
        )
        self.assertFalse(
            ChatMembership.objects.filter(
                room=rooms["sax"],
                user=self.musician,
                left_at__isnull=True,
            ).exists()
        )

        # Chanteuse → les 4 salons
        singer = User.objects.create_user(
            username="chat_chant",
            password="pass",
            email="chant@example.com",
            is_musician=True,
            chat_auto_subscribe=True,
        )
        sp = singer.musician_profile
        sp.poste_titulaire = MusicianProfile.Poste.CHANT
        sp.save()
        sync_musician_to_section_rooms(singer)
        self.assertEqual(
            musician_section_keys(singer),
            {"sax", "trompettes", "trombones", "rythmique"},
        )
        for key in rooms:
            self.assertTrue(
                ChatMembership.objects.filter(
                    room=rooms[key], user=singer, left_at__isnull=True
                ).exists(),
                msg=f"chanteuse absente de {key}",
            )

        # Clarinette → même salon que trompettes
        clar = User.objects.create_user(
            username="chat_clar",
            password="pass",
            is_musician=True,
        )
        cp = clar.musician_profile
        cp.poste_titulaire = MusicianProfile.Poste.CLARINETTE
        cp.save()
        sync_musician_to_section_rooms(clar)
        self.assertEqual(musician_section_keys(clar), {"trompettes"})

        # Changement de poste → soft-leave / rejoin
        profile = self.musician.musician_profile
        profile.poste_titulaire = MusicianProfile.Poste.BARYTON
        profile.save()
        sync_musician_to_section_rooms(self.musician)
        self.assertEqual(musician_section_keys(self.musician), {"sax"})
        self.assertTrue(
            ChatMembership.objects.filter(
                room=rooms["sax"], user=self.musician, left_at__isnull=True
            ).exists()
        )
        left_tp = ChatMembership.objects.get(
            room=rooms["trompettes"], user=self.musician
        )
        self.assertIsNotNone(left_tp.left_at)

        # Salon pupitre non quittable
        client = Client()
        client.login(username="chat_chant", password="pass")
        r = client.post(
            reverse("chat:room", args=[rooms["sax"].pk]),
            {"action": "leave"},
        )
        self.assertEqual(r.status_code, 302)
        self.assertTrue(
            ChatMembership.objects.filter(
                room=rooms["sax"], user=singer, left_at__isnull=True
            ).exists()
        )

    def test_remplacant_only_gets_section_room(self):
        rooms = {r.section_key: r for r in ensure_section_rooms()}
        remp = User.objects.create_user(
            username="chat_remp_only",
            password="pass",
            is_musician=True,
            chat_auto_subscribe=True,
        )
        profile = remp.musician_profile
        profile.poste_titulaire = ""
        profile.set_postes_remplacant([MusicianProfile.Poste.BARYTON])
        profile.save()
        sync_musician_to_section_rooms(remp)
        self.assertEqual(musician_section_keys(remp), {"sax"})
        self.assertEqual(profile.section.code, "sax")
        self.assertTrue(
            ChatMembership.objects.filter(
                room=rooms["sax"], user=remp, left_at__isnull=True
            ).exists()
        )
        self.assertFalse(
            ChatMembership.objects.filter(
                room=rooms["trompettes"], user=remp, left_at__isnull=True
            ).exists()
        )

    def test_event_creates_staff_only_room(self):
        staff = User.objects.create_user(
            username="chat_staff",
            password="pass",
            is_staff=True,
            is_musician=True,
        )
        event = Event.objects.create(
            titre="Concert chat",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.make_aware(timezone.datetime(2030, 6, 1, 20, 0)),
            statut="confirme",
        )
        room = ChatRoom.objects.get(event=event)
        self.assertEqual(room.kind, ChatRoom.Kind.EVENT)
        # Plus de convocation auto → salon staff uniquement.
        self.assertFalse(
            EventParticipation.objects.filter(event=event, user=self.musician).exists()
        )
        self.assertFalse(
            ChatMembership.objects.filter(room=room, user=self.musician).exists()
        )
        staff_m = ChatMembership.objects.get(
            room=room, user=staff, left_at__isnull=True
        )
        self.assertTrue(staff_m.subscribed)

    def test_rehearsal_uses_shared_room_not_event_room(self):
        event = Event.objects.create(
            titre="Répé lundi",
            type=self.etype,
            venue=self.venue,
            date_debut=timezone.make_aware(timezone.datetime(2030, 6, 2, 20, 15)),
            statut="confirme",
        )
        self.assertTrue(event.is_rehearsal)
        self.assertFalse(ChatRoom.objects.filter(event=event).exists())
        shared = ensure_rehearsals_room()
        self.assertEqual(shared.kind, ChatRoom.Kind.REHEARSALS)
        self.assertEqual(ensure_event_room(event).pk, shared.pk)

    def test_auto_subscribe_respects_pref(self):
        from planning.services import invite_musician_to_event

        self.musician.chat_auto_subscribe = False
        self.musician.save(update_fields=["chat_auto_subscribe"])
        event = Event.objects.create(
            titre="Sans notification",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.make_aware(timezone.datetime(2030, 7, 1, 20, 0)),
            statut="confirme",
        )
        invite_musician_to_event(event, self.musician, send_notification=False)
        room = ChatRoom.objects.get(event=event)
        membership = ChatMembership.objects.get(room=room, user=self.musician)
        self.assertFalse(membership.subscribed)

    def test_unsubscribe_keeps_membership(self):
        room = ensure_orchestra_room()
        m = sync_musician_to_orchestra(self.musician)
        m.subscribed = False
        m.save(update_fields=["subscribed"])
        m.refresh_from_db()
        self.assertIsNone(m.left_at)
        self.assertFalse(m.subscribed)

    def test_leave_and_rejoin(self):
        from planning.services import invite_musician_to_event

        event = Event.objects.create(
            titre="Quitter",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.make_aware(timezone.datetime(2030, 8, 1, 20, 0)),
            statut="confirme",
        )
        part, _ = invite_musician_to_event(event, self.musician, send_notification=False)
        part.status = get_status("declined")
        part.save(update_fields=["status"])
        room = ChatRoom.objects.get(event=event)
        membership = ChatMembership.objects.get(room=room, user=self.musician)
        membership.leave()
        membership.refresh_from_db()
        self.assertIsNotNone(membership.left_at)
        self.assertFalse(membership.subscribed)

        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.post(reverse("chat:rejoin", args=[room.pk]))
        self.assertEqual(r.status_code, 302)
        membership.refresh_from_db()
        self.assertIsNone(membership.left_at)

    def test_room_list_requires_musician(self):
        outsider = User.objects.create_user(username="outsider", password="pass")
        client = Client()
        client.login(username="outsider", password="pass")
        r = client.get(reverse("chat:list"))
        self.assertEqual(r.status_code, 403)

    def test_room_list_handles_system_last_message(self):
        """Messages système (author=None) ne doivent pas faire planter /chat/."""
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        post_message(
            room=room,
            author=None,
            body="Message système de bienvenue",
            kind=ChatMessage.Kind.SYSTEM,
        )
        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:list"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Système")
        self.assertContains(r, "Message système de bienvenue")

    def test_room_list_shows_unread_message_count(self):
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)
        post_message(room=room, author=self.other, body="Non lu un")
        post_message(room=room, author=self.other, body="Non lu deux")
        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:list"))
        self.assertEqual(r.status_code, 200)
        item = next(i for i in r.context["primary_rooms"] if i["room"].pk == room.pk)
        self.assertEqual(item["unread"], 2)
        self.assertContains(r, "2 messages non lus")

    def test_room_list_excludes_rehearsals_from_evenements(self):
        """L’accordéon Événements ne liste pas les salons liés à une répétition."""
        from planning.services import invite_musician_to_event

        concert = Event.objects.create(
            titre="Concert public JOY",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.make_aware(timezone.datetime(2030, 10, 1, 20, 0)),
            statut="confirme",
        )
        invite_musician_to_event(concert, self.musician, send_notification=False)
        concert_room = ChatRoom.objects.get(event=concert)

        # Ancien salon EVENT encore lié à une répétition (avant le salon unique).
        legacy_rehearsal = Event.objects.create(
            titre="Répé legacy lundi",
            type=self.etype,
            venue=self.venue,
            date_debut=timezone.make_aware(timezone.datetime(2030, 10, 6, 20, 15)),
            statut="confirme",
        )
        legacy_room = ChatRoom.objects.create(
            kind=ChatRoom.Kind.EVENT,
            title=legacy_rehearsal.titre,
            event=legacy_rehearsal,
            is_active=True,
        )
        ChatMembership.objects.create(room=legacy_room, user=self.musician)

        shared = ensure_rehearsals_room()
        ChatMembership.objects.get_or_create(room=shared, user=self.musician)

        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:list"))
        self.assertEqual(r.status_code, 200)

        event_room_ids = {item["room"].pk for item in r.context["event_rooms"]}
        self.assertIn(concert_room.pk, event_room_ids)
        self.assertNotIn(legacy_room.pk, event_room_ids)
        self.assertContains(r, "Concert public JOY")
        self.assertNotContains(r, "Répé legacy lundi")

        legacy_room.refresh_from_db()
        self.assertFalse(legacy_room.is_active)

        primary_ids = {item["room"].pk for item in r.context["primary_rooms"]}
        self.assertIn(shared.pk, primary_ids)

    def test_room_list_orders_by_last_message(self):
        """Les salons sont triés du plus récent message au plus ancien."""
        orchestra = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        thematic = create_thematic_room(
            title="Salon récent",
            musician_users=[self.musician],
            created_by=self.musician,
        )

        older = timezone.now() - timedelta(hours=2)
        newer = timezone.now() - timedelta(minutes=5)
        msg_orch = post_message(room=orchestra, author=self.musician, body="Ancien")
        ChatMessage.objects.filter(pk=msg_orch.pk).update(created_at=older)
        msg_them = post_message(room=thematic, author=self.musician, body="Récent")
        ChatMessage.objects.filter(pk=msg_them.pk).update(created_at=newer)

        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:list"))
        self.assertEqual(r.status_code, 200)
        primary = r.context["primary_rooms"]
        member_rooms = [i for i in primary if not i.get("can_join")]
        ids = [i["room"].pk for i in member_rooms]
        self.assertLess(ids.index(thematic.pk), ids.index(orchestra.pk))

    def test_event_room_shows_event_intro(self):
        from planning.services import invite_musician_to_event

        event = Event.objects.create(
            titre="Concert intro",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.make_aware(timezone.datetime(2030, 9, 15, 20, 0)),
            statut="confirme",
            organisme="Festival Test",
        )
        invite_musician_to_event(event, self.musician, send_notification=False)
        room = ChatRoom.objects.get(event=event)
        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Infos de l’événement")
        self.assertContains(r, "Salle Test")
        self.assertContains(r, "Festival Test")
        self.assertContains(r, "Voir le détail planning")
        self.assertContains(r, reverse("planning:event_detail", args=[event.pk]))
        self.assertContains(
            r,
            f'class="chat-room__home" href="{reverse("planning:dashboard")}"',
        )
        self.assertContains(r, "Retour au planning")

    def test_composer_send_stays_visible_when_tools_hide(self):
        """Envoyer reste hors x-show des outils (clavier / mobile)."""
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        tools_at = html.find("chat-composer__tools")
        send_at = html.find('class="chat-send"')
        self.assertGreater(tools_at, 0)
        self.assertGreater(send_at, tools_at)
        tools_chunk = html[tools_at:tools_at + 220]
        self.assertIn('x-show="composerToolsVisible"', tools_chunk)
        row_at = html.find("chat-composer__row")
        row_chunk = html[row_at:row_at + 80]
        self.assertNotIn("x-show=", row_chunk)
        self.assertNotIn("Insérer un emoji", html)
        self.assertIn(":aria-label=\"editingId ? 'Enregistrer' : 'Envoyer'\"", html)
        self.assertIn("chat-send__icon", html)
        from pathlib import Path
        js = (Path(__file__).resolve().parent / "static" / "chat" / "room.js").read_text()
        self.assertNotIn("keyboardInset > 120", js)

    def test_composer_grows_to_six_lines_without_covering_last_message(self):
        """Le champ monte jusqu’à 6 lignes, sans plafond au tiers d’écran,
        et le fil garde le dernier message visible."""
        from pathlib import Path

        root = Path(__file__).resolve().parent
        js = (root / "static" / "chat" / "room.js").read_text()
        css = (root / "static" / "chat" / "room.css").read_text()
        self.assertIn("_editorHeightForLines(el, 6)", js)
        self.assertIn("_editorHeightForLines(el, 5)", js)
        self.assertIn("if (this.replyTo)", js)
        self.assertIn("_lastMessageReserve", js)
        self.assertIn("_pinLastMessage", js)
        self.assertNotIn("viewH * 0.32", js)
        self.assertNotIn("lineCap = 148", js)
        self.assertIn("max-height: calc(1.3em * 6 + .9rem + 2px)", css)
        self.assertNotIn("max-height: 9rem", css)

    def test_enter_inserts_newline_not_send(self):
        """Entrée n’envoie plus : hint enter, JS sans envoi tactile, bouton Envoyer."""
        from pathlib import Path

        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('enterkeyhint="enter"', html)
        self.assertNotIn("? 'enter' : 'send'", html)
        self.assertIn('class="chat-send"', html)
        js = (Path(__file__).resolve().parent / "static" / "chat" / "room.js").read_text()
        self.assertNotIn("return !this._isDesktopKeyboard();", js)
        self.assertIn("onComposerSubmit", js)
        self.assertIn("ctrlKey || ev.metaKey", js)

    def test_swipe_right_replies_to_message(self):
        """Glisser un message vers la droite prépare la réponse ; le bouton reste."""
        from pathlib import Path

        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('class="chat-msg-swipe"', html)
        self.assertIn('class="chat-msg-swipe__hint"', html)
        self.assertIn("chat-msg-swipe--mine", html)
        self.assertIn("msg.author_id === currentUserId && !msg.highlight", html)
        self.assertIn('aria-label="Répondre"', html)
        root = Path(__file__).resolve().parent
        js = (root / "static" / "chat" / "room.js").read_text()
        css = (root / "static" / "chat" / "room.css").read_text()
        self.assertIn("bindReplySwipe", js)
        self.assertIn("room.startReply(msg)", js)
        self.assertIn(".chat-msg-swipe__hint", css)
        self.assertIn(".chat-msg-swipe.is-armed", css)
        swipe = css.split(".chat-msg-swipe {", 1)[1].split("}", 1)[0]
        self.assertIn("align-self: flex-start", swipe)
        self.assertIn("width: fit-content", swipe)
        self.assertIn("max-width: min(34rem, 94%)", swipe)
        self.assertNotIn("align-self: stretch", swipe)
        mine = css.split(".chat-msg-swipe--mine {", 1)[1].split("}", 1)[0]
        self.assertIn("align-self: flex-end", mine)
        self.assertNotIn("width:", mine)
        bubble_mine = css.split(".chat-msg--mine {", 1)[1].split("}", 1)[0]
        self.assertNotIn("align-self:", bubble_mine)
        self.assertIn(
            ".chat-msg-swipe,\n    .chat-msg-swipe--mine { max-width: min(34rem, 78%); }",
            css,
        )

    def test_room_detail_does_not_leak_history_as_flash(self):
        """Collision django.contrib.messages : l’historique ne doit pas s’afficher en haut."""
        from django.contrib.messages.storage.fallback import FallbackStorage

        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)
        body = "C'est ici que vous pouvez m'envoyer des remarques"
        msg = post_message(room=room, author=self.other, body=body)
        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        # Présent dans le JSON du fil, pas comme flash « #id preview ».
        self.assertContains(r, body)
        self.assertNotContains(r, f"#{msg.pk} {body[:40]}")
        self.assertIsInstance(r.context["messages"], FallbackStorage)
        self.assertIn("messages_data", r.context)
        self.assertEqual(len(r.context["messages_data"]), 1)

    def _post_aged_message(self, room, author, body, *, days=40):
        msg = post_message(room=room, author=author, body=body)
        ChatMessage.objects.filter(pk=msg.pk).update(
            created_at=timezone.now() - timedelta(days=days)
        )
        msg.refresh_from_db()
        return msg

    def test_orchestra_archives_old_read_messages_per_user(self):
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)
        old_read = self._post_aged_message(room, self.other, "vieux lu", days=40)
        old_unread = self._post_aged_message(room, self.other, "vieux non lu", days=40)
        recent = post_message(room=room, author=self.other, body="récent")
        last_read = timezone.now() - timedelta(days=35)
        ChatMessage.objects.filter(pk=old_unread.pk).update(
            created_at=timezone.now() - timedelta(days=32)
        )
        old_unread.refresh_from_db()
        ChatMembership.objects.filter(room=room, user=self.musician).update(
            last_read_at=last_read
        )

        archived_ids = set(
            ChatMessage.objects.filter(room=room)
            .filter(orchestra_archived_q(self.musician.pk, last_read))
            .values_list("pk", flat=True)
        )
        self.assertIn(old_read.pk, archived_ids)
        self.assertNotIn(old_unread.pk, archived_ids)
        self.assertNotIn(recent.pk, archived_ids)

        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.context["archive_enabled"])
        live_ids = {m["id"] for m in r.context["messages_data"]}
        self.assertNotIn(old_read.pk, live_ids)
        self.assertIn(old_unread.pk, live_ids)
        self.assertIn(recent.pk, live_ids)
        self.assertContains(r, 'aria-label="Messages archivés"')
        self.assertGreaterEqual(r.context["archive_count"], 1)

        api = client.get(
            reverse("chat:api_archive", args=[room.pk]),
            {"as_of": last_read.isoformat()},
        )
        self.assertEqual(api.status_code, 200)
        data = api.json()
        self.assertTrue(data["ok"])
        archive_ids = {m["id"] for m in data["messages"]}
        self.assertIn(old_read.pk, archive_ids)
        self.assertNotIn(old_unread.pk, archive_ids)
        self.assertNotIn(recent.pk, archive_ids)

    def test_orchestra_archive_skips_other_rooms(self):
        staff = User.objects.create_user(
            username="chat_arch_staff",
            password="pass",
            is_staff=True,
            is_musician=True,
        )
        room = ensure_staff_room()
        sync_user_to_staff_room(staff)
        old = self._post_aged_message(room, staff, "vieux staff", days=40)
        ChatMembership.objects.filter(room=room, user=staff).update(
            last_read_at=timezone.now()
        )
        client = Client()
        client.login(username="chat_arch_staff", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.context["archive_enabled"])
        self.assertIn(old.pk, {m["id"] for m in r.context["messages_data"]})
        self.assertNotContains(r, 'aria-label="Messages archivés"')
        api = client.get(reverse("chat:api_archive", args=[room.pk]))
        self.assertEqual(api.status_code, 400)

    def test_orchestra_edited_old_message_stays_live(self):
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)
        msg = self._post_aged_message(room, self.other, "ancien", days=40)
        ChatMessage.objects.filter(pk=msg.pk).update(
            edited_at=timezone.now() - timedelta(days=1)
        )
        last_read = timezone.now()
        self.assertFalse(
            ChatMessage.objects.filter(pk=msg.pk)
            .filter(orchestra_archived_q(self.musician.pk, last_read))
            .exists()
        )
        payload = list_orchestra_archive(
            room, self.musician, last_read_at=last_read
        )
        self.assertNotIn(msg.pk, {m["id"] for m in payload["messages"]})

    def test_orchestra_archive_as_of_empty_ignores_this_visit_watermark(self):
        """Premier passage : as_of vide = pas encore lu, les vieux restent hors archive."""
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)
        old = self._post_aged_message(room, self.other, "jamais lu", days=40)
        ChatMembership.objects.filter(room=room, user=self.musician).update(
            last_read_at=None
        )
        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        live_ids = {m["id"] for m in r.context["messages_data"]}
        self.assertIn(old.pk, live_ids)
        api = client.get(reverse("chat:api_archive", args=[room.pk]), {"as_of": ""})
        self.assertEqual(api.status_code, 200)
        archive_ids = {m["id"] for m in api.json()["messages"]}
        self.assertNotIn(old.pk, archive_ids)

    def test_post_message_and_attachment(self):
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        msg = post_message(room=room, author=self.musician, body="Hello")
        self.assertEqual(msg.body, "Hello")

        f = SimpleUploadedFile(
            "score.pdf", b"%PDF-1.4 test", content_type="application/pdf"
        )
        msg2 = post_message(room=room, author=self.musician, body="", files=[f])
        self.assertEqual(msg2.attachments.count(), 1)

        f2 = SimpleUploadedFile(
            "notes.txt", b"hello notes", content_type="text/plain"
        )
        f3 = SimpleUploadedFile(
            "score2.pdf", b"%PDF-1.4 two", content_type="application/pdf"
        )
        msg3 = post_message(
            room=room, author=self.musician, body="multi", files=[f2, f3]
        )
        self.assertEqual(msg3.attachments.count(), 2)

    def test_attachment_over_20mb_is_rejected(self):
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        limit = 2 * 1024 * 1024
        f = SimpleUploadedFile(
            "trop-gros.pdf",
            b"%PDF" + b"x" * limit,
            content_type="application/pdf",
        )
        with override_settings(CHAT_ATTACHMENT_MAX_BYTES=limit):
            with self.assertRaises(ValueError) as ctx:
                post_message(room=room, author=self.musician, body="", files=[f])
        self.assertIn("2 Mo", str(ctx.exception))

    @override_settings(DATA_UPLOAD_MAX_MEMORY_SIZE=512)
    def test_pdf_above_django_memory_limit_uploads(self):
        """Le middleware ne doit pas rejeter un PDF > DATA_UPLOAD_MAX_MEMORY_SIZE."""
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        payload = b"%PDF-1.4 " + (b"x" * 2000)
        upload = SimpleUploadedFile(
            "partition.pdf", payload, content_type="application/pdf"
        )
        client = Client()
        client.login(username="chat_musi", password="pass")
        response = client.post(
            reverse("chat:api_send", args=[room.pk]),
            {"body": "partition", "files": upload},
        )
        self.assertEqual(response.status_code, 200, response.content[:400])
        data = response.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["message"]["attachments"][0]["name"], "partition.pdf")

    def test_pdf_attachment_download_vs_inline_preview(self):
        """PDF chat : téléchargement octet-stream ; inline pour la modale."""
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        f = SimpleUploadedFile(
            "Facture-JOY.pdf", b"%PDF-1.4 facture", content_type="application/pdf"
        )
        msg = post_message(room=room, author=self.musician, body="", files=[f])
        att = msg.attachments.get()
        self.assertTrue(att.is_pdf)
        url = reverse("chat:attachment", args=[att.pk])
        client = Client()
        client.login(username="chat_musi", password="pass")
        dl = client.get(url)
        self.assertEqual(dl.status_code, 200)
        disp = dl.get("Content-Disposition", "")
        self.assertIn("attachment", disp)
        self.assertIn("Facture-JOY.pdf", disp)
        self.assertEqual(dl.get("Content-Type"), "application/octet-stream")
        body = b"".join(dl.streaming_content) if dl.streaming else dl.content
        self.assertTrue(body.startswith(b"%PDF"))
        preview = client.get(url, {"inline": "1"})
        self.assertEqual(preview.status_code, 200)
        preview_disp = preview.get("Content-Disposition", "")
        self.assertIn("inline", preview_disp)
        self.assertEqual(preview.get("Content-Type"), "application/pdf")
        self.assertEqual(preview.get("X-Frame-Options"), "SAMEORIGIN")
        self.assertNotIn("Content-Security-Policy", preview)

    def test_edit_message_attachments(self):
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        f1 = SimpleUploadedFile(
            "a.pdf", b"%PDF-1.4 a", content_type="application/pdf"
        )
        f2 = SimpleUploadedFile(
            "b.txt", b"bbb", content_type="text/plain"
        )
        msg = post_message(
            room=room, author=self.musician, body="avec PJ", files=[f1, f2]
        )
        self.assertEqual(msg.attachments.count(), 2)
        ids = list(msg.attachments.order_by("pk").values_list("pk", flat=True))

        edited = edit_message(
            message=msg,
            editor=self.musician,
            body="sans une",
            remove_attachment_ids=[ids[0]],
        )
        self.assertEqual(edited.attachments.count(), 1)
        self.assertEqual(edited.attachments.first().pk, ids[1])

        f3 = SimpleUploadedFile(
            "c.pdf", b"%PDF-1.4 c", content_type="application/pdf"
        )
        edited2 = edit_message(
            message=edited,
            editor=self.musician,
            body="",
            files=[f3],
        )
        self.assertEqual(edited2.body, "")
        self.assertEqual(edited2.attachments.count(), 2)

        # Vider totalement → refusé
        rem = list(edited2.attachments.values_list("pk", flat=True))
        with self.assertRaises(ValueError):
            edit_message(
                message=edited2,
                editor=self.musician,
                body="",
                remove_attachment_ids=rem,
            )

        client = Client()
        client.login(username="chat_musi", password="pass")
        f4 = SimpleUploadedFile(
            "d.txt", b"ddd", content_type="text/plain"
        )
        r = client.post(
            reverse("chat:api_edit", args=[room.pk]),
            {
                "message_id": edited2.pk,
                "body": "api edit",
                "remove_attachment_ids": rem[:1],
                "files": f4,
            },
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["message"]["body"], "api edit")
        self.assertEqual(len(data["message"]["attachments"]), 2)

    def test_author_can_delete_own_message(self):
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)
        msg = post_message(room=room, author=self.musician, body="À effacer")
        reply_before = post_message(
            room=room,
            author=self.other,
            body="Réponse avant suppression",
            reply_to=msg,
        )

        with self.assertRaises(ValueError):
            delete_message(message=msg, actor=self.other)

        deleted = delete_message(message=msg, actor=self.musician)
        self.assertTrue(deleted.is_deleted)
        payload = serialize_message(deleted, viewer=self.other)
        self.assertTrue(payload["deleted"])
        self.assertEqual(payload["body"], "")
        self.assertEqual(payload["attachments"], [])

        # Soft-deleted : absent de l’historique salon (pas de placeholder UI).
        self.assertFalse(
            ChatMessage.objects.filter(
                room=room, deleted_at__isnull=True, pk=deleted.pk
            ).exists()
        )

        reply_payload = serialize_message(
            ChatMessage.objects.select_related("reply_to", "reply_to__author")
            .prefetch_related("reply_to__attachments")
            .get(pk=reply_before.pk),
            viewer=self.other,
        )
        self.assertEqual(reply_payload["reply_to"]["body_preview"], "…")
        self.assertTrue(reply_payload["reply_to"]["deleted"])

        with self.assertRaises(ValueError):
            delete_message(message=deleted, actor=self.musician)

        client = Client()
        client.login(username="chat_musi", password="pass")
        other_msg = post_message(room=room, author=self.musician, body="Via API")
        r = client.post(
            reverse("chat:api_delete", args=[room.pk]),
            {"message_id": other_msg.pk},
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["message"]["deleted"])

        client.logout()
        client.login(username="chat_other", password="pass")
        third = post_message(room=room, author=self.musician, body="Pas à toi")
        r = client.post(
            reverse("chat:api_delete", args=[room.pk]),
            {"message_id": third.pk},
        )
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.json()["ok"])

    def test_digest_command(self):
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)
        post_message(room=room, author=self.other, body="Ping digest")

        out = StringIO()
        call_command("chat_send_digests", stdout=out)
        membership = ChatMembership.objects.get(room=room, user=self.musician)
        self.assertGreater(membership.last_digested_message_id, 0)

    def test_chat_prefs_view(self):
        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:prefs"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Réponses à mes messages")
        r = client.post(
            reverse("chat:prefs"),
            {
                "notify_frequency": "realtime",
                "notify_digest_hour": 18,
                "notify_digest_weekday": 0,
                "chat_auto_subscribe": False,
            },
        )
        self.assertEqual(r.status_code, 302)
        self.musician.refresh_from_db()
        self.assertFalse(self.musician.chat_auto_subscribe)

    def test_message_reactions_like_and_hide(self):
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)
        msg = post_message(room=room, author=self.other, body="Réagissez")

        up = toggle_reaction(
            message=msg, user=self.musician, value=ChatMessageReaction.Value.UP
        )
        self.assertEqual(up["likes"], 1)
        self.assertEqual(up["mine"], "up")
        self.assertFalse(up["hidden"])

        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.post(
            reverse("chat:api_react", args=[room.pk]),
            {"message_id": msg.pk, "value": "down"},
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["likes"], 0)
        self.assertEqual(data["mine"], "down")
        self.assertTrue(data["hidden"])

        msg.refresh_from_db()
        payload = serialize_message(msg, viewer=self.musician)
        self.assertTrue(payload["hidden"])
        self.assertEqual(payload["likes"], 0)
        payload_other = serialize_message(msg, viewer=self.other)
        self.assertFalse(payload_other["hidden"])
        self.assertEqual(payload_other["author_tint"], "#f6e7db")

    def test_pin_message_is_shared_in_the_room(self):
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)
        msg = post_message(
            room=room, author=self.other, body="Apporter les pupitres samedi"
        )
        card = toggle_pin(message=msg, user=self.musician)
        self.assertTrue(card["pinned"])
        self.assertEqual(card["body_preview"], "Apporter les pupitres samedi")
        self.assertEqual(card["pinned_by_name"], self.musician.username)
        self.assertTrue(ChatMessagePin.objects.filter(message=msg, room=room).exists())

        payload = serialize_message(
            ChatMessage.objects.get(pk=msg.pk), viewer=self.other
        )
        self.assertTrue(payload["pinned"])
        self.assertEqual(payload["pinned_by_name"], self.musician.username)
        listed = list_room_pins(room)
        self.assertEqual([p["id"] for p in listed], [msg.pk])

        client = Client()
        client.login(username="chat_other", password="pass")
        listing = client.get(reverse("chat:api_pins", args=[room.pk]))
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.json()["pins"][0]["id"], msg.pk)

        off = client.post(
            reverse("chat:api_pin", args=[room.pk]),
            {"message_id": msg.pk},
        )
        self.assertEqual(off.status_code, 200)
        self.assertFalse(off.json()["pin"]["pinned"])
        self.assertEqual(list_room_pins(room), [])

        again = toggle_pin(message=msg, user=self.musician)
        self.assertTrue(again["pinned"])
        delete_message(message=msg, actor=self.other)
        self.assertFalse(ChatMessagePin.objects.filter(message=msg).exists())
        self.assertEqual(list_room_pins(room), [])

        secret = create_private_room("Secret", created_by=self.musician)
        hidden = post_message(room=secret, author=self.musician, body="Confidentiel")
        denied = client.post(
            reverse("chat:api_pin", args=[secret.pk]),
            {"message_id": hidden.pk},
        )
        self.assertEqual(denied.status_code, 403)

        with patch("chat.services.CHAT_PIN_LIMIT", 1):
            other_msg = post_message(room=room, author=self.other, body="Deuxième rappel")
            kept = toggle_pin(message=other_msg, user=self.musician)
            self.assertTrue(kept["pinned"])
            extra = post_message(room=room, author=self.other, body="Trop")
            with self.assertRaises(ValueError):
                toggle_pin(message=extra, user=self.musician)
            blocked = client.post(
                reverse("chat:api_pin", args=[room.pk]),
                {"message_id": extra.pk},
            )
            self.assertEqual(blocked.status_code, 400)
            self.assertIn("Limite", blocked.json()["error"])

    def test_pin_controls_swipe_and_composer(self):
        """Épingle dans les actions, glissement vers la gauche, accès à côté d’Envoyer."""
        from pathlib import Path

        repo = Path(__file__).resolve().parents[1]
        html = (repo / "templates/chat/_room_thread_composer.html").read_text()
        detail = (repo / "templates/chat/room_detail.html").read_text()
        embed = (repo / "templates/chat/_room_embed.html").read_text()
        self.assertIn("apiPinUrl", detail)
        self.assertIn("pins_data|json_script:pins_script_id", detail)
        self.assertIn("apiPinUrl", embed)
        self.assertIn("chat-msg-swipe__hint--pin", html)
        self.assertIn("Épingler", html)
        self.assertIn('class="chat-pins-btn"', html)
        self.assertIn("Messages épinglés", html)
        self.assertIn("Visibles par tout le salon", html)
        tools_at = html.find("chat-composer__tools")
        pins_at = html.find('class="chat-pins-btn"')
        send_at = html.find('class="chat-send"')
        self.assertGreater(pins_at, tools_at)
        self.assertGreater(send_at, pins_at)
        root = Path(__file__).resolve().parent
        js = (root / "static" / "chat" / "room.js").read_text()
        css = (root / "static" / "chat" / "room.css").read_text()
        self.assertIn("mx < 0 ? 'pin' : 'reply'", js)
        self.assertIn("room.togglePinById(id)", js)
        self.assertIn("room.startReply(msg)", js)
        self.assertIn("togglePinsSheet", js)
        self.assertIn(".chat-msg-swipe__hint--pin", css)
        self.assertIn(".chat-msg-swipe.is-armed", css)
        pins_rule = css.split(".chat-pins-btn {", 1)[1].split("}", 1)[0]
        self.assertIn("margin-left: auto", pins_rule)
        send_rule = css.split(".chat-send {", 1)[1].split("}", 1)[0]
        self.assertNotIn("margin-left", send_rule)

    def test_reply_to_message(self):
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)
        parent = post_message(room=room, author=self.other, body="Question initiale")
        reply = post_message(
            room=room,
            author=self.musician,
            body="Voici ma réponse",
            reply_to=parent,
        )
        self.assertEqual(reply.reply_to_id, parent.pk)
        payload = serialize_message(reply, viewer=self.musician)
        self.assertIsNotNone(payload["reply_to"])
        self.assertEqual(payload["reply_to"]["id"], parent.pk)
        self.assertTrue(payload["reply_to"]["author_name"])
        self.assertEqual(payload["reply_to"]["body_preview"], "Question initiale")

        parent_payload = serialize_message(
            ChatMessage.objects.get(pk=parent.pk), viewer=self.musician
        )
        self.assertEqual(parent_payload["replies_count"], 1)
        self.assertEqual(parent_payload["first_reply_id"], reply.pk)

        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.post(
            reverse("chat:api_send", args=[room.pk]),
            {"body": "Via API", "reply_to_id": parent.pk},
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["message"]["reply_to"]["id"], parent.pk)

        parent_payload = serialize_message(
            ChatMessage.objects.prefetch_related(replies_prefetch()).get(pk=parent.pk),
            viewer=self.musician,
        )
        self.assertEqual(parent_payload["replies_count"], 2)
        self.assertEqual(parent_payload["first_reply_id"], reply.pk)

        # ID invalide / autre salon → message sans reply
        orphan = post_message(
            room=room, author=self.musician, body="Sans parent", reply_to_id=999999
        )
        self.assertIsNone(orphan.reply_to_id)
        orphan_payload = serialize_message(orphan, viewer=self.musician)
        self.assertEqual(orphan_payload["replies_count"], 0)
        self.assertIsNone(orphan_payload["first_reply_id"])

    def test_mention_resolve_and_notify(self):
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)

        self.assertEqual(
            extract_mention_tokens("@chat_other salut\n@inconnu"),
            ["chat_other", "inconnu"],
        )
        # Préfixe incomplet (comme @thierry.b) → pas de match
        self.assertEqual(
            resolve_mentioned_users(room, "@chat_oth hello", exclude_user=self.musician),
            [],
        )
        matched = resolve_mentioned_users(
            room, "Coucou @chat_other !", exclude_user=self.musician
        )
        self.assertEqual([u.pk for u in matched], [self.other.pk])

        # @Prénom (handle) aussi résolu
        other_handle = assign_mention_handles(
            [self.musician, self.other]
        )[self.other.pk]
        matched_handle = resolve_mentioned_users(
            room, f"Coucou @{other_handle} !", exclude_user=self.musician
        )
        self.assertEqual([u.pk for u in matched_handle], [self.other.pk])

        from unittest.mock import patch

        with patch("users.notify.notify_users", return_value=1) as notify:
            post_message(
                room=room,
                author=self.musician,
                body="@chat_other tu es là ?",
            )
            self.assertTrue(notify.called)
            args, kwargs = notify.call_args
            users = list(args[0])
            self.assertEqual([u.pk for u in users], [self.other.pk])
            self.assertNotIn(self.musician.pk, [u.pk for u in users])
            self.assertIn("interpelle", kwargs["body"])
            self.assertIn("dans", kwargs["body"])
            self.assertIn(room.title, kwargs["body"])

        with patch("users.notify.notify_users", return_value=1) as notify:
            parent = post_message(room=room, author=self.other, body="Ping")
            notify.reset_mock()
            post_message(
                room=room,
                author=self.musician,
                body="Réponse sans @",
                reply_to=parent,
            )
            self.assertTrue(notify.called)
            users = list(notify.call_args[0][0])
            self.assertEqual([u.pk for u in users], [self.other.pk])
            self.assertNotIn(self.musician.pk, [u.pk for u in users])
            kwargs = notify.call_args[1]
            self.assertEqual(kwargs.get("notify_type"), "chat_reply")
            self.assertFalse(kwargs.get("force_immediate"))
            self.assertIn("répondu", kwargs["body"])
            self.assertIn("dans", kwargs["body"])
            self.assertIn(room.title, kwargs["body"])

        # L’auteur ne reçoit aucune notif pour son propre message
        # (ni message simple, ni auto-@mention, ni auto-réponse)
        with patch("users.notify.notify_users", return_value=1) as notify:
            post_message(
                room=room,
                author=self.musician,
                body="Message sans destinataire",
            )
            self.assertFalse(notify.called)

        with patch("users.notify.notify_users", return_value=1) as notify:
            post_message(
                room=room,
                author=self.musician,
                body="@chat_musi hello moi",
            )
            self.assertFalse(notify.called)

        with patch("users.notify.notify_users", return_value=1) as notify:
            own = post_message(room=room, author=self.musician, body="Parent")
            notify.reset_mock()
            post_message(
                room=room,
                author=self.musician,
                body="Réponse à moi-même",
                reply_to=own,
            )
            self.assertFalse(notify.called)

        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "chat-members-")
        self.assertContains(r, "chat_other")

    def test_mention_handles_disambiguate_same_first_name(self):
        a = User.objects.create_user(
            username="stephane.gallet",
            password="pass",
            first_name="Stéphane",
            last_name="Gallet",
            is_musician=True,
        )
        b = User.objects.create_user(
            username="stephane.poussin",
            password="pass",
            first_name="Stéphane",
            last_name="Poussin",
            is_musician=True,
        )
        c = User.objects.create_user(
            username="adrien.pubert",
            password="pass",
            first_name="Adrien",
            last_name="Pubert",
            is_musician=True,
        )
        handles = assign_mention_handles([a, b, c])
        self.assertEqual(handles[c.pk], "Adrien")
        self.assertEqual(handles[a.pk], "Stéphane G")
        self.assertEqual(handles[b.pk], "Stéphane P")

        # Préfixe plus long si la 1re lettre du nom est identique
        d1 = User.objects.create_user(
            username="jean.dupont",
            password="pass",
            first_name="Jean",
            last_name="Dupont",
            is_musician=True,
        )
        d2 = User.objects.create_user(
            username="jean.durand",
            password="pass",
            first_name="Jean",
            last_name="Durand",
            is_musician=True,
        )
        handles2 = assign_mention_handles([d1, d2])
        self.assertEqual(handles2[d1.pk], "Jean Dup")
        self.assertEqual(handles2[d2.pk], "Jean Dur")

        payload = serialize_mention_members([a, b, c])
        by_id = {row["id"]: row for row in payload}
        self.assertEqual(by_id[a.pk]["handle"], "Stéphane G")
        self.assertEqual(by_id[c.pk]["handle"], "Adrien")

        room = ensure_orchestra_room()
        sync_musician_to_orchestra(a)
        sync_musician_to_orchestra(b)
        matched = resolve_mentioned_users(room, "@Stéphane G salut", exclude_user=c)
        self.assertEqual([u.pk for u in matched], [a.pk])

    def test_edit_message_marks_unread(self):
        from django.utils import timezone

        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)
        msg = post_message(room=room, author=self.musician, body="Version 1")

        # Destinataire a lu le salon
        membership = ChatMembership.objects.get(room=room, user=self.other)
        membership.last_read_at = timezone.now()
        membership.save(update_fields=["last_read_at"])
        self.assertEqual(unread_count(membership), 0)

        edited = edit_message(message=msg, editor=self.musician, body="Version 2")
        self.assertIsNotNone(edited.edited_at)
        self.assertEqual(edited.body, "Version 2")
        payload = serialize_message(edited)
        self.assertEqual(payload["body"], "Version 2")
        self.assertIsNotNone(payload["edited_at"])

        membership.refresh_from_db()
        self.assertEqual(unread_count(membership), 1)

        # Autrui ne peut pas éditer
        with self.assertRaises(ValueError):
            edit_message(message=msg, editor=self.other, body="Hack")

        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.post(
            reverse("chat:api_edit", args=[room.pk]),
            {"message_id": msg.pk, "body": "Version 3"},
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["message"]["body"], "Version 3")

    def test_read_receipts_via_watermark(self):
        from datetime import timedelta

        from django.utils import timezone

        from chat.services import mark_room_read, room_read_cursors

        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)
        msg = post_message(room=room, author=self.musician, body="Bonjour")

        # Personne n’a encore de curseur (sauf si sync a lu — non)
        ChatMembership.objects.filter(room=room).update(last_read_at=None)
        self.assertEqual(room_read_cursors(room), [])

        cursor = mark_room_read(room, self.other, broadcast=True)
        self.assertIsNotNone(cursor)
        self.assertEqual(cursor["user_id"], self.other.pk)
        self.assertTrue(cursor["last_read_at"])

        cursors = room_read_cursors(room)
        self.assertEqual(len(cursors), 1)
        self.assertEqual(cursors[0]["user_id"], self.other.pk)

        # Le destinataire a lu après l’envoi → message couvert
        membership = ChatMembership.objects.get(room=room, user=self.other)
        self.assertIsNotNone(membership.last_read_at)
        self.assertGreaterEqual(membership.last_read_at, msg.created_at)

        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "chat-reads-")
        self.assertContains(r, "api/read/")

        client.login(username="chat_other", password="pass")
        # Remettre un curseur ancien pour tester l’API
        ChatMembership.objects.filter(room=room, user=self.other).update(
            last_read_at=timezone.now() - timedelta(hours=1)
        )
        r = client.post(reverse("chat:api_read", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["cursor"]["user_id"], self.other.pk)
        membership.refresh_from_db()
        self.assertGreater(
            membership.last_read_at, timezone.now() - timedelta(minutes=1)
        )

    def test_opening_room_does_not_mark_read(self):
        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)
        post_message(room=room, author=self.other, body="Pas encore lu")
        ChatMembership.objects.filter(room=room, user=self.musician).update(
            last_read_at=None
        )
        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        membership = ChatMembership.objects.get(room=room, user=self.musician)
        self.assertIsNone(membership.last_read_at)
        self.assertEqual(unread_count(membership), 1)

    def test_api_read_advances_up_to_message_only(self):
        from chat.services import mark_room_read

        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)
        first = post_message(room=room, author=self.other, body="Premier")
        second = post_message(room=room, author=self.other, body="Deuxième")
        t1 = timezone.now() - timedelta(minutes=2)
        t2 = timezone.now() - timedelta(minutes=1)
        ChatMessage.objects.filter(pk=first.pk).update(created_at=t1)
        ChatMessage.objects.filter(pk=second.pk).update(created_at=t2)
        first.refresh_from_db()
        second.refresh_from_db()
        ChatMembership.objects.filter(room=room, user=self.musician).update(
            last_read_at=None
        )

        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.post(
            reverse("chat:api_read", args=[room.pk]),
            {"message_id": first.pk},
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        membership = ChatMembership.objects.get(room=room, user=self.musician)
        self.assertEqual(membership.last_read_at, first.created_at)
        self.assertEqual(unread_count(membership), 1)

        r2 = client.post(
            reverse("chat:api_read", args=[room.pk]),
            {"message_id": second.pk},
        )
        self.assertEqual(r2.status_code, 200)
        membership.refresh_from_db()
        self.assertEqual(membership.last_read_at, second.created_at)
        self.assertEqual(unread_count(membership), 0)

        later = timezone.now()
        ChatMembership.objects.filter(room=room, user=self.musician).update(
            last_read_at=later
        )
        mark_room_read(room, self.musician, up_to=first.created_at)
        membership.refresh_from_db()
        self.assertEqual(membership.last_read_at, later)

        bad = client.post(
            reverse("chat:api_read", args=[room.pk]),
            {"message_id": 999999},
        )
        self.assertEqual(bad.status_code, 400)

    def test_rehearsal_room_gets_setlist_tip_once(self):
        room = ensure_rehearsals_room()
        tips = ChatMessage.objects.filter(
            room=room,
            kind=ChatMessage.Kind.SYSTEM,
            body__startswith=REHEARSAL_SETLIST_TIP_PREFIX,
        )
        self.assertEqual(tips.count(), 1)
        tip = tips.get()
        # Tip auto : digéré pour les membres déjà présents (pas d’alerte chat).
        for m in ChatMembership.objects.filter(room=room, left_at__isnull=True):
            self.assertGreaterEqual(m.last_digested_message_id, tip.pk)
        self.assertIsNone(ensure_rehearsal_setlist_tip(room))
        self.assertEqual(tips.count(), 1)
        ensure_rehearsals_room()
        self.assertEqual(tips.count(), 1)

    def test_concert_room_has_no_setlist_tip(self):
        event = Event.objects.create(
            titre="Concert sans tip",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.make_aware(timezone.datetime(2030, 8, 1, 20, 0)),
            statut="confirme",
        )
        self.assertFalse(event.is_rehearsal)
        room = ChatRoom.objects.get(event=event)
        self.assertFalse(
            ChatMessage.objects.filter(
                room=room,
                kind=ChatMessage.Kind.SYSTEM,
                body__startswith=REHEARSAL_SETLIST_TIP_PREFIX,
            ).exists()
        )
        self.assertIsNone(ensure_rehearsal_setlist_tip(room))

    def test_rehearsal_threads_list_and_post(self):
        room = ensure_rehearsals_room()
        event = Event.objects.create(
            titre="Répé fil A",
            type=self.etype,
            venue=self.venue,
            date_debut=timezone.now() + timezone.timedelta(days=10),
            statut="confirme",
        )
        other = Event.objects.create(
            titre="Répé fil B",
            type=self.etype,
            venue=self.venue,
            date_debut=timezone.now() + timezone.timedelta(days=20),
            statut="confirme",
        )
        opener = ensure_rehearsal_thread_opener(event)
        # Signal post_save peut déjà avoir créé l’opener à la création de l’Event.
        if opener is None:
            opener = ChatMessage.objects.filter(
                room=room,
                thread_event_id=event.pk,
                kind=ChatMessage.Kind.SYSTEM,
                body__startswith=REHEARSAL_THREAD_OPENER_PREFIX,
            ).get()
        self.assertEqual(opener.thread_event_id, event.pk)
        self.assertTrue(opener.body.startswith(REHEARSAL_THREAD_OPENER_PREFIX))
        self.assertIsNone(ensure_rehearsal_thread_opener(event))

        with self.assertRaises(ValueError):
            post_message(room=room, author=self.musician, body="Sans fil")

        msg = post_message(
            room=room,
            author=self.musician,
            body="Blue Bossa ?",
            thread_event=event,
        )
        self.assertEqual(msg.thread_event_id, event.pk)
        payload = serialize_message(msg)
        self.assertEqual(payload["thread_event_id"], event.pk)

        threads = list_rehearsal_threads(room, self.musician)
        ids = [t["event_id"] for t in threads]
        self.assertIn(event.pk, ids)
        self.assertIn(other.pk, ids)
        mine = next(t for t in threads if t["event_id"] == event.pk)
        self.assertEqual(mine["n_messages"], 1)
        self.assertIn("Blue Bossa", mine["last_preview"])
        self.assertIn(f"thread={event.pk}", mine["url"])

    def test_past_rehearsal_threads_are_archived(self):
        room = ensure_rehearsals_room()
        upcoming = Event.objects.create(
            titre="Répé bientôt",
            type=self.etype,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=7),
            statut="confirme",
        )
        past = Event.objects.create(
            titre="Répé hier",
            type=self.etype,
            venue=self.venue,
            date_debut=timezone.now() - timedelta(days=2),
            statut="confirme",
        )
        post_message(
            room=room,
            author=self.musician,
            body="Après la répé",
            thread_event=past,
        )

        active, archived = partition_rehearsal_threads(room, self.musician)
        active_ids = [t["event_id"] for t in active]
        archived_ids = [t["event_id"] for t in archived]
        self.assertIn(upcoming.pk, active_ids)
        self.assertNotIn(past.pk, active_ids)
        self.assertIn(past.pk, archived_ids)
        self.assertNotIn(upcoming.pk, archived_ids)
        self.assertTrue(all(t["is_past"] for t in archived))
        self.assertFalse(any(t["is_past"] for t in active))

        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Répé bientôt")
        self.assertContains(r, "Archives")
        self.assertContains(r, "Répé hier")
        self.assertEqual(
            [t["event_id"] for t in r.context["rehearsal_threads"]],
            [upcoming.pk],
        )
        self.assertEqual(
            [t["event_id"] for t in r.context["rehearsal_threads_archived"]],
            [past.pk],
        )

    def test_rehearsal_room_view_threads_mode_and_thread(self):
        room = ensure_rehearsals_room()
        event = Event.objects.create(
            titre="Répé vue fil",
            type=self.etype,
            venue=self.venue,
            date_debut=timezone.now() + timezone.timedelta(days=5),
            statut="confirme",
        )
        post_message(
            room=room,
            author=self.musician,
            body="All of Me",
            thread_event=event,
        )
        client = Client()
        client.login(username="chat_musi", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.context["threads_mode"])
        self.assertContains(r, "Choisissez une date")
        self.assertContains(r, "Répé vue fil")
        self.assertContains(r, f"thread={event.pk}")

        r2 = client.get(reverse("chat:room", args=[room.pk]), {"thread": event.pk})
        self.assertEqual(r2.status_code, 200)
        self.assertFalse(r2.context["threads_mode"])
        self.assertEqual(r2.context["active_thread_event_id"], event.pk)
        self.assertContains(r2, "All of Me")
        self.assertContains(r2, "Voir la fiche")

        r3 = client.post(
            reverse("chat:api_send", args=[room.pk]),
            {"body": "Satin Doll", "thread_event_id": event.pk},
        )
        self.assertEqual(r3.status_code, 200)
        data = r3.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["message"]["thread_event_id"], event.pk)


class ChatNotificationDeepLinkTests(TestCase):
    def test_chat_room_url_with_message(self):
        self.assertEqual(chat_room_url(7), reverse("chat:room", args=[7]))
        self.assertEqual(
            chat_room_url(7, message_id=123),
            reverse("chat:room", args=[7]) + "?msg=123",
        )
        self.assertEqual(
            chat_room_url(7, thread_event_id=42),
            reverse("chat:room", args=[7]) + "?thread=42",
        )
        self.assertEqual(
            chat_room_url(7, message_id=9, thread_event_id=42),
            reverse("chat:room", args=[7]) + "?thread=42&msg=9",
        )

    @classmethod
    def setUpTestData(cls):
        ensure_participation_statuses()
        cls.venue = Venue.objects.create(nom="Salle Notif", ville="La Roche-sur-Yon")
        cls.etype = EventType.objects.create(nom="Concert")
        cls.musician = User.objects.create_user(
            username="notif_musi",
            password="pass",
            email="notif_musi@example.com",
            is_musician=True,
        )
        cls.other = User.objects.create_user(
            username="notif_other",
            password="pass",
            email="notif_other@example.com",
            is_musician=True,
        )

    def test_mention_notification_links_to_message(self):
        from users.models import UserNotification

        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)
        msg = post_message(
            room=room,
            author=self.other,
            body=f"Salut @{self.musician.username}",
        )
        notif = UserNotification.objects.filter(
            user=self.musician,
            related_type="chat_mention",
            related_id=msg.pk,
        ).get()
        self.assertIn(f"?msg={msg.pk}", notif.url)
        self.assertTrue(notif.url.startswith(reverse("chat:room", args=[room.pk])))
        self.assertIn("interpelle", notif.body)
        self.assertIn("dans", notif.body)
        self.assertIn(room.title, notif.body)

    def test_mention_not_re_notified_on_edit_or_digest(self):
        from unittest.mock import patch

        from users.digest import send_due_notification_digests
        from users.models import UserNotification

        room = ensure_orchestra_room()
        sync_musician_to_orchestra(self.musician)
        sync_musician_to_orchestra(self.other)
        msg = post_message(
            room=room,
            author=self.other,
            body=f"Salut @{self.musician.username}",
        )
        self.assertEqual(
            UserNotification.objects.filter(
                user=self.musician, related_type="chat_mention", related_id=msg.pk
            ).count(),
            1,
        )

        with patch("users.notify.notify_users", return_value=1) as notify:
            edit_message(
                message=msg,
                editor=self.other,
                body=f"Salut @{self.musician.username} (édité)",
            )
            self.assertFalse(notify.called)

        # Le message @mentionné n’entre pas dans le digest salon du destinataire.
        from chat.models import ChatMembership
        from users.notify_prefs import FREQ_DAILY

        self.musician.notify_frequency = FREQ_DAILY
        self.musician.notify_digest_hour = 18
        self.musician.save(update_fields=["notify_frequency", "notify_digest_hour"])
        m = ChatMembership.objects.get(room=room, user=self.musician)
        m.subscribed = True
        m.last_digested_message_id = 0
        m.save(update_fields=["subscribed", "last_digested_message_id"])

        with patch("users.notify._try_push", return_value=False), patch(
            "users.notify._try_email", return_value=True
        ):
            from datetime import datetime
            from zoneinfo import ZoneInfo

            evening = datetime(2026, 9, 8, 18, 30, tzinfo=ZoneInfo("Europe/Paris"))
            send_due_notification_digests(now=evening, dry_run=False)

        digest_notifs = UserNotification.objects.filter(
            user=self.musician, related_type="chat"
        )
        self.assertEqual(digest_notifs.count(), 0)
        # Toujours une seule notif d’interpellation, pas de doublon digest.
        self.assertEqual(
            UserNotification.objects.filter(
                user=self.musician, related_id=msg.pk
            ).count(),
            1,
        )

    def test_event_invite_links_to_event_room(self):
        from planning.services import notify_event_invite
        from users.models import UserNotification

        event = Event.objects.create(
            titre="Soirée jazz",
            type=self.etype,
            venue=self.venue,
            date_debut=timezone.make_aware(timezone.datetime(2030, 6, 1, 20, 0)),
            statut="confirme",
        )
        room = ChatRoom.objects.get(event=event)
        notify_event_invite(event, [self.musician])
        notif = UserNotification.objects.get(user=self.musician)
        self.assertEqual(notif.url, reverse("chat:room", args=[room.pk]))

@override_settings(
    CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}},
    SMS_BACKEND="console",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class ThematicRoomTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_participation_statuses()
        cls.musician = User.objects.create_user(
            username="them_musi",
            password="pass",
            email="them_musi@example.com",
            is_musician=True,
            first_name="Alice",
            last_name="Martin",
        )
        cls.other = User.objects.create_user(
            username="them_other",
            password="pass",
            email="them_other@example.com",
            is_musician=True,
            first_name="Bob",
            last_name="Dupont",
        )
        cls.outsider = User.objects.create_user(
            username="them_out",
            password="pass",
            email="them_out@example.com",
            is_musician=True,
            first_name="Claire",
            last_name="Petit",
        )
        cls.staff = User.objects.create_user(
            username="them_staff",
            password="pass",
            email="them_staff@example.com",
            is_musician=True,
            is_staff=True,
            first_name="Staff",
            last_name="Joy",
        )

    def test_create_thematic_room_seeds_staff_and_musicians(self):
        room = create_thematic_room(
            "  Préparation concert  ",
            musician_users=[self.musician, self.other],
            created_by=self.staff,
        )
        self.assertTrue(is_thematic_room(room))
        self.assertEqual(room.title, "Préparation concert")
        self.assertEqual(room.kind, ChatRoom.Kind.THEMATIC)
        self.assertIsNone(room.event_id)
        self.assertTrue(
            ChatMembership.objects.filter(
                room=room, user=self.staff, left_at__isnull=True
            ).exists()
        )
        self.assertTrue(
            ChatMembership.objects.filter(
                room=room, user=self.musician, left_at__isnull=True
            ).exists()
        )
        self.assertTrue(
            ChatMembership.objects.filter(
                room=room, user=self.other, left_at__isnull=True
            ).exists()
        )
        self.assertFalse(
            ChatMembership.objects.filter(
                room=room, user=self.outsider, left_at__isnull=True
            ).exists()
        )
        self.assertTrue(
            ChatMessage.objects.filter(
                room=room, kind=ChatMessage.Kind.SYSTEM
            ).exists()
        )

    def test_create_requires_title(self):
        with self.assertRaises(ValueError):
            create_thematic_room("   ", musician_users=[self.musician])

    def test_non_member_cannot_access(self):
        room = create_thematic_room(
            "Salon test",
            musician_users=[self.musician],
            created_by=self.staff,
        )
        self.assertTrue(is_thematic_room(room))
        # Accès refusé sans membership
        self.assertFalse(user_can_access_room(self.outsider, room))
        # Staff always can
        self.assertTrue(user_can_access_room(self.staff, room))

        client = Client()
        client.login(username="them_out", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 403)

        client.login(username="them_musi", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)

    def test_staff_create_view_and_forbidden_for_musician(self):
        client = Client()
        client.login(username="them_musi", password="pass")
        r = client.get(reverse("chat:thematic_create"))
        self.assertEqual(r.status_code, 403)

        client.login(username="them_staff", password="pass")
        r = client.get(reverse("chat:thematic_create"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Nouveau salon")

        r = client.post(
            reverse("chat:thematic_create"),
            {
                "title": "Salon test",
                "musician_ids": [str(self.musician.pk)],
            },
        )
        self.assertEqual(r.status_code, 302)
        room = ChatRoom.objects.get(title="Salon test", event__isnull=True)
        self.assertTrue(is_thematic_room(room))
        self.assertTrue(
            ChatMembership.objects.filter(
                room=room, user=self.musician, left_at__isnull=True
            ).exists()
        )

    def test_staff_add_and_remove_member(self):
        room = create_thematic_room(
            "Membres",
            musician_users=[self.musician],
            created_by=self.staff,
        )
        client = Client()
        client.login(username="them_staff", password="pass")

        r = client.post(
            reverse("chat:thematic_member_add", args=[room.pk]),
            {"user_id": str(self.other.pk)},
        )
        self.assertEqual(r.status_code, 302)
        self.assertTrue(
            ChatMembership.objects.filter(
                room=room, user=self.other, left_at__isnull=True
            ).exists()
        )
        self.assertTrue(user_can_access_room(self.other, room))

        r = client.post(
            reverse("chat:thematic_member_remove", args=[room.pk]),
            {"user_id": str(self.other.pk)},
        )
        self.assertEqual(r.status_code, 302)
        self.assertFalse(
            ChatMembership.objects.filter(
                room=room, user=self.other, left_at__isnull=True
            ).exists()
        )
        self.assertFalse(user_can_access_room(self.other, room))

        # Cannot remove staff this way
        r = client.post(
            reverse("chat:thematic_member_remove", args=[room.pk]),
            {"user_id": str(self.staff.pk)},
        )
        self.assertEqual(r.status_code, 302)
        self.assertTrue(
            ChatMembership.objects.filter(
                room=room, user=self.staff, left_at__isnull=True
            ).exists()
        )

    def test_mention_does_not_auto_add(self):
        room = create_thematic_room(
            "Mentions",
            musician_users=[self.musician],
            created_by=self.staff,
        )
        candidates = room_mention_members(room)
        candidate_ids = {u.pk for u in candidates}
        self.assertIn(self.musician.pk, candidate_ids)
        self.assertIn(self.staff.pk, candidate_ids)
        self.assertNotIn(self.outsider.pk, candidate_ids)

        matched = resolve_mentioned_users(
            room, f"@{self.outsider.username} hello", exclude_user=self.musician
        )
        self.assertEqual(matched, [])
        self.assertFalse(
            ChatMembership.objects.filter(
                room=room, user=self.outsider, left_at__isnull=True
            ).exists()
        )

    def test_thematic_in_primary_rooms_not_events(self):
        room = create_thematic_room(
            "Liste principale",
            musician_users=[self.musician],
            created_by=self.staff,
        )
        client = Client()
        client.login(username="them_musi", password="pass")
        r = client.get(reverse("chat:list"))
        self.assertEqual(r.status_code, 200)
        primary = r.context["primary_rooms"]
        event_rooms = r.context["event_rooms"]
        primary_ids = {item["room"].pk for item in primary}
        event_ids = {item["room"].pk for item in event_rooms}
        self.assertIn(room.pk, primary_ids)
        self.assertNotIn(room.pk, event_ids)
        self.assertContains(r, "Thématique")

    def test_private_adhoc_room_keeps_prive_label(self):
        """Montaigu Joy (EVENT sans Event) reste « Privé », pas Thématique."""
        room = ChatRoom.objects.create(
            kind=ChatRoom.Kind.EVENT,
            title="Montaigu Joy",
            event=None,
            is_active=True,
        )
        from chat.services import add_member, is_private_adhoc_room

        add_member(room, self.musician)
        self.assertTrue(is_private_adhoc_room(room))
        self.assertFalse(is_thematic_room(room))

        client = Client()
        client.login(username="them_musi", password="pass")
        r = client.get(reverse("chat:list"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Montaigu Joy")
        self.assertContains(r, "Privé")
        # Pas le badge Thématique sur cette ligne : au moins un Privé présent
        html = r.content.decode()
        idx = html.find("Montaigu Joy")
        self.assertGreater(idx, 0)
        window = html[max(0, idx - 400) : idx + 80]
        self.assertIn("Privé", window)
        self.assertNotIn(">Thématique<", window.split("Montaigu Joy")[0][-200:])

    def test_list_shows_nouveau_salon_for_staff_only(self):
        client = Client()
        client.login(username="them_musi", password="pass")
        r = client.get(reverse("chat:list"))
        self.assertNotContains(r, reverse("chat:thematic_create"))
        self.assertContains(r, reverse("chat:private_create"))
        self.assertContains(r, "Salon privé")

        client.login(username="them_staff", password="pass")
        r = client.get(reverse("chat:list"))
        self.assertContains(r, reverse("chat:thematic_create"))
        self.assertContains(r, "Salon thématique")
        # Masqué en mode musicien (toggle MUSICIEN) via joy-staff-ui
        self.assertContains(r, 'class="chat-toolbar__staff joy-staff-ui"')
        self.assertContains(r, reverse("chat:private_create"))

    def test_remove_thematic_member_helper(self):
        room = create_thematic_room(
            "Helper",
            musician_users=[self.musician],
            created_by=self.staff,
        )
        self.assertTrue(remove_thematic_member(room, self.musician))
        self.assertFalse(remove_thematic_member(room, self.musician))
        with self.assertRaises(ValueError):
            remove_thematic_member(room, self.staff)

    def test_tous_view_shows_join_button_and_join_works(self):
        from chat.services import join_thematic_room, list_discoverable_thematic_rooms

        room = create_thematic_room(
            "Découverte",
            musician_users=[self.musician],
            created_by=self.staff,
        )
        # outsider not member → discoverable
        discoverable = list_discoverable_thematic_rooms(self.outsider)
        self.assertIn(room, discoverable)
        self.assertEqual(list_discoverable_thematic_rooms(self.musician), [])

        client = Client()
        client.login(username="them_out", password="pass")
        r = client.get(reverse("chat:list") + "?vue=mes")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "Découverte")
        self.assertContains(r, "Mes salons")
        self.assertContains(r, "Tous les salons")

        r = client.get(reverse("chat:list") + "?vue=tous")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Découverte")
        self.assertContains(r, "Devenir membre")
        self.assertContains(r, reverse("chat:thematic_join", args=[room.pk]))

        r = client.post(reverse("chat:thematic_join", args=[room.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(
            ChatMembership.objects.filter(
                room=room, user=self.outsider, left_at__isnull=True
            ).exists()
        )
        self.assertTrue(user_can_access_room(self.outsider, room))

        # Already member → no longer in discoverable / no join CTA
        r = client.get(reverse("chat:list") + "?vue=tous")
        self.assertContains(r, "Découverte")
        self.assertNotContains(r, reverse("chat:thematic_join", args=[room.pk]))

        # Rejoin after leave still works via helper
        ChatMembership.objects.filter(room=room, user=self.outsider).update(
            left_at=timezone.now()
        )
        join_thematic_room(room, self.outsider)
        self.assertTrue(
            ChatMembership.objects.filter(
                room=room, user=self.outsider, left_at__isnull=True
            ).exists()
        )

    def test_musician_can_unsubscribe_from_thematic_room(self):
        from chat.services import list_discoverable_thematic_rooms

        room = create_thematic_room(
            "Atelier cuivres",
            musician_users=[self.musician, self.other],
            created_by=self.staff,
        )
        client = Client()
        client.login(username="them_musi", password="pass")

        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Se désabonner")
        self.assertContains(r, 'name="action" value="leave"', html=False)

        r = client.post(
            reverse("chat:room", args=[room.pk]),
            {"action": "leave"},
        )
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.url, reverse("chat:list"))
        self.assertFalse(
            ChatMembership.objects.filter(
                room=room, user=self.musician, left_at__isnull=True
            ).exists()
        )
        self.assertFalse(user_can_access_room(self.musician, room))
        self.assertIn(room, list_discoverable_thematic_rooms(self.musician))

        # Plus dans « Mes salons », réapparait dans « Tous » avec CTA rejoindre
        r = client.get(reverse("chat:list") + "?vue=mes")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(
            r, reverse("chat:room", args=[room.pk])
        )

        r = client.get(reverse("chat:list") + "?vue=tous")
        self.assertContains(r, "Atelier cuivres")
        self.assertContains(r, reverse("chat:thematic_join", args=[room.pk]))

        # Page salon quitté → redevenir membre
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "désabonné")
        self.assertContains(r, reverse("chat:thematic_join", args=[room.pk]))

        r = client.post(reverse("chat:thematic_join", args=[room.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(
            ChatMembership.objects.filter(
                room=room, user=self.musician, left_at__isnull=True
            ).exists()
        )

    def test_staff_can_rename_thematic_room(self):
        room = create_thematic_room(
            "Titre initial",
            musician_users=[self.musician],
            created_by=self.staff,
        )
        self.assertTrue(user_can_rename_room(self.staff, room))
        self.assertFalse(user_can_rename_room(self.musician, room))

        renamed = rename_room(room, "  Titre staff  ", actor=self.staff)
        self.assertEqual(renamed.title, "Titre staff")

        with self.assertRaises(ValueError):
            rename_room(room, "Interdit", actor=self.musician)

        client = Client()
        client.login(username="them_staff", password="pass")
        r = client.post(
            reverse("chat:api_rename", args=[room.pk]),
            {"title": "Via API"},
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["title"], "Via API")

        client.login(username="them_musi", password="pass")
        r = client.post(
            reverse("chat:api_rename", args=[room.pk]),
            {"title": "Pas le droit"},
        )
        self.assertEqual(r.status_code, 403)
        room.refresh_from_db()
        self.assertEqual(room.title, "Via API")


class PrivateRoomTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.creator = User.objects.create_user(
            username="priv_creator",
            password="pass",
            email="priv_creator@example.com",
            is_musician=True,
            first_name="Aline",
            last_name="Creator",
        )
        cls.guest = User.objects.create_user(
            username="priv_guest",
            password="pass",
            email="priv_guest@example.com",
            is_musician=True,
            first_name="Benoit",
            last_name="Guest",
        )
        cls.outsider = User.objects.create_user(
            username="priv_out",
            password="pass",
            email="priv_out@example.com",
            is_musician=True,
            first_name="Carla",
            last_name="Out",
        )
        cls.staff = User.objects.create_user(
            username="priv_staff",
            password="pass",
            email="priv_staff@example.com",
            is_musician=True,
            is_staff=True,
            first_name="Staff",
            last_name="Priv",
        )

    def test_create_private_room_only_invites_selected(self):
        room = create_private_room(
            "  CEM test  ",
            invited_users=[self.guest],
            created_by=self.creator,
        )
        self.assertTrue(is_private_adhoc_room(room))
        self.assertEqual(room.title, "CEM test")
        self.assertFalse(is_thematic_room(room))
        member_ids = set(
            ChatMembership.objects.filter(
                room=room, left_at__isnull=True
            ).values_list("user_id", flat=True)
        )
        self.assertEqual(member_ids, {self.creator.pk, self.guest.pk})
        self.assertNotIn(self.staff.pk, member_ids)
        self.assertTrue(
            ChatMessage.objects.filter(
                room=room, kind=ChatMessage.Kind.SYSTEM
            ).exists()
        )

    def test_staff_without_invite_cannot_access(self):
        room = create_private_room(
            "Secret",
            invited_users=[self.guest],
            created_by=self.creator,
        )
        self.assertFalse(user_can_access_room(self.staff, room))
        self.assertFalse(user_can_access_room(self.outsider, room))
        self.assertTrue(user_can_access_room(self.creator, room))
        self.assertTrue(user_can_access_room(self.guest, room))

        client = Client()
        client.login(username="priv_staff", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 403)
        self.assertFalse(
            ChatMembership.objects.filter(room=room, user=self.staff).exists()
        )

        client.login(username="priv_guest", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Secret")
        self.assertContains(r, "Salon privé")

    def test_private_not_in_discoverable_tous(self):
        room = create_private_room(
            "Invisible",
            invited_users=[self.guest],
            created_by=self.creator,
        )
        discoverable = list_discoverable_thematic_rooms(self.outsider)
        self.assertNotIn(room, discoverable)

        client = Client()
        client.login(username="priv_out", password="pass")
        r = client.get(reverse("chat:list") + "?vue=tous")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "Invisible")

        client.login(username="priv_creator", password="pass")
        r = client.get(reverse("chat:list") + "?vue=mes")
        self.assertContains(r, "Invisible")
        self.assertContains(r, "Privé")

    def test_musician_can_create_via_view(self):
        client = Client()
        client.login(username="priv_creator", password="pass")
        r = client.get(reverse("chat:private_create"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Salon privé")

        r = client.post(
            reverse("chat:private_create"),
            {
                "title": "Duo Aline",
                "user_ids": [str(self.guest.pk)],
            },
        )
        self.assertEqual(r.status_code, 302)
        room = ChatRoom.objects.get(title="Duo Aline", event__isnull=True)
        self.assertTrue(is_private_adhoc_room(room))
        self.assertTrue(
            ChatMembership.objects.filter(
                room=room, user=self.creator, left_at__isnull=True
            ).exists()
        )
        self.assertTrue(
            ChatMembership.objects.filter(
                room=room, user=self.guest, left_at__isnull=True
            ).exists()
        )

    def test_member_can_invite_and_remove(self):
        room = create_private_room(
            "Trio",
            invited_users=[self.guest],
            created_by=self.creator,
        )
        client = Client()
        client.login(username="priv_guest", password="pass")
        r = client.post(
            reverse("chat:private_member_add", args=[room.pk]),
            {"user_id": str(self.outsider.pk)},
        )
        self.assertEqual(r.status_code, 302)
        self.assertTrue(
            ChatMembership.objects.filter(
                room=room, user=self.outsider, left_at__isnull=True
            ).exists()
        )

        r = client.post(
            reverse("chat:private_member_remove", args=[room.pk]),
            {"user_id": str(self.outsider.pk)},
        )
        self.assertEqual(r.status_code, 302)
        self.assertFalse(
            ChatMembership.objects.filter(
                room=room, user=self.outsider, left_at__isnull=True
            ).exists()
        )

        # Non-membre ne peut pas inviter
        client.login(username="priv_staff", password="pass")
        r = client.post(
            reverse("chat:private_member_add", args=[room.pk]),
            {"user_id": str(self.outsider.pk)},
        )
        self.assertEqual(r.status_code, 403)

    def test_remove_private_member_helper(self):
        room = create_private_room(
            "Helper",
            invited_users=[self.guest],
            created_by=self.creator,
        )
        self.assertTrue(remove_private_member(room, self.guest))
        self.assertFalse(remove_private_member(room, self.guest))

    def test_mention_candidates_are_members_only(self):
        room = create_private_room(
            "Mentions",
            invited_users=[self.guest],
            created_by=self.creator,
        )
        candidates = room_mention_members(room)
        ids = {u.pk for u in candidates}
        self.assertEqual(ids, {self.creator.pk, self.guest.pk})
        mentioned = resolve_mentioned_users(room, f"@{self.outsider.username}")
        self.assertEqual(mentioned, [])
        self.assertFalse(
            ChatMembership.objects.filter(room=room, user=self.outsider).exists()
        )

    def test_member_can_rename_via_api(self):
        room = create_private_room(
            "Ancien titre",
            invited_users=[self.guest],
            created_by=self.creator,
        )
        self.assertTrue(user_can_rename_room(self.creator, room))
        self.assertTrue(user_can_rename_room(self.guest, room))
        self.assertFalse(user_can_rename_room(self.outsider, room))
        self.assertFalse(user_can_rename_room(self.staff, room))

        client = Client()
        client.login(username="priv_guest", password="pass")
        r = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "chat-room__title--editable")
        self.assertContains(r, 'contenteditable="true"')
        self.assertContains(r, "onTitleBlur()")

        r = client.post(
            reverse("chat:api_rename", args=[room.pk]),
            {"title": "  Nouveau titre  "},
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["title"], "Nouveau titre")
        room.refresh_from_db()
        self.assertEqual(room.title, "Nouveau titre")

        client.login(username="priv_out", password="pass")
        r = client.post(
            reverse("chat:api_rename", args=[room.pk]),
            {"title": "Hack"},
        )
        self.assertEqual(r.status_code, 403)
        room.refresh_from_db()
        self.assertEqual(room.title, "Nouveau titre")


@override_settings(
    CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}},
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class RoomPollSummaryTests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        ensure_participation_statuses()
        self.author = User.objects.create_user(
            username="poll_lea",
            password="pass",
            first_name="Léa",
            last_name="Martin",
            is_musician=True,
        )
        self.voter = User.objects.create_user(
            username="poll_paul",
            password="pass",
            first_name="Paul",
            last_name="Durand",
            is_musician=True,
        )
        self.outsider = User.objects.create_user(
            username="poll_out",
            password="pass",
            first_name="Inès",
            last_name="Bernard",
            is_musician=True,
        )
        self.room = create_thematic_room(
            "Salon sondage",
            musician_users=[self.author, self.voter],
            created_by=self.author,
        )
        from planning.services import create_and_launch_chat_poll

        self.proposal, _message = create_and_launch_chat_poll(
            room=self.room,
            author=self.author,
            title="Dispo samedi",
            description="Bal de fin d’année",
            option_kind=DateProposal.OptionKind.TEXT,
            audience=DateProposal.Audience.ROOM,
            options=[{"label": "Swing"}, {"label": "Bebop"}],
        )
        swing = self.proposal.options.get(label="Swing")
        DateVote.objects.create(
            option=swing, user=self.voter, choice=DateVote.Choice.YES
        )

    def test_member_sees_named_summary_outsider_does_not(self):
        client = Client()
        client.login(username="poll_paul", password="pass")
        r = client.get(reverse("chat:api_polls", args=[self.room.pk]))
        self.assertEqual(r.status_code, 200)
        payload = r.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(len(payload["polls"]), 1)
        poll = payload["polls"][0]
        self.assertEqual(poll["title"], "Dispo samedi")
        self.assertFalse(poll["can_edit"])
        swing = next(opt for opt in poll["options"] if opt["label"] == "Swing")
        bebop = next(opt for opt in poll["options"] if opt["label"] == "Bebop")
        self.assertEqual(swing["counts"], {"yes": 1, "maybe": 0, "no": 0})
        self.assertEqual(swing["yes"][0]["name"], "Paul Durand")
        self.assertEqual(bebop["total"], 0)
        # Options triées de la plus positive à la plus négative.
        self.assertEqual(
            [opt["label"] for opt in poll["options"]],
            ["Swing", "Bebop"],
        )
        partial_names = [person["name"] for person in poll["partial"]]
        pending_names = [person["name"] for person in poll["pending"]]
        self.assertIn("Paul Durand", partial_names)
        self.assertIn("Léa Martin", pending_names)

        page = client.get(reverse("chat:room", args=[self.room.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "chat-poll-fab")
        self.assertContains(page, "Synthèse du sondage")
        self.assertContains(page, "Dispo samedi")

        client.login(username="poll_out", password="pass")
        denied = client.get(reverse("chat:api_polls", args=[self.room.pk]))
        self.assertEqual(denied.status_code, 403)

    def test_poll_launch_message_cta_follows_status(self):
        launch = (
            ChatMessage.objects.filter(
                room=self.room,
                kind=ChatMessage.Kind.POLL_LAUNCH,
                related_proposal=self.proposal,
            )
            .select_related("related_proposal")
            .get()
        )
        open_payload = serialize_message(launch, viewer=self.author)
        self.assertEqual(open_payload["poll_status"], DateProposal.Status.OPEN)
        self.assertEqual(open_payload["poll_cta"], "Répondre au sondage →")

        self.proposal.status = DateProposal.Status.LOCKED
        self.proposal.save(update_fields=["status", "updated_at"])
        launch = ChatMessage.objects.select_related("related_proposal").get(pk=launch.pk)
        locked_payload = serialize_message(launch, viewer=self.author)
        self.assertEqual(locked_payload["poll_status"], DateProposal.Status.LOCKED)
        self.assertEqual(locked_payload["poll_cta"], "Voir le sondage (clôturé) →")

    def test_creator_can_edit_after_votes_and_close(self):
        swing = self.proposal.options.get(label="Swing")
        bebop = self.proposal.options.get(label="Bebop")
        client = Client()
        client.login(username="poll_paul", password="pass")
        denied = client.post(
            reverse("chat:api_poll_update", args=[self.room.pk, self.proposal.pk]),
            data=json.dumps(
                {
                    "title": "Hack",
                    "description": "",
                    "audience": "room",
                    "deadline": "",
                    "options": [
                        {"id": swing.pk, "label": "Hack"},
                        {"id": bebop.pk, "label": "Bebop"},
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(denied.status_code, 403)
        swing.refresh_from_db()
        self.assertEqual(swing.label, "Swing")

        client.login(username="poll_lea", password="pass")
        saved = client.post(
            reverse("chat:api_poll_update", args=[self.room.pk, self.proposal.pk]),
            data=json.dumps(
                {
                    "title": "Dispo dimanche",
                    "description": "Reporté",
                    "audience": "room",
                    "deadline": "",
                    "options": [
                        {"id": swing.pk, "label": "Cool jazz"},
                        {"label": "Latin"},
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(saved.status_code, 200, saved.content)
        body = saved.json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["poll"]["can_edit"])
        self.assertEqual(body["poll"]["title"], "Dispo dimanche")
        labels = [opt["label"] for opt in body["poll"]["options"]]
        self.assertEqual(labels, ["Cool jazz", "Latin"])
        cool = next(opt for opt in body["poll"]["options"] if opt["label"] == "Cool jazz")
        self.assertEqual(cool["yes"][0]["name"], "Paul Durand")
        self.assertFalse(DateOption.objects.filter(pk=bebop.pk).exists())
        self.assertTrue(
            DateVote.objects.filter(
                option_id=swing.pk, user=self.voter, choice=DateVote.Choice.YES
            ).exists()
        )

        closed = client.post(
            reverse("chat:api_poll_close", args=[self.room.pk, self.proposal.pk])
        )
        self.assertEqual(closed.status_code, 200)
        self.proposal.refresh_from_db()
        self.assertEqual(self.proposal.status, DateProposal.Status.LOCKED)
        listing = client.get(reverse("chat:api_polls", args=[self.room.pk]))
        self.assertEqual(listing.json()["polls"], [])

        client.login(username="poll_paul", password="pass")
        page = client.get(reverse("chat:room", args=[self.room.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "Dispo dimanche")

    @patch("planning.services.polls.notify_users", return_value=1)
    def test_creator_can_remind_non_responders_and_delete(self, mock_notify):
        client = Client()
        client.login(username="poll_paul", password="pass")
        denied = client.post(
            reverse("chat:api_poll_remind", args=[self.room.pk, self.proposal.pk])
        )
        self.assertEqual(denied.status_code, 403)

        client.login(username="poll_lea", password="pass")
        listing = client.get(reverse("chat:api_polls", args=[self.room.pk]))
        poll = listing.json()["polls"][0]
        self.assertTrue(poll["can_remind"])
        self.assertTrue(poll["can_delete"])
        self.assertGreaterEqual(poll["pending_total"], 1)

        reminded = client.post(
            reverse("chat:api_poll_remind", args=[self.room.pk, self.proposal.pk])
        )
        self.assertEqual(reminded.status_code, 200, reminded.content)
        body = reminded.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["sent"], 1)
        mock_notify.assert_called_once()
        recipients = {u.pk for u in mock_notify.call_args.args[0]}
        # Paul a voté partiellement → encore non-répondant ; Léa aussi.
        # Audience salon = author + voter ; les deux n’ont pas tout répondu.
        self.assertTrue(recipients)

        deleted = client.post(
            reverse("chat:api_poll_delete", args=[self.room.pk, self.proposal.pk])
        )
        self.assertEqual(deleted.status_code, 200, deleted.content)
        self.assertTrue(deleted.json()["ok"])
        self.proposal.refresh_from_db()
        self.assertEqual(self.proposal.status, DateProposal.Status.CANCELLED)
        listing = client.get(reverse("chat:api_polls", args=[self.room.pk]))
        self.assertEqual(listing.json()["polls"], [])

    def test_summary_options_ordered_most_positive_first(self):
        swing = self.proposal.options.get(label="Swing")
        bebop = self.proposal.options.get(label="Bebop")
        DateVote.objects.filter(option=swing, user=self.voter).delete()
        DateVote.objects.create(
            option=swing, user=self.voter, choice=DateVote.Choice.NO
        )
        DateVote.objects.create(
            option=bebop, user=self.voter, choice=DateVote.Choice.YES
        )
        DateVote.objects.create(
            option=bebop, user=self.author, choice=DateVote.Choice.MAYBE
        )
        DateVote.objects.create(
            option=swing, user=self.author, choice=DateVote.Choice.NO
        )

        client = Client()
        client.login(username="poll_lea", password="pass")
        r = client.get(reverse("chat:api_polls", args=[self.room.pk]))
        self.assertEqual(r.status_code, 200)
        labels = [opt["label"] for opt in r.json()["polls"][0]["options"]]
        self.assertEqual(labels, ["Bebop", "Swing"])

    def test_chat_poll_in_event_room_never_links_event_or_calendar(self):
        from chat.services import ensure_event_room
        from events.models import Event, EventType, Venue
        from planning.services import (
            create_and_launch_chat_poll,
            open_poll_calendar_markers_for_user,
        )

        ctype = EventType.objects.create(nom="Concert Chat", is_rehearsal=False)
        venue = Venue.objects.create(nom="Théâtre", ville="La Roche-sur-Yon")
        event = Event.objects.create(
            titre="Concert Salon",
            type=ctype,
            venue=venue,
            date_debut=timezone.now() + timezone.timedelta(days=15),
            statut=Event.Statut.CONFIRME,
        )
        ev_room = ensure_event_room(event)
        ChatMembership.objects.get_or_create(room=ev_room, user=self.author)
        ChatMembership.objects.get_or_create(room=ev_room, user=self.voter)

        client = Client()
        client.login(username="poll_lea", password="pass")
        created = client.post(
            reverse("chat:api_poll", args=[ev_room.pk]),
            {
                "title": "On covoiture d’où ?",
                "options": json.dumps(
                    [{"label": "Parking Nord"}, {"label": "Gare"}]
                ),
            },
        )
        self.assertEqual(created.status_code, 200, created.content)
        self.assertTrue(created.json()["ok"])
        created_poll = DateProposal.objects.get(title="On covoiture d’où ?")
        self.assertIsNone(created_poll.linked_event_id)
        self.assertEqual(created_poll.option_kind, DateProposal.OptionKind.TEXT)

        # Même si un sondage de salon porte des dates, il ne pollue pas le calendrier 12 mois.
        starts = timezone.now() + timezone.timedelta(days=20)
        date_chat_poll, _ = create_and_launch_chat_poll(
            room=ev_room,
            author=self.author,
            title="Heure covoiturage",
            options=[{"starts_at": starts.isoformat(), "label": "Départ 18h"}],
        )
        self.assertIsNone(date_chat_poll.linked_event_id)
        today = timezone.localdate()
        markers = open_poll_calendar_markers_for_user(
            self.voter,
            range_start=timezone.make_aware(
                timezone.datetime.combine(today, timezone.datetime.min.time())
            ),
            range_end=starts + timezone.timedelta(days=30),
        )
        self.assertEqual([m for m in markers if m.proposal_id == date_chat_poll.pk], [])



@override_settings(
    CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}},
    SMS_BACKEND="console",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class ThematicSpaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(
            username="space_alice",
            password="pass",
            email="space_alice@example.com",
            is_musician=True,
            first_name="Alice",
            last_name="Martin",
        )
        cls.bob = User.objects.create_user(
            username="space_bob",
            password="pass",
            email="space_bob@example.com",
            is_musician=True,
            first_name="Bob",
            last_name="Dupont",
        )
        cls.outsider = User.objects.create_user(
            username="space_claire",
            password="pass",
            email="space_claire@example.com",
            is_musician=True,
            first_name="Claire",
            last_name="Petit",
        )
        cls.staff = User.objects.create_user(
            username="space_staff",
            password="pass",
            email="space_staff@example.com",
            is_musician=True,
            is_staff=True,
            first_name="Sam",
            last_name="Staff",
        )

    def setUp(self):
        import tempfile

        super().setUp()
        self._media = tempfile.TemporaryDirectory()
        self._media_settings = override_settings(MEDIA_ROOT=self._media.name)
        self._media_settings.enable()

    def tearDown(self):
        self._media_settings.disable()
        self._media.cleanup()
        super().tearDown()

    def _room(self):
        return create_thematic_room(
            "Préparation concert",
            musician_users=[self.alice, self.bob],
            created_by=self.staff,
        )

    def _pdf(self, name="notes.pdf", body=b"%PDF-1.4 notes"):
        return SimpleUploadedFile(name, body, content_type="application/pdf")

    def test_tag_slug_folds_accents(self):
        from chat.thematic_space import tag_slug

        self.assertEqual(tag_slug("Répétition"), "repetition")
        self.assertEqual(tag_slug("repetition"), "repetition")
        self.assertEqual(tag_slug("#Setlist"), "setlist")

    def test_direct_deposit_tags_notice_and_filters(self):
        from chat.models import ThematicDocument
        from chat.thematic_space import set_document_rating

        room = self._room()
        client = Client()
        client.login(username="space_alice", password="pass")
        denied = Client()
        denied.login(username="space_claire", password="pass")
        self.assertEqual(
            denied.get(reverse("chat:thematic_space", args=[room.pk])).status_code,
            403,
        )
        bad = client.post(
            reverse("chat:thematic_space", args=[room.pk]),
            {"file": SimpleUploadedFile("x.exe", b"MZ", content_type="application/octet-stream")},
        )
        self.assertEqual(bad.status_code, 302)
        self.assertFalse(ThematicDocument.objects.filter(room=room).exists())

        uploaded = client.post(
            reverse("chat:thematic_space", args=[room.pk]),
            {"file": self._pdf(), "tags": "Répétition setlist"},
            follow=True,
        )
        self.assertEqual(uploaded.status_code, 200)
        self.assertContains(uploaded, "notes.pdf")
        self.assertContains(uploaded, "#Répétition")
        doc = ThematicDocument.objects.get(room=room, original_name="notes.pdf")
        self.assertEqual(
            set(doc.doc_tags.values_list("tag__slug", flat=True)),
            {"repetition", "setlist"},
        )
        notice = ChatMessage.objects.get(
            room=room,
            kind=ChatMessage.Kind.SYSTEM,
            body__contains="a déposé",
        )
        self.assertIn(reverse("chat:thematic_document_file", args=[doc.pk]), notice.body)
        self.assertIn("[notes.pdf]", notice.body)

        other = client.post(
            reverse("chat:thematic_space", args=[room.pk]),
            {
                "file": SimpleUploadedFile(
                    "brouillon.txt", b"hello", content_type="text/plain"
                ),
                "tags": "répétition",
            },
        )
        self.assertEqual(other.status_code, 302)
        other_doc = ThematicDocument.objects.get(original_name="brouillon.txt")
        set_document_rating(doc, self.alice, 5)
        set_document_rating(other_doc, self.alice, 1)

        filtered = client.get(
            reverse("chat:thematic_space", args=[room.pk]),
            {"tag": ["repetition", "setlist"], "stars": "4", "type": "pdf", "q": "notes"},
        )
        self.assertContains(filtered, "notes.pdf")
        self.assertNotContains(filtered, "brouillon.txt")
        by_author = client.get(
            reverse("chat:thematic_space", args=[room.pk]),
            {"author": self.alice.pk, "q": "brouillon"},
        )
        self.assertContains(by_author, "brouillon.txt")

        rate = client.post(
            reverse("chat:thematic_document_rate", args=[doc.pk]),
            {"stars": "4", "next": reverse("chat:thematic_space", args=[room.pk])},
        )
        self.assertEqual(rate.status_code, 302)
        doc.ratings.get(user=self.alice, stars=4)

        client.login(username="space_bob", password="pass")
        forbidden = client.post(
            reverse("chat:thematic_document_delete", args=[doc.pk])
        )
        self.assertEqual(forbidden.status_code, 302)
        self.assertTrue(ThematicDocument.objects.filter(pk=doc.pk).exists())
        client.login(username="space_alice", password="pass")
        removed = client.post(
            reverse("chat:thematic_document_delete", args=[other_doc.pk]),
            follow=True,
        )
        self.assertEqual(removed.status_code, 200)
        self.assertFalse(ThematicDocument.objects.filter(pk=other_doc.pk).exists())

    def test_send_attachment_from_any_room_is_idempotent(self):
        from chat.services import add_member, ensure_orchestra_room

        room = self._room()
        orchestra = ensure_orchestra_room()
        add_member(orchestra, self.bob)
        msg = post_message(
            room=orchestra,
            author=self.bob,
            body="voici la partition",
            files=[self._pdf("partition.pdf", b"%PDF-1.4 part")],
        )
        att = msg.attachments.get()
        client = Client()
        client.login(username="space_bob", password="pass")
        first = client.post(
            reverse("chat:attachment_to_space", args=[att.pk]),
            {"target_room_id": room.pk, "tags": "partition"},
        )
        self.assertEqual(first.status_code, 200, first.content)
        self.assertTrue(first.json()["created"])
        second = client.post(
            reverse("chat:attachment_to_space", args=[att.pk]),
            {"target_room_id": room.pk, "tags": "autre"},
        )
        self.assertTrue(second.json()["already"])
        self.assertEqual(second.json()["message"], "Déjà dans cet espace.")
        from chat.models import ThematicDocument

        docs = ThematicDocument.objects.filter(source_attachment=att)
        self.assertEqual(docs.count(), 1)
        self.assertEqual(msg.attachments.count(), 1)
        self.assertEqual(
            ChatMessage.objects.filter(room=room, body__contains="a déposé").count(),
            1,
        )
        self.assertEqual(
            list(docs.get().doc_tags.values_list("tag__slug", flat=True)),
            ["partition"],
        )
        outsider = Client()
        outsider.login(username="space_claire", password="pass")
        blocked = outsider.post(
            reverse("chat:attachment_to_space", args=[att.pk]),
            {"target_room_id": room.pk},
        )
        self.assertEqual(blocked.status_code, 400)
        self.assertIn("accès", blocked.json()["error"])
        delete_message(message=msg, actor=self.bob)
        self.assertTrue(ThematicDocument.objects.filter(pk=docs.get().pk).exists())

    def test_hashtags_index_and_tag_page_hides_other_rooms(self):
        from chat.models import ThematicDocument
        from chat.thematic_space import deposit_thematic_document

        room = self._room()
        msg = post_message(
            room=room,
            author=self.alice,
            body="## Titre\nvoir #Répétition et #autre mais pas #1",
        )
        self.assertEqual(
            set(msg.hashtags.values_list("tag__slug", flat=True)),
            {"repetition", "autre"},
        )
        edited = edit_message(
            message=msg,
            editor=self.alice,
            body="reste #repetition",
        )
        self.assertEqual(
            list(edited.hashtags.values_list("tag__slug", flat=True)),
            ["repetition"],
        )
        deposit_thematic_document(
            room=room,
            user=self.alice,
            uploaded_file=self._pdf(),
            tags_raw="répétition",
        )
        client = Client()
        client.login(username="space_alice", password="pass")
        page = client.get(reverse("chat:tag", args=["repetition"]))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "notes.pdf")
        self.assertContains(page, "reste #repetition")
        self.assertContains(page, room.title)
        download = ThematicDocument.objects.get(original_name="notes.pdf")
        got = client.get(reverse("chat:thematic_document_file", args=[download.pk]))
        self.assertEqual(got.status_code, 200)

        outsider = Client()
        outsider.login(username="space_claire", password="pass")
        hidden = outsider.get(reverse("chat:tag", args=["repetition"]))
        self.assertEqual(hidden.status_code, 200)
        self.assertNotContains(hidden, "notes.pdf")
        self.assertNotContains(hidden, "reste #repetition")
        self.assertNotContains(hidden, room.title)
        self.assertEqual(
            outsider.get(reverse("chat:thematic_document_file", args=[download.pk])).status_code,
            403,
        )
        delete_message(message=edited, actor=self.alice)
        self.assertFalse(edited.hashtags.exists())

    def test_staff_can_open_space_without_prior_membership(self):
        room = self._room()
        late = User.objects.create_user(
            username="space_late_staff",
            password="pass",
            email="space_late@example.com",
            is_musician=True,
            is_staff=True,
            first_name="Late",
            last_name="Staff",
        )
        self.assertFalse(
            ChatMembership.objects.filter(room=room, user=late, left_at__isnull=True).exists()
        )
        client = Client()
        client.login(username="space_late_staff", password="pass")
        page = client.get(reverse("chat:thematic_space", args=[room.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Déposer un fichier")

    def test_room_page_offers_space_and_send_action(self):
        room = self._room()
        client = Client()
        client.login(username="space_alice", password="pass")
        page = client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, reverse("chat:thematic_space", args=[room.pk]))
        self.assertContains(page, "Vers un espace")
        self.assertContains(page, "Préparation concert")


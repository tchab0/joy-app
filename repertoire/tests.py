from __future__ import annotations

import io
import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from chat.models import ChatMessage, ChatRoom
from chat.services import ensure_piece_room, notify_piece_chorus_update
from planning.models import MusicianProfile
from repertoire.booklet import booklet_download_filename
from repertoire.chorus import (
    format_chorus_order,
    parse_chorus_order,
    resolve_solo_selection,
    solo_pool_entries,
)
from repertoire.models import (
    BIG_BAND_POSTES,
    PART_DISPLAY_ORDER,
    MusicianPieceFlag,
    Part,
    PartPoste,
    Piece,
    Setlist,
    SetlistItem,
    part_sort_order,
)
from repertoire.pdf_utils import extract_pdf_pages_bytes, images_to_pdf_bytes, pdf_page_count

User = get_user_model()


def _tiny_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color=(200, 100, 50)).save(buf, format="PNG")
    return buf.getvalue()


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class PieceMediaTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            username="chef", password="x", is_staff=True, is_superuser=True
        )
        self.musician = User.objects.create_user(
            username="tromba", password="x", is_musician=True
        )
        self.piece = Piece.objects.create(
            title="Satin Doll",
            is_published=True,
            youtube_url_1="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            youtube_url_2="https://youtu.be/abc1234",
        )

    def test_youtube_links_helper(self):
        self.assertEqual(len(self.piece.youtube_links()), 2)
        self.piece.youtube_url_3 = "https://www.youtube.com/watch?v=zzzzzzz"
        self.assertEqual(len(self.piece.youtube_links()), 3)

    def test_youtube_videos_helper(self):
        videos = self.piece.youtube_videos()
        self.assertEqual(len(videos), 2)
        self.assertEqual(videos[0]["id"], "dQw4w9WgXcQ")
        self.assertIn("i.ytimg.com/vi/dQw4w9WgXcQ", videos[0]["thumbnail"])
        self.assertEqual(videos[1]["id"], "abc1234")

    def test_detail_shows_youtube(self):
        self.client.login(username="tromba", password="x")
        r = self.client.get(reverse("repertoire:detail", args=[self.piece.slug]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Références YouTube")
        self.assertContains(r, "i.ytimg.com/vi/dQw4w9WgXcQ")
        self.assertContains(r, "rep-yt-card")
        self.assertContains(r, "youtube.com/watch?v=dQw4w9WgXcQ")

    def test_staff_can_upload_audio(self):
        self.client.login(username="chef", password="x")
        audio = SimpleUploadedFile(
            "satin.mp3",
            b"ID3fakeaudio",
            content_type="audio/mpeg",
        )
        r = self.client.post(
            reverse("repertoire:staff_piece_edit", args=[self.piece.slug]),
            {
                "title": self.piece.title,
                "is_published": "on",
                "remarks": "",
                "chorus_order": "",
                "youtube_url_1": self.piece.youtube_url_1,
                "youtube_url_2": self.piece.youtube_url_2,
                "youtube_url_3": "",
                "audio_recording": audio,
            },
        )
        self.assertEqual(r.status_code, 302)
        self.piece.refresh_from_db()
        self.assertTrue(self.piece.audio_recording)
        self.assertIn("satin", self.piece.audio_recording.name)

    def test_piece_salon_chrome_has_audio(self):
        self.piece.audio_recording = SimpleUploadedFile(
            "clean.mp3", b"ID3x", content_type="audio/mpeg"
        )
        self.piece.save()
        room = ensure_piece_room(self.piece)
        self.client.login(username="tromba", password="x")
        r = self.client.get(reverse("chat:room", args=[room.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Enregistrement")
        self.assertContains(r, self.piece.audio_recording.url)
        self.assertContains(r, "YouTube")


class PdfUtilsTests(TestCase):
    def test_images_to_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for i in range(2):
                p = Path(tmp) / f"{i}.png"
                p.write_bytes(_tiny_png_bytes())
                paths.append(p)
            data = images_to_pdf_bytes(paths)
            self.assertTrue(data[:4] == b"%PDF" or data.startswith(b"%PDF"))
            out = Path(tmp) / "out.pdf"
            out.write_bytes(data)
            self.assertGreaterEqual(pdf_page_count(out), 1)

    def test_extract_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.png"
            p.write_bytes(_tiny_png_bytes())
            pdf_data = images_to_pdf_bytes([p, p, p])
            src = Path(tmp) / "src.pdf"
            src.write_bytes(pdf_data)
            extracted = extract_pdf_pages_bytes(src, 2, 3)
            out = Path(tmp) / "part.pdf"
            out.write_bytes(extracted)
            self.assertEqual(pdf_page_count(out), 2)


class PieceChatTests(TestCase):
    def setUp(self):
        self.musician = User.objects.create_user(
            username="sax", password="x", is_musician=True
        )
        self.staff = User.objects.create_user(
            username="staff", password="x", is_staff=True
        )
        self.piece = Piece.objects.create(
            title="Take the A Train",
            is_published=True,
            chorus_order="1. Piano  2. Alto 1",
            remarks="Intro 4 mesures",
        )

    def test_ensure_piece_room_seeds_and_system_message(self):
        room = ensure_piece_room(self.piece)
        self.assertEqual(room.kind, ChatRoom.Kind.PIECE)
        self.assertTrue(room.memberships.filter(user=self.musician, left_at__isnull=True).exists())
        self.assertTrue(room.memberships.filter(user=self.staff).exists())
        sys_msg = ChatMessage.objects.filter(room=room, kind=ChatMessage.Kind.SYSTEM).first()
        self.assertIsNotNone(sys_msg)
        self.assertIn("Piano", sys_msg.body)

    def test_chorus_notify(self):
        ensure_piece_room(self.piece)
        self.piece.update_chorus_order("Alto 1 seul")
        msg = notify_piece_chorus_update(self.piece, author=self.staff)
        self.assertIsNotNone(msg)
        self.assertIn("Alto 1", msg.body)


class SetlistTests(TestCase):
    def test_duplicate(self):
        piece = Piece.objects.create(title="Fever", is_published=True)
        sl = Setlist.objects.create(title="Soirée 1")
        SetlistItem.objects.create(setlist=sl, piece=piece, position=1)
        copy = sl.duplicate(title="Soirée 2")
        self.assertEqual(copy.items.count(), 1)
        self.assertEqual(copy.items.first().piece_id, piece.pk)
        self.assertNotEqual(copy.pk, sl.pk)

    def test_sync_items_order_and_notes(self):
        a = Piece.objects.create(title="Alpha", is_published=True)
        b = Piece.objects.create(title="Bravo", is_published=True)
        c = Piece.objects.create(title="Charlie", is_published=True)
        sl = Setlist.objects.create(title="Soirée")
        SetlistItem.objects.create(setlist=sl, piece=a, position=1)
        sl.sync_items([c.pk, a.pk], {c.pk: "ouverture", a.pk: ""})
        items = list(sl.items.order_by("position"))
        self.assertEqual([i.piece_id for i in items], [c.pk, a.pk])
        self.assertEqual(items[0].note, "ouverture")
        self.assertFalse(sl.items.filter(piece=b).exists())

    def test_staff_create_builder_and_save(self):
        staff = User.objects.create_user(
            username="setlist-staff", password="x", is_staff=True
        )
        p1 = Piece.objects.create(title="Take Five", is_published=True)
        p2 = Piece.objects.create(title="Blue Bossa", is_published=True)
        self.client.login(username="setlist-staff", password="x")
        r = self.client.get(reverse("repertoire:staff_setlist_create"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "rep-builder")
        self.assertContains(r, "Take Five")
        self.assertContains(r, "setlistBuilder")
        r2 = self.client.post(
            reverse("repertoire:staff_setlist_create"),
            {
                "title": "Bal du 14",
                "notes": "",
                "is_active": "on",
                "piece_ids": [str(p2.pk), str(p1.pk)],
                f"note_{p2.pk}": "opener",
            },
        )
        self.assertEqual(r2.status_code, 302)
        sl = Setlist.objects.get(title="Bal du 14")
        items = list(sl.items.order_by("position"))
        self.assertEqual([i.piece_id for i in items], [p2.pk, p1.pk])
        self.assertEqual(items[0].note, "opener")

    def test_staff_create_prefills_event(self):
        from datetime import timedelta

        from django.utils import timezone

        from events.models import Event, EventType, Venue

        staff = User.objects.create_user(
            username="setlist-prefill", password="x", is_staff=True
        )
        venue = Venue.objects.create(nom="Salle Prefill", ville="La Roche-sur-Yon")
        et = EventType.objects.create(nom="Concert prefill")
        event = Event.objects.create(
            titre="Gala JOY",
            type=et,
            venue=venue,
            date_debut=timezone.now() + timedelta(days=30),
        )
        self.client.login(username="setlist-prefill", password="x")
        r = self.client.get(
            reverse("repertoire:staff_setlist_create"), {"event": event.pk}
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Gala JOY")
        form = r.context["form"]
        self.assertEqual(form.initial.get("event"), event)
        self.assertEqual(form.initial.get("title"), "Gala JOY")

    def test_staff_attach_setlist_to_event(self):
        from datetime import timedelta

        from django.utils import timezone

        from events.models import Event, EventType, Venue

        staff = User.objects.create_user(
            username="setlist-attach", password="x", is_staff=True
        )
        venue = Venue.objects.create(nom="Salle Attach", ville="La Roche-sur-Yon")
        et = EventType.objects.create(nom="Concert attach")
        event = Event.objects.create(
            titre="Soirée attach",
            type=et,
            venue=venue,
            date_debut=timezone.now() + timedelta(days=40),
        )
        sl = Setlist.objects.create(title="Programme libre")
        self.client.login(username="setlist-attach", password="x")
        r = self.client.post(
            reverse("repertoire:staff_setlist_attach", args=[event.pk]),
            {"setlist_id": sl.pk},
        )
        self.assertEqual(r.status_code, 302)
        sl.refresh_from_db()
        self.assertEqual(sl.event_id, event.pk)
        self.assertTrue(sl.is_active)

    def test_first_time_pieces_follow_setlist_chronology(self):
        from datetime import timedelta

        from django.utils import timezone

        from events.models import Event, EventType, Venue

        from repertoire.models import first_time_piece_ids

        venue = Venue.objects.create(nom="Salle Première", ville="La Roche-sur-Yon")
        et = EventType.objects.create(nom="Concert première")
        earlier = timezone.now() - timedelta(days=30)
        later = timezone.now() + timedelta(days=30)
        event_early = Event.objects.create(
            titre="Concert ancien", type=et, venue=venue, date_debut=earlier
        )
        event_late = Event.objects.create(
            titre="Concert à venir", type=et, venue=venue, date_debut=later
        )
        known = Piece.objects.create(title="Satin Doll", is_published=True)
        fresh = Piece.objects.create(title="Tout neuf", is_published=True)
        again = Piece.objects.create(title="Déjà joué", is_published=True)

        past = Setlist.objects.create(title="Passé", event=event_early, is_active=True)
        SetlistItem.objects.create(setlist=past, piece=known, position=1)
        SetlistItem.objects.create(setlist=past, piece=again, position=2)

        upcoming = Setlist.objects.create(title="À venir", event=event_late, is_active=True)
        SetlistItem.objects.create(setlist=upcoming, piece=known, position=1)
        SetlistItem.objects.create(setlist=upcoming, piece=fresh, position=2)
        SetlistItem.objects.create(setlist=upcoming, piece=again, position=3)

        self.assertEqual(first_time_piece_ids(past), {known.pk, again.pk})
        self.assertEqual(first_time_piece_ids(upcoming), {fresh.pk})

        # Une autre setlist du même concert n’est pas « antérieure ».
        sibling = Setlist.objects.create(title="Variante", event=event_late, is_active=False)
        SetlistItem.objects.create(setlist=sibling, piece=fresh, position=1)
        self.assertIn(fresh.pk, first_time_piece_ids(sibling))
        self.assertEqual(first_time_piece_ids(upcoming), {fresh.pk})

        # Un brouillon créé avant le concert compte comme setlist antérieure.
        draft = Setlist.objects.create(title="Brouillon")
        SetlistItem.objects.create(setlist=draft, piece=fresh, position=1)
        Setlist.objects.filter(pk=draft.pk).update(
            created_at=later - timedelta(days=2)
        )
        draft.refresh_from_db()
        self.assertEqual(first_time_piece_ids(draft), {fresh.pk})
        self.assertEqual(first_time_piece_ids(upcoming), set())

    def test_staff_edit_marks_first_time_pieces(self):
        from datetime import timedelta

        from django.utils import timezone

        from events.models import Event, EventType, Venue

        staff = User.objects.create_user(
            username="setlist-premiere", password="x", is_staff=True
        )
        venue = Venue.objects.create(nom="Salle Badge", ville="La Roche-sur-Yon")
        et = EventType.objects.create(nom="Concert badge")
        past_event = Event.objects.create(
            titre="Déjà",
            type=et,
            venue=venue,
            date_debut=timezone.now() - timedelta(days=10),
        )
        next_event = Event.objects.create(
            titre="Prochain",
            type=et,
            venue=venue,
            date_debut=timezone.now() + timedelta(days=10),
        )
        known = Piece.objects.create(title="Blue Bossa", is_published=True)
        fresh = Piece.objects.create(title="Première ligne", is_published=True)
        past = Setlist.objects.create(title="Ancienne", event=past_event)
        SetlistItem.objects.create(setlist=past, piece=known, position=1)
        current = Setlist.objects.create(title="Nouvelle", event=next_event)
        SetlistItem.objects.create(setlist=current, piece=known, position=1)
        SetlistItem.objects.create(setlist=current, piece=fresh, position=2)

        self.client.login(username="setlist-premiere", password="x")
        r = self.client.get(reverse("repertoire:staff_setlist_edit", args=[current.pk]))
        self.assertEqual(r.status_code, 200)
        selected = {row["id"]: row for row in r.context["builder_selected"]}
        self.assertFalse(selected[known.pk]["first_time"])
        self.assertTrue(selected[fresh.pk]["first_time"])
        self.assertContains(r, "1re fois")
        self.assertContains(r, "toute setlist antérieure")


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class MusicianViewsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="player", password="x", is_musician=True
        )
        self.piece = Piece.objects.create(title="Route 66", is_published=True)
        Part.objects.create(
            piece=self.piece,
            poste=PartPoste.BASSE,
            file=SimpleUploadedFile("basse.pdf", b"%PDF-1.4\n%", content_type="application/pdf"),
        )

    def test_list_requires_login(self):
        r = self.client.get(reverse("repertoire:list"))
        self.assertEqual(r.status_code, 302)

    def test_list_filter_poste(self):
        self.client.login(username="player", password="x")
        r = self.client.get(reverse("repertoire:list"), {"poste": "basse"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Route 66")
        r2 = self.client.get(reverse("repertoire:list"), {"poste": "alto_1"})
        self.assertEqual(r2.status_code, 200)
        self.assertNotContains(r2, "Route 66")

    def test_list_filter_setlist_and_text_ui(self):
        """Setlist réduit le queryset ; le texte est filtré en live (Alpine)."""
        other = Piece.objects.create(title="Take Five", is_published=True)
        Part.objects.create(
            piece=other,
            poste=PartPoste.BASSE,
            file=SimpleUploadedFile("b2.pdf", b"%PDF-1.4\n%", content_type="application/pdf"),
        )
        unpublished = Piece.objects.create(title="Hidden", is_published=False)
        sl = Setlist.objects.create(title="Bal d’été")
        SetlistItem.objects.create(setlist=sl, piece=self.piece, position=1)
        SetlistItem.objects.create(setlist=sl, piece=other, position=2)
        SetlistItem.objects.create(setlist=sl, piece=unpublished, position=3)

        self.client.login(username="player", password="x")
        r = self.client.get(
            reverse("repertoire:list"),
            {"poste": "all", "setlist": sl.pk, "q": "rou"},
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Route 66")
        self.assertContains(r, "Take Five")  # serveur : setlist seule ; texte côté Alpine
        self.assertContains(r, 'name="q"')
        self.assertContains(r, "repertoireListFilters")
        self.assertContains(r, "Bal d’été")
        self.assertNotContains(r, "Hidden")

        r_empty = self.client.get(
            reverse("repertoire:list"),
            {"poste": "all", "setlist": 99999},
        )
        self.assertEqual(r_empty.status_code, 200)
        # id invalide → pas de filtre setlist, morceaux publiés visibles
        self.assertContains(r_empty, "Route 66")

        r_only = self.client.get(
            reverse("repertoire:list"),
            {"poste": "all", "setlist": sl.pk},
        )
        titles = [p.title for p in r_only.context["pieces"]]
        self.assertEqual(titles, ["Route 66", "Take Five"])

    def test_list_shows_salon_icon(self):
        self.client.login(username="player", password="x")
        r = self.client.get(reverse("repertoire:list"), {"poste": "basse"})
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'class="pl-btn pl-btn--icon rep-salon-icon')
        self.assertNotContains(r, reverse("repertoire:create_salon", args=[self.piece.slug]))
        detail = reverse("repertoire:detail", args=[self.piece.slug])
        self.assertContains(r, f'href="{detail}?poste=basse"')
        self.assertContains(r, ">Fiche<")
        self.assertNotContains(r, 'class="pl-btn pl-btn--icon rep-pdf-preview')
        self.assertContains(r, ">PDF<")
        room = ensure_piece_room(self.piece)
        r2 = self.client.get(reverse("repertoire:list"), {"poste": "basse"})
        self.assertContains(r2, 'class="pl-btn pl-btn--icon rep-salon-icon')
        self.assertContains(r2, reverse("chat:room", args=[room.pk]))
        self.assertNotContains(
            r2, reverse("repertoire:create_salon", args=[self.piece.slug])
        )

    def test_pdf_download_vs_inline_preview(self):
        self.client.login(username="player", password="x")
        part = self.piece.parts.get()
        url = reverse("repertoire:part_pdf", args=[part.pk])
        expected_name = "route-66-basse.pdf"
        self.assertEqual(part.download_filename(), expected_name)
        dl = self.client.get(url)
        self.assertEqual(dl.status_code, 200)
        disp = dl.get("Content-Disposition", "")
        self.assertIn("attachment", disp)
        self.assertIn(expected_name, disp)
        # Pas le hash UUID du stockage média.
        self.assertNotRegex(disp, r"[0-9a-f]{32}\.pdf")
        # octet-stream évite les téléchargements PDF vides sous Chrome.
        self.assertEqual(dl.get("Content-Type"), "application/octet-stream")
        dl_body = b"".join(dl.streaming_content) if dl.streaming else dl.content
        self.assertTrue(dl_body.startswith(b"%PDF"))
        self.assertGreater(len(dl_body), 0)
        preview = self.client.get(url, {"inline": "1"})
        self.assertEqual(preview.status_code, 200)
        preview_disp = preview.get("Content-Disposition", "")
        self.assertIn("inline", preview_disp)
        self.assertIn(expected_name, preview_disp)
        self.assertEqual(preview.get("Content-Type"), "application/pdf")
        self.assertEqual(preview.get("X-Frame-Options"), "SAMEORIGIN")
        prev_body = (
            b"".join(preview.streaming_content)
            if preview.streaming
            else preview.content
        )
        self.assertTrue(prev_body.startswith(b"%PDF"))

class ChorusOrderHelpersTests(TestCase):
    def test_parse_multiline_and_inline(self):
        self.assertEqual(
            parse_chorus_order("1. Piano\n2. 1er alto"),
            ["Piano", "1er alto"],
        )
        self.assertEqual(
            parse_chorus_order("1. Piano  2. Alto 1"),
            ["Piano", "Alto 1"],
        )

    def test_format_roundtrip(self):
        text = format_chorus_order(["Piano", "Basse"])
        self.assertEqual(text, "1. Piano\n2. Basse")
        self.assertEqual(parse_chorus_order(text), ["Piano", "Basse"])

    def test_pool_uses_titulaire_name(self):
        user = User.objects.create_user(
            username="pianiste",
            password="x",
            is_musician=True,
            first_name="Nina",
            last_name="Simone",
        )
        profile = user.musician_profile
        profile.poste_titulaire = MusicianProfile.Poste.PIANO
        profile.save()
        pool = solo_pool_entries()
        piano = next(p for p in pool if p["id"] == f"m{profile.pk}")
        self.assertEqual(piano["poste"], "Piano")
        self.assertIn("Nina", piano["name"])
        self.assertIn("Piano", piano["title"])

    def test_resolve_matches_poste_and_keeps_custom(self):
        pool = [
            {
                "id": "p:piano",
                "name": "",
                "poste": "Piano",
                "title": "Piano",
            },
            {
                "id": "m1",
                "name": "Ada Lovelace",
                "poste": "1er alto",
                "title": "Ada Lovelace — 1er alto",
            },
        ]
        selected = resolve_solo_selection(
            "1. Piano\n2. Guest solo\n3. Ada Lovelace — 1er alto",
            pool,
        )
        self.assertEqual(selected[0]["id"], "p:piano")
        self.assertTrue(selected[1]["id"].startswith("custom-"))
        self.assertEqual(selected[1]["title"], "Guest solo")
        self.assertEqual(selected[2]["id"], "m1")


class SoloBuilderStaffTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            username="solo-staff", password="x", is_staff=True
        )
        self.musician = User.objects.create_user(
            username="alto1",
            password="x",
            is_musician=True,
            first_name="Charlie",
            last_name="Parker",
        )
        profile = self.musician.musician_profile
        profile.poste_titulaire = MusicianProfile.Poste.ALTO_1
        profile.save()
        self.piece = Piece.objects.create(
            title="Cherokee",
            is_published=True,
            chorus_order="1. Piano",
        )

    def test_edit_form_has_solo_builder(self):
        self.client.login(username="solo-staff", password="x")
        r = self.client.get(
            reverse("repertoire:staff_piece_edit", args=[self.piece.slug])
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "soloBuilder")
        self.assertContains(r, "Ordre des solos")
        self.assertContains(r, "Musiciens / postes")
        self.assertContains(r, "Charlie")
        self.assertEqual(len(r.context["solo_selected"]), 1)
        self.assertEqual(r.context["solo_selected"][0]["title"], "Piano")

    def test_save_chorus_order_from_builder(self):
        self.client.login(username="solo-staff", password="x")
        profile = self.musician.musician_profile
        title = f"Charlie Parker — {profile.get_poste_titulaire_display()}"
        r = self.client.post(
            reverse("repertoire:staff_piece_edit", args=[self.piece.slug]),
            {
                "title": self.piece.title,
                "is_published": "on",
                "remarks": "",
                "chorus_order": f"1. {title}\n2. Piano",
                "youtube_url_1": "",
                "youtube_url_2": "",
                "youtube_url_3": "",
            },
        )
        self.assertEqual(r.status_code, 302)
        self.piece.refresh_from_db()
        self.assertIn("Charlie Parker", self.piece.chorus_order)
        self.assertIn("Piano", self.piece.chorus_order)
        self.assertIsNotNone(self.piece.chorus_order_updated_at)

    def test_lists_show_solo_dot_when_chorus_order_set(self):
        self.client.login(username="solo-staff", password="x")
        staff_list = self.client.get(reverse("repertoire:staff_list"))
        self.assertEqual(staff_list.status_code, 200)
        self.assertContains(staff_list, 'class="rep-solo-dot"')
        self.assertContains(staff_list, "Solos attribués")

        musician = User.objects.create_user(
            username="solo-player", password="x", is_musician=True
        )
        self.client.login(username="solo-player", password="x")
        musician_list = self.client.get(reverse("repertoire:list"), {"poste": "all"})
        self.assertEqual(musician_list.status_code, 200)
        self.assertContains(musician_list, "Cherokee")
        self.assertContains(musician_list, 'class="rep-solo-dot"')

    def test_lists_hide_solo_dot_without_chorus_order(self):
        self.piece.chorus_order = ""
        self.piece.save(update_fields=["chorus_order"])
        self.client.login(username="solo-staff", password="x")
        r = self.client.get(reverse("repertoire:staff_list"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Cherokee")
        self.assertNotContains(r, 'class="rep-solo-dot"')
        self.assertNotContains(r, "Solos attribués")


def _one_page_pdf(name: str = "pack.pdf") -> SimpleUploadedFile:
    with tempfile.TemporaryDirectory() as tmp:
        img = Path(tmp) / "page.png"
        img.write_bytes(_tiny_png_bytes())
        data = images_to_pdf_bytes([img])
    return SimpleUploadedFile(name, data, content_type="application/pdf")


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class StaffPieceCreateFlowTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            username="create-staff", password="x", is_staff=True
        )
        self.client.login(username="create-staff", password="x")
        self.url = reverse("repertoire:staff_piece_create")

    def test_create_page_is_title_then_pdf(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        title_row = html.index('class="rep-create__row"')
        save = html.index('class="pl-btn pl-btn--primary rep-create__save"')
        pdf = html.index('class="rep-create__pdf"')
        self.assertLess(title_row, save)
        self.assertLess(save, pdf)
        self.assertIn("Enregistrer", html[title_row:pdf])
        self.assertIn("PDF multi-parties", html[pdf : pdf + 800])
        self.assertNotIn("Ordre des solos", html)
        self.assertNotIn("youtube_url", html)
        self.assertNotIn("soloBuilder", html)
        self.assertNotIn("id_images", html)

    def test_create_without_pdf_opens_the_rest(self):
        r = self.client.post(self.url, {"title": "Take One"})
        self.assertEqual(r.status_code, 302)
        piece = Piece.objects.get(title="Take One")
        self.assertFalse(piece.multipart_pdf)
        edit = self.client.get(r["Location"])
        self.assertEqual(edit.status_code, 200)
        self.assertContains(edit, "Liens YouTube")
        self.assertContains(edit, "Enregistrement audio")
        self.assertContains(edit, "Ordre des solos")
        self.assertContains(edit, "Upload PDF (1 poste)")
        self.assertContains(edit, "Images → PDF")
        self.assertContains(edit, "attribué au poste choisi")
        self.assertContains(edit, "Ouvrir la découpe")
        self.assertNotContains(edit, "Découper et attribuer les postes")

    def test_create_with_pdf_offers_decoupe(self):
        r = self.client.post(
            self.url,
            {"title": "Pack Tune", "multipart_pdf": _one_page_pdf("conducteur.pdf")},
        )
        self.assertEqual(r.status_code, 302)
        piece = Piece.objects.get(title="Pack Tune")
        self.assertTrue(piece.multipart_pdf)
        self.assertEqual(piece.multipart_pdf_name, "conducteur.pdf")
        edit = self.client.get(reverse("repertoire:staff_piece_edit", args=[piece.slug]))
        self.assertContains(edit, "Découper et attribuer les postes")
        self.assertContains(edit, "conducteur.pdf")
        self.assertContains(
            edit, reverse("repertoire:staff_piece_decoupe", args=[piece.slug])
        )
        self.assertNotContains(edit, "Ouvrir la découpe")
        self.assertContains(edit, "Liens YouTube")
        self.assertContains(edit, "Ordre des solos")

        cut = self.client.get(
            reverse("repertoire:staff_piece_decoupe", args=[piece.slug])
        )
        self.assertEqual(cut.status_code, 200)
        self.assertEqual(cut.context["page_count"], 1)
        self.assertEqual(cut.context["source_name"], "conducteur.pdf")

        session = self.client.session
        for key in list(session.keys()):
            if str(key).startswith("repertoire_split_"):
                del session[key]
        session.save()
        reloaded = self.client.get(
            reverse("repertoire:staff_piece_decoupe", args=[piece.slug])
        )
        self.assertEqual(reloaded.context["page_count"], 1)
        self.assertEqual(reloaded.context["source_name"], "conducteur.pdf")

    def test_rejects_non_pdf_without_creating(self):
        bad = SimpleUploadedFile("notes.txt", b"hello", content_type="text/plain")
        r = self.client.post(self.url, {"title": "Nope", "multipart_pdf": bad})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Piece.objects.filter(title="Nope").exists())
        self.assertContains(r, "PDF")

    def test_rejects_unreadable_pdf_without_creating(self):
        bad = SimpleUploadedFile(
            "broken.pdf", b"%PDF-1.4\nnot-a-real-pdf", content_type="application/pdf"
        )
        r = self.client.post(self.url, {"title": "Broken", "multipart_pdf": bad})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Piece.objects.filter(title="Broken").exists())


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class PdfDecoupeEditorTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            username="cut-staff", password="x", is_staff=True
        )
        self.piece = Piece.objects.create(title="Foggy Split", is_published=True)
        png = Path(tempfile.mkdtemp()) / "p.png"
        png.write_bytes(_tiny_png_bytes())
        self.pdf_bytes = images_to_pdf_bytes([png, png, png, png])

    def _upload(self):
        self.client.login(username="cut-staff", password="x")
        return self.client.post(
            reverse("repertoire:staff_piece_decoupe_upload", args=[self.piece.slug]),
            {
                "source_pdf": SimpleUploadedFile(
                    "pack.pdf", self.pdf_bytes, content_type="application/pdf"
                )
            },
        )

    def test_upload_and_thumb(self):
        r = self._upload()
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["page_count"], 4)
        thumb = self.client.get(
            reverse(
                "repertoire:staff_piece_decoupe_thumb",
                args=[self.piece.slug, 2],
            )
        )
        self.assertEqual(thumb.status_code, 200)
        self.assertEqual(thumb["Content-Type"], "image/jpeg")
        self.assertTrue(thumb.getvalue()[:3] == b"\xff\xd8\xff")

    def test_commit_contiguous_ranges(self):
        self._upload()
        r = self.client.post(
            reverse("repertoire:staff_piece_decoupe_commit", args=[self.piece.slug]),
            data='{"ranges":[{"poste":"baryton","start":1,"end":2},{"poste":"piano","start":3,"end":4}]}',
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(self.piece.parts.count(), 2)
        bari = self.piece.parts.get(poste=PartPoste.BARYTON)
        self.assertEqual(pdf_page_count(bari.file.path), 2)
        piano = self.piece.parts.get(poste=PartPoste.PIANO)
        self.assertEqual(pdf_page_count(piano.file.path), 2)

    def test_rotate_page_left_and_right(self):
        import pikepdf

        from repertoire import split_store

        self._upload()
        source = split_store.load_from_session(self.client.session, self.piece.pk)
        self.assertIsNotNone(source)
        # Warm thumb cache then rotate — thumb must be rebuilt
        thumb = self.client.get(
            reverse(
                "repertoire:staff_piece_decoupe_thumb",
                args=[self.piece.slug, 2],
            )
        )
        self.assertEqual(thumb.status_code, 200)
        self.assertTrue(source.thumb_path(2).is_file())

        r = self.client.post(
            reverse(
                "repertoire:staff_piece_decoupe_rotate",
                args=[self.piece.slug, 2],
            ),
            data='{"direction":"right"}',
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(r.json()["rotate"] % 360, 90)
        self.assertFalse(source.thumb_path(2).is_file())

        with pikepdf.open(source.pdf_path) as pdf:
            self.assertEqual(int(pdf.pages[1].get("/Rotate", 0) or 0) % 360, 90)

        r2 = self.client.post(
            reverse(
                "repertoire:staff_piece_decoupe_rotate",
                args=[self.piece.slug, 2],
            ),
            data='{"direction":"left"}',
            content_type="application/json",
        )
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json()["rotate"] % 360, 0)

        # Other pages untouched
        with pikepdf.open(source.pdf_path) as pdf:
            self.assertEqual(int(pdf.pages[0].get("/Rotate", 0) or 0) % 360, 0)
            self.assertEqual(int(pdf.pages[1].get("/Rotate", 0) or 0) % 360, 0)

    def test_reject_overlap_and_duplicate_poste(self):
        self._upload()
        r = self.client.post(
            reverse("repertoire:staff_piece_decoupe_commit", args=[self.piece.slug]),
            data='{"ranges":[{"poste":"basse","start":1,"end":3},{"poste":"piano","start":2,"end":4}]}',
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.json()["ok"])
        r2 = self.client.post(
            reverse("repertoire:staff_piece_decoupe_commit", args=[self.piece.slug]),
            data='{"ranges":[{"poste":"basse","start":1,"end":1},{"poste":"basse","start":2,"end":2}]}',
            content_type="application/json",
        )
        self.assertEqual(r2.status_code, 400)

    def test_editor_page_and_atelier_link(self):
        self.client.login(username="cut-staff", password="x")
        r = self.client.get(
            reverse("repertoire:staff_piece_decoupe", args=[self.piece.slug])
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "pdfSplitEditor")
        edit = self.client.get(
            reverse("repertoire:staff_piece_edit", args=[self.piece.slug])
        )
        self.assertContains(edit, "Ouvrir la découpe")
        self.assertContains(
            edit, reverse("repertoire:staff_piece_decoupe", args=[self.piece.slug])
        )



    def test_load_from_server_inbox(self):
        from django.conf import settings

        from repertoire import split_store

        inbox = Path(settings.MEDIA_ROOT) / "repertoire" / "_inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        # Extensionless PDF named like the piece (as in prod inbox)
        server_pdf = inbox / "Foggy_Split_full"
        server_pdf.write_bytes(self.pdf_bytes)
        self.assertTrue(server_pdf.read_bytes()[:5] == b"%PDF-")

        cands = split_store.list_server_candidates(
            title=self.piece.title, slug=self.piece.slug
        )
        self.assertTrue(cands, "expected inbox candidate")
        cid = cands[0].id

        self.client.login(username="cut-staff", password="x")
        page = self.client.get(
            reverse("repertoire:staff_piece_decoupe", args=[self.piece.slug])
        )
        self.assertContains(page, "Sur le serveur")
        self.assertContains(page, "Foggy_Split_full")

        r = self.client.post(
            reverse(
                "repertoire:staff_piece_decoupe_from_server", args=[self.piece.slug]
            ),
            data=f'{{"id":"{cid}"}}',
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(r.json()["page_count"], 4)


class MissingBigBandPartsTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            username="atelier-alert", password="x", is_staff=True
        )
        self.piece = Piece.objects.create(title="Splanky Incomplete", is_published=True)
        Part.objects.create(
            piece=self.piece,
            poste=PartPoste.BASSE,
            file=SimpleUploadedFile(
                "basse.pdf", b"%PDF-1.4\n%", content_type="application/pdf"
            ),
        )

    def test_missing_excludes_optional_postes(self):
        missing = self.piece.missing_big_band_postes()
        self.assertEqual(len(missing), len(BIG_BAND_POSTES) - 1)
        self.assertNotIn(PartPoste.BASSE, missing)
        self.assertNotIn(PartPoste.CLARINETTE, missing)
        self.assertNotIn(PartPoste.CHANT, missing)
        self.assertNotIn(PartPoste.CONDUCTEUR, missing)
        self.assertIn(PartPoste.ALTO_1, missing)
        self.assertIn("1er alto", self.piece.missing_big_band_labels())

    def test_staff_list_shows_alert_dot(self):
        self.client.login(username="atelier-alert", password="x")
        r = self.client.get(reverse("repertoire:staff_list"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'class="rep-alert-dot"')
        self.assertContains(r, "postes manquants")

    def test_complete_piece_has_no_alert(self):
        for poste in BIG_BAND_POSTES:
            if poste == PartPoste.BASSE:
                continue
            Part.objects.create(
                piece=self.piece,
                poste=poste,
                file=SimpleUploadedFile(
                    f"{poste}.pdf", b"%PDF-1.4\n%", content_type="application/pdf"
                ),
            )
        self.assertEqual(self.piece.missing_big_band_postes(), [])
        self.client.login(username="atelier-alert", password="x")
        r = self.client.get(reverse("repertoire:staff_list"))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'class="rep-alert-dot"')
        self.assertNotContains(r, "postes manquants")
        self.assertNotContains(r, "poste manquant")
    def test_edit_page_lists_missing_postes(self):
        self.client.login(username="atelier-alert", password="x")
        r = self.client.get(
            reverse("repertoire:staff_piece_edit", args=[self.piece.slug])
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "rep-missing-alert")
        self.assertContains(r, "1er alto")
        self.assertContains(r, "sans partition")

    def test_musician_list_shows_alert_dot(self):
        musician = User.objects.create_user(
            username="alert-player", password="x", is_musician=True
        )
        self.client.login(username="alert-player", password="x")
        r = self.client.get(reverse("repertoire:list"), {"poste": "all"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Splanky Incomplete")
        self.assertContains(r, 'class="rep-alert-dot"')
        self.assertContains(r, "postes manquants")


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class PartDisplayOrderTests(TestCase):
    def test_display_order_starts_with_conducteur_then_chant(self):
        self.assertEqual(PART_DISPLAY_ORDER[0], PartPoste.CONDUCTEUR)
        self.assertEqual(PART_DISPLAY_ORDER[1], PartPoste.CHANT)
        self.assertLess(
            part_sort_order(PartPoste.BARYTON),
            part_sort_order(PartPoste.TROMPETTE_1),
        )
        self.assertLess(
            part_sort_order(PartPoste.TROMPETTE_4),
            part_sort_order(PartPoste.TROMBONE_1),
        )
        self.assertLess(
            part_sort_order(PartPoste.TROMBONE_4),
            part_sort_order(PartPoste.PIANO),
        )

    def test_parts_queryset_follows_family_order(self):
        piece = Piece.objects.create(title="Ordered Parts", is_published=True)
        pdf = lambda name: SimpleUploadedFile(
            name, b"%PDF-1.4\n%", content_type="application/pdf"
        )
        for poste in (
            PartPoste.BATTERIE,
            PartPoste.TROMPETTE_1,
            PartPoste.CHANT,
            PartPoste.CONDUCTEUR,
            PartPoste.ALTO_1,
            PartPoste.TROMBONE_1,
            PartPoste.PIANO,
        ):
            Part.objects.create(piece=piece, poste=poste, file=pdf(f"{poste}.pdf"))

        ordered = list(piece.parts.values_list("poste", flat=True))
        self.assertEqual(
            ordered,
            [
                PartPoste.CONDUCTEUR,
                PartPoste.CHANT,
                PartPoste.ALTO_1,
                PartPoste.TROMPETTE_1,
                PartPoste.TROMBONE_1,
                PartPoste.PIANO,
                PartPoste.BATTERIE,
            ],
        )


class RepertoireBackButtonTests(TestCase):
    def setUp(self):
        self.musician = User.objects.create_user(
            username="back-player", password="x", is_musician=True
        )
        self.staff = User.objects.create_user(
            username="back-staff", password="x", is_staff=True
        )
        self.piece = Piece.objects.create(title="Back Beat", is_published=True)
        self.setlist = Setlist.objects.create(title="Soirée retour")

    def _assert_back(self, response, fallback):
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-rep-back')
        self.assertContains(response, "← Retour")
        self.assertContains(response, f'href="{fallback}"')

    def test_musician_pages(self):
        self.client.login(username="back-player", password="x")
        self._assert_back(
            self.client.get(reverse("repertoire:list")),
            reverse("planning:dashboard"),
        )
        detail = reverse("repertoire:detail", args=[self.piece.slug])
        self._assert_back(self.client.get(detail), reverse("repertoire:list"))
        self._assert_back(
            self.client.get(detail, {"poste": "basse"}),
            reverse("repertoire:list") + "?poste=basse",
        )

    def test_staff_pages(self):
        self.client.login(username="back-staff", password="x")
        self._assert_back(
            self.client.get(reverse("repertoire:staff_list")),
            reverse("planning:dashboard"),
        )
        self._assert_back(
            self.client.get(reverse("repertoire:staff_piece_create")),
            reverse("repertoire:staff_list"),
        )
        self._assert_back(
            self.client.get(
                reverse("repertoire:staff_piece_edit", args=[self.piece.slug])
            ),
            reverse("repertoire:staff_list"),
        )
        self._assert_back(
            self.client.get(
                reverse("repertoire:staff_piece_decoupe", args=[self.piece.slug])
            ),
            reverse("repertoire:staff_piece_edit", args=[self.piece.slug]),
        )
        self._assert_back(
            self.client.get(reverse("repertoire:staff_setlist_list")),
            reverse("planning:dashboard"),
        )
        self._assert_back(
            self.client.get(reverse("repertoire:staff_setlist_create")),
            reverse("repertoire:staff_setlist_list"),
        )
        self._assert_back(
            self.client.get(
                reverse("repertoire:staff_setlist_edit", args=[self.setlist.pk])
            ),
            reverse("repertoire:staff_setlist_list"),
        )


def _chart_upload(name: str, pages: int = 1) -> SimpleUploadedFile:
    with tempfile.TemporaryDirectory() as tmp:
        img = Path(tmp) / "page.png"
        img.write_bytes(_tiny_png_bytes())
        data = images_to_pdf_bytes([img] * pages)
    return SimpleUploadedFile(name, data, content_type="application/pdf")


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class SetlistBookletTests(TestCase):
    def setUp(self):
        self.musician = User.objects.create_user(
            username="sub-player", password="x", is_musician=True
        )
        self.staff = User.objects.create_user(
            username="booklet-staff", password="x", is_staff=True
        )
        self.first = Piece.objects.create(title="Blue Bossa", is_published=True)
        self.missing = Piece.objects.create(title="Café", is_published=True)
        self.second = Piece.objects.create(title="Take Five", is_published=True)
        self.secret = Piece.objects.create(title="Secret Tune", is_published=False)
        Part.objects.create(
            piece=self.first,
            poste=PartPoste.TROMPETTE_4,
            file=_chart_upload("tp4-bossa.pdf", pages=1),
        )
        Part.objects.create(
            piece=self.second,
            poste=PartPoste.TROMPETTE_4,
            file=_chart_upload("tp4-five.pdf", pages=2),
        )
        Part.objects.create(
            piece=self.secret,
            poste=PartPoste.TROMPETTE_4,
            file=_chart_upload("tp4-secret.pdf", pages=1),
        )
        Part.objects.create(
            piece=self.second,
            poste=PartPoste.BASSE,
            file=_chart_upload("basse-five.pdf", pages=1),
        )
        self.setlist = Setlist.objects.create(title="Bal du 5 décembre")
        SetlistItem.objects.create(setlist=self.setlist, piece=self.first, position=1)
        SetlistItem.objects.create(setlist=self.setlist, piece=self.missing, position=2)
        SetlistItem.objects.create(setlist=self.setlist, piece=self.second, position=3)
        SetlistItem.objects.create(setlist=self.setlist, piece=self.secret, position=4)
        self.url = reverse("repertoire:setlist_poste_pdf", args=[self.setlist.pk])

    def _pdf_bytes(self, response) -> bytes:
        if response.streaming:
            return b"".join(response.streaming_content)
        return response.content

    def _cover_text(self, data: bytes) -> str:
        import fitz

        doc = fitz.open(stream=data, filetype="pdf")
        try:
            return "\n".join(page.get_text() for page in doc)
        finally:
            doc.close()

    def test_filename(self):
        self.assertEqual(
            booklet_download_filename(self.setlist, PartPoste.TROMPETTE_4),
            "bal-du-5-decembre-trompette_4.pdf",
        )

    def test_musician_booklet_skips_unpublished_and_missing(self):
        import pikepdf

        self.client.login(username="sub-player", password="x")
        response = self.client.get(self.url, {"poste": "trompette_4"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/octet-stream")
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertIn(
            "bal-du-5-decembre-trompette_4.pdf",
            response["Content-Disposition"],
        )
        data = self._pdf_bytes(response)
        self.assertTrue(data.startswith(b"%PDF"))
        text = self._cover_text(data)
        self.assertLess(text.find("Blue Bossa"), text.find("Café"))
        self.assertLess(text.find("Café"), text.find("Take Five"))
        self.assertIn("partition manquante", text)
        self.assertIn("4e trompette", text)
        self.assertNotIn("Secret Tune", text)
        with pikepdf.open(io.BytesIO(data)) as pdf:
            self.assertEqual(len(pdf.pages), 4)  # garde + 1 + 2
            with pdf.open_outline() as outline:
                titles = [item.title for item in outline.root]
        self.assertEqual(titles, ["1. Blue Bossa", "3. Take Five"])

    def test_staff_booklet_includes_unpublished(self):
        import pikepdf

        self.client.login(username="booklet-staff", password="x")
        response = self.client.get(self.url, {"poste": PartPoste.TROMPETTE_4})
        data = self._pdf_bytes(response)
        self.assertIn("Secret Tune", self._cover_text(data))
        with pikepdf.open(io.BytesIO(data)) as pdf:
            self.assertEqual(len(pdf.pages), 5)

        published = self.client.get(
            self.url, {"poste": "trompette_4", "published": "1"}
        )
        published_data = self._pdf_bytes(published)
        with pikepdf.open(io.BytesIO(published_data)) as pdf:
            self.assertEqual(len(pdf.pages), 4)
        self.assertNotIn("Secret Tune", self._cover_text(published_data))

    def test_unreadable_chart_is_listed_not_merged(self):
        import pikepdf

        broken = Piece.objects.create(title="Broken Chart", is_published=True)
        Part.objects.create(
            piece=broken,
            poste=PartPoste.TROMPETTE_4,
            file=SimpleUploadedFile("bad.pdf", b"%PDF-1.4\n%", content_type="application/pdf"),
        )
        SetlistItem.objects.create(setlist=self.setlist, piece=broken, position=5)
        self.client.login(username="sub-player", password="x")
        response = self.client.get(self.url, {"poste": "trompette_4"})
        data = self._pdf_bytes(response)
        self.assertIn("fichier illisible", self._cover_text(data))
        with pikepdf.open(io.BytesIO(data)) as pdf:
            self.assertEqual(len(pdf.pages), 4)

    def test_empty_poste_redirects_with_message(self):
        self.client.login(username="sub-player", password="x")
        response = self.client.get(self.url, {"poste": "piano"})
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("repertoire:list"), response["Location"])
        self.assertIn("poste=piano", response["Location"])
        followed = self.client.get(self.url, {"poste": "piano"}, follow=True)
        self.assertContains(followed, "Aucune partition Piano")

        self.client.login(username="booklet-staff", password="x")
        staff_response = self.client.get(self.url, {"poste": "piano"})
        self.assertEqual(staff_response.status_code, 302)
        self.assertIn(
            reverse("repertoire:staff_setlist_edit", args=[self.setlist.pk]),
            staff_response["Location"],
        )

    def test_unknown_poste_and_anonymous(self):
        self.client.login(username="sub-player", password="x")
        self.assertEqual(self.client.get(self.url, {"poste": "nope"}).status_code, 404)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(self.url, {"poste": "trompette_4"}).status_code, 302)

    def test_list_shows_download_when_setlist_and_poste(self):
        self.client.login(username="sub-player", password="x")
        response = self.client.get(
            reverse("repertoire:list"),
            {"poste": "trompette_4", "setlist": self.setlist.pk},
        )
        self.assertContains(response, "Télécharger toutes les partitions du poste")
        self.assertContains(response, "Morceaux")
        self.assertContains(response, "Café")
        self.assertContains(
            response,
            f"{self.url}?poste=trompette_4&amp;published=1",
        )
        self.assertNotContains(response, "Secret Tune")
        all_postes = self.client.get(
            reverse("repertoire:list"),
            {"poste": "all", "setlist": self.setlist.pk},
        )
        self.assertContains(all_postes, 'aria-disabled="true"')
        self.assertNotContains(all_postes, self.url)

    def test_list_download_without_setlist_covers_the_poste(self):
        import pikepdf

        self.client.login(username="sub-player", password="x")
        poste_url = reverse("repertoire:poste_pdf", args=["trompette_4"])
        page = self.client.get(reverse("repertoire:list"), {"poste": "trompette_4"})
        self.assertContains(page, f"{poste_url}?published=1")
        response = self.client.get(poste_url, {"published": "1"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("trompette_4.pdf", response["Content-Disposition"])
        data = self._pdf_bytes(response)
        self.assertNotIn("Secret Tune", self._cover_text(data))
        with pikepdf.open(io.BytesIO(data)) as pdf:
            self.assertEqual(len(pdf.pages), 4)

    def test_staff_setlist_form_offers_booklet(self):
        self.client.login(username="booklet-staff", password="x")
        create = self.client.get(reverse("repertoire:staff_setlist_create"))
        self.assertNotContains(create, "Livret PDF")
        edit = self.client.get(
            reverse("repertoire:staff_setlist_edit", args=[self.setlist.pk])
        )
        self.assertContains(edit, "Livret PDF")
        self.assertContains(edit, 'id="booklet-poste"')
        self.assertContains(edit, "4e trompette")
        self.assertContains(edit, self.url)


class MusicianPieceFlagTests(TestCase):
    def setUp(self):
        self.musician = User.objects.create_user(
            username="flag-sax", password="x", is_musician=True
        )
        self.other = User.objects.create_user(
            username="flag-tp", password="x", is_musician=True
        )
        self.piece = Piece.objects.create(title="All of Me", is_published=True)
        self.other_piece = Piece.objects.create(title="Moanin", is_published=True)
        self.url = reverse("repertoire:piece_flags", args=[self.piece.slug])

    def test_detail_offers_both_checks(self):
        self.client.login(username="flag-sax", password="x")
        r = self.client.get(reverse("repertoire:detail", args=[self.piece.slug]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Mes repères")
        self.assertContains(r, "rep-flag-btn--hard")
        self.assertContains(r, "rep-flag-btn--improv")
        self.assertNotContains(r, "rep-flag-btn--hard is-on")
        self.assertNotContains(r, "rep-flag-btn--improv is-on")

    def test_toggle_difficult_and_improv_independently(self):
        self.client.login(username="flag-sax", password="x")
        r = self.client.post(self.url, {"flag": "difficult", "value": "1", "next": f"/repertoire/morceau/{self.piece.slug}/"})
        self.assertEqual(r.status_code, 302)
        mark = MusicianPieceFlag.objects.get(user=self.musician, piece=self.piece)
        self.assertTrue(mark.is_difficult)
        self.assertFalse(mark.has_improv)

        self.client.post(self.url, {"flag": "improv", "value": "1"})
        mark.refresh_from_db()
        self.assertTrue(mark.is_difficult)
        self.assertTrue(mark.has_improv)

        self.client.post(self.url, {"flag": "difficult", "value": "0"})
        mark.refresh_from_db()
        self.assertFalse(mark.is_difficult)
        self.assertTrue(mark.has_improv)

        self.client.post(self.url, {"flag": "improv", "value": "0"})
        self.assertFalse(
            MusicianPieceFlag.objects.filter(user=self.musician, piece=self.piece).exists()
        )

    def test_flags_are_personal_and_show_on_setlist(self):
        from datetime import timedelta

        from django.utils import timezone

        from events.models import Event, EventType, Venue

        MusicianPieceFlag.objects.create(
            user=self.musician, piece=self.piece, is_difficult=True, has_improv=True
        )
        MusicianPieceFlag.objects.create(
            user=self.other, piece=self.other_piece, is_difficult=True
        )
        venue = Venue.objects.create(nom="Salle Flags", ville="La Roche-sur-Yon")
        concert = Event.objects.create(
            titre="Bal flags",
            type=EventType.objects.create(nom="Concert flags"),
            venue=venue,
            date_debut=timezone.now() + timedelta(days=10),
            statut=Event.Statut.CONFIRME,
        )
        sl = Setlist.objects.create(title="Programme flags", event=concert, is_active=True)
        SetlistItem.objects.create(setlist=sl, piece=self.piece, position=1)
        SetlistItem.objects.create(setlist=sl, piece=self.other_piece, position=2)

        self.client.login(username="flag-sax", password="x")
        page = self.client.get(reverse("planning:event_detail", args=[concert.pk]))
        self.assertContains(page, "rep-flag-btn--hard is-on")
        self.assertContains(page, "rep-flag-btn--improv is-on")
        self.assertContains(page, "Marquer Moanin comme difficile")
        self.assertNotContains(page, "Retirer « difficile » pour Moanin")

        listing = self.client.get(reverse("repertoire:list"))
        self.assertContains(listing, "Difficile, à réviser en priorité")
        self.assertContains(listing, "Impro à faire")

        self.client.login(username="flag-tp", password="x")
        other_page = self.client.get(reverse("planning:event_detail", args=[concert.pk]))
        self.assertContains(other_page, "Retirer « difficile » pour Moanin")
        self.assertNotContains(other_page, "Retirer « difficile » pour All of Me")
        self.assertNotContains(other_page, "Retirer l’impro à faire pour All of Me")

    def test_rejects_unpublished_and_unsafe_next(self):
        secret = Piece.objects.create(title="Secret Chart", is_published=False)
        self.client.login(username="flag-sax", password="x")
        missing = self.client.post(
            reverse("repertoire:piece_flags", args=[secret.slug]),
            {"flag": "difficult"},
        )
        self.assertEqual(missing.status_code, 404)
        r = self.client.post(self.url, {"flag": "difficult", "value": "1", "next": "https://evil.example/"})
        self.assertRedirects(r, reverse("repertoire:detail", args=[self.piece.slug]))
        self.assertTrue(
            MusicianPieceFlag.objects.filter(
                user=self.musician, piece=self.piece, is_difficult=True
            ).exists()
        )

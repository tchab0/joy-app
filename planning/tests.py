from datetime import datetime, time, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from chat.models import ChatRoom
from chat.services import post_message
from events.models import Event, EventType, Organisme, Venue
from planning.models import (
    DateOption,
    DateProposal,
    EquipmentItem,
    EventEquipmentAssignment,
    EventParticipation,
    MusicianProfile,
    OrchestraSection,
    SubstituteRequest,
)
from planning.services import (
    attach_roster_substitutes,
    calendar_chat_links_for_user,
    calendar_summaries_for_events,
    ensure_participation_statuses,
    invite_slots_for_profile,
    propose_substitute,
    remplacants_for_poste,
    respond_substitute_request,
    roster_by_stage,
    set_participation_response,
)
from planning import services as planning_services

User = get_user_model()


class PlanningBaseTestCase(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        planning_services._constants._STATUS_CACHE = None
        self.statuses = ensure_participation_statuses(force=True)
        self.section, _ = OrchestraSection.objects.get_or_create(
            code="trompettes",
            defaults={"name": "Trompettes & clarinette", "sort_order": 20},
        )
        self.venue = Venue.objects.create(nom="Salle Test", ville="La Roche-sur-Yon")
        self.event_type = EventType.objects.create(nom="Répétition", is_rehearsal=True)
        self.musician = User.objects.create_user(
            username="musi",
            password="pass12345",
            is_musician=True,
            first_name="Ada",
            last_name="Lovelace",
        )
        self.sub = User.objects.create_user(
            username="sub1",
            password="pass12345",
            is_musician=True,
            first_name="Remy",
            last_name="Placant",
        )
        # Profil auto-créé par signal ensure_musician_profile
        profile = self.musician.musician_profile
        profile.section = self.section
        profile.poste_titulaire = MusicianProfile.Poste.TROMPETTE_1
        profile.save()
        sub_profile = self.sub.musician_profile
        sub_profile.section = self.section
        sub_profile.poste_remplacant = MusicianProfile.Poste.TROMPETTE_2
        sub_profile.save()
        self.staff = User.objects.create_user(
            username="staff1",
            password="pass12345",
            is_staff=True,
            is_musician=True,
        )
        self.event = Event.objects.create(
            titre="Répète vendredi",
            type=self.event_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=7),
            statut=Event.Statut.CONFIRME,
            public=False,
        )
        # Invitation individuelle (plus de convocation auto à la création).
        from planning.services import invite_musician_to_event

        self.participation, _ = invite_musician_to_event(
            self.event, self.musician, send_notification=False
        )
        self.client = Client()


class DashboardTests(PlanningBaseTestCase):
    def test_dashboard_requires_musician(self):
        outsider = User.objects.create_user(username="out", password="pass12345")
        self.client.login(username="out", password="pass12345")
        r = self.client.get(reverse("planning:dashboard"))
        self.assertIn(r.status_code, (302, 403))

    def test_year_calendar_is_default_planning(self):
        self.client.login(username="musi", password="pass12345")
        today = timezone.localdate()
        r = self.client.get(reverse("planning:dashboard"), {"year": today.year})
        self.assertEqual(r.status_code, 200)
        months = r.context["months"]
        self.assertEqual(len(months), 12)
        self.assertEqual(months[0]["number"], today.month)
        self.assertEqual(months[0]["year"], today.year)
        # 12ᵉ mois = mois courant − 1 de l’année suivante (juil. → juin+1).
        end_month = today.month - 1 if today.month > 1 else 12
        end_year = today.year + 1 if today.month > 1 else today.year
        self.assertEqual(months[-1]["number"], end_month)
        self.assertEqual(months[-1]["year"], end_year)
        self.assertEqual(r.context["start_month"], today.month)
        self.assertContains(r, "Répète vendredi")
        self.assertContains(r, "pl-year-nav__short")
        self.assertContains(r, "Masquer ce rappel")
        self.assertContains(r, "Synchro agenda perso")

    def test_calendar_sync_hint_can_be_dismissed(self):
        self.client.login(username="musi", password="pass12345")
        dismiss = self.client.post(
            reverse("account_page_lead_dismiss"),
            data='{"key":"planning.calendar_sync_hint"}',
            content_type="application/json",
        )
        self.assertEqual(dismiss.status_code, 200)
        self.musician.refresh_from_db()
        self.assertIn("planning.calendar_sync_hint", self.musician.dismissed_page_leads or [])
        r = self.client.get(reverse("planning:dashboard"))
        self.assertNotContains(r, "Masquer ce rappel")
        board = self.client.get(reverse("planning:my_board"))
        self.assertNotContains(board, "Masquer ce rappel")
        account = self.client.get(reverse("account_home"))
        self.assertContains(account, "Synchro agenda perso")
        self.assertContains(account, "S’abonner (webcal)")
        self.assertNotContains(r, "pl-layers")
        self.assertNotContains(r, "Comprendre les propositions")
        self.assertNotContains(r, "Réponse attendue")

    def test_rolling_calendar_shifted_year(self):
        self.client.login(username="musi", password="pass12345")
        today = timezone.localdate()
        year = today.year + 1
        r = self.client.get(reverse("planning:dashboard"), {"year": year})
        self.assertEqual(r.status_code, 200)
        months = r.context["months"]
        self.assertEqual(months[0]["number"], today.month)
        self.assertEqual(months[0]["year"], year)

    def test_my_board_ok(self):
        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:my_board"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Répète vendredi")

    def test_my_board_upcoming_only_next_two_rehearsals(self):
        """Prochaines dates : max 2 répétitions, autres dates conservées."""
        from planning.services import invite_musician_to_event, set_participation_response

        concert_type = EventType.objects.create(nom="Concert", is_rehearsal=False)
        concert = Event.objects.create(
            titre="Concert confirmé",
            type=concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=3),
            statut=Event.Statut.CONFIRME,
            public=False,
        )
        part, _ = invite_musician_to_event(
            concert, self.musician, send_notification=False
        )
        set_participation_response(part, "yes")
        for i, days in enumerate((14, 21, 28), start=2):
            Event.objects.create(
                titre=f"Répète {i}",
                type=self.event_type,
                venue=self.venue,
                date_debut=timezone.now() + timedelta(days=days),
                statut=Event.Statut.CONFIRME,
                public=False,
            )
        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:my_board"))
        self.assertEqual(r.status_code, 200)
        upcoming_titles = [row.event.titre for row in r.context["upcoming"]]
        self.assertEqual(
            upcoming_titles,
            ["Concert confirmé", "Répète vendredi", "Répète 2"],
        )
        self.assertNotIn("Répète 3", upcoming_titles)
        self.assertNotIn("Répète 4", upcoming_titles)

    def test_my_board_lists_events_without_invitation(self):
        """Mes dates liste toutes les dates confirmées (même sans participation), pas les brouillons."""
        concert_type = EventType.objects.create(nom="Concert", is_rehearsal=False)
        orphan = Event.objects.create(
            titre="Concert orphelin",
            type=concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=10),
            statut=Event.Statut.CONFIRME,
            public=False,
        )
        tentative_draft = Event.objects.create(
            titre="Proposition non confirmée",
            type=concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=11),
            statut=Event.Statut.TENTATIVE,
            public=False,
        )
        self.assertFalse(
            EventParticipation.objects.filter(
                event=orphan, user=self.musician
            ).exists()
        )
        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:my_board"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Concert orphelin")
        self.assertContains(r, "À répondre")
        pending_titles = [row.event.titre for row in r.context["pending"]]
        upcoming_titles = [row.event.titre for row in r.context["upcoming"]]
        self.assertIn("Concert orphelin", pending_titles)
        self.assertNotIn("Concert orphelin", upcoming_titles)
        self.assertNotIn(tentative_draft.titre, pending_titles)
        self.assertNotIn(tentative_draft.titre, upcoming_titles)

    def test_respond_event_without_prior_invitation(self):
        concert_type = EventType.objects.create(nom="Concert free", is_rehearsal=False)
        orphan = Event.objects.create(
            titre="Bal libre",
            type=concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=12),
            statut=Event.Statut.CONFIRME,
            public=False,
        )
        self.client.login(username="musi", password="pass12345")
        r = self.client.post(
            reverse("planning:respond_event", args=[orphan.pk]),
            data='{"response":"yes"}',
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["status"]["code"], "confirmed")
        part = EventParticipation.objects.get(event=orphan, user=self.musician)
        self.assertEqual(part.status.code, "confirmed")
        self.assertEqual(data["participation_id"], part.pk)

    def test_staff_can_create_event_from_day(self):
        self.client.login(username="staff1", password="pass12345")
        day = (timezone.localdate() + timedelta(days=14)).isoformat()
        r = self.client.post(
            reverse("planning:create_event"),
            {
                "titre": "Nouveau concert",
                "date": day,
                "time": "19:30",
                "venue_mode": "existing",
                "venue_id": self.venue.pk,
                "type_id": self.event_type.pk,
            },
        )
        self.assertEqual(r.status_code, 302)
        event = Event.objects.get(titre="Nouveau concert")
        # Salon staff-only : pas de convocation auto.
        self.assertFalse(
            EventParticipation.objects.filter(
                event=event, user=self.musician
            ).exists()
        )
        draft = DateProposal.objects.filter(
            linked_event=event, status=DateProposal.Status.DRAFT
        )
        self.assertTrue(draft.exists())
        from chat.models import ChatMembership, ChatRoom

        room = ChatRoom.objects.get(event=event)
        self.assertTrue(
            ChatMembership.objects.filter(
                room=room, user=self.staff, left_at__isnull=True
            ).exists()
        )

    def test_staff_can_create_event_with_new_venue_and_parent(self):
        self.client.login(username="staff1", password="pass12345")
        day = (timezone.localdate() + timedelta(days=21)).isoformat()
        before_venues = Venue.objects.count()
        before_events = Event.objects.count()
        r = self.client.post(
            reverse("planning:create_event"),
            {
                "titre": "Concert festival",
                "date": day,
                "time": "20:00",
                "venue_mode": "new",
                "venue_nom": "Place Napoléon",
                "venue_ville": "La Roche-sur-Yon",
                "venue_adresse": "Place Napoléon",
                "parent_mode": "new",
                "parent_titre": "Festival d’été JOY",
                "type_id": self.event_type.pk,
            },
        )
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Venue.objects.count(), before_venues + 1)
        # Parent + date créée
        self.assertEqual(Event.objects.count(), before_events + 2)
        venue = Venue.objects.get(nom="Place Napoléon")
        parent = Event.objects.get(titre="Festival d’été JOY")
        event = Event.objects.get(titre="Concert festival")
        self.assertEqual(event.venue_id, venue.pk)
        self.assertEqual(event.parent_id, parent.pk)
        self.assertEqual(parent.venue_id, venue.pk)
        # Le parent (conteneur) ne convoque pas les titulaires
        self.assertFalse(
            EventParticipation.objects.filter(event=parent).exists()
        )
        # La date créée non plus (salon staff-only).
        self.assertFalse(
            EventParticipation.objects.filter(event=event).exists()
        )

    def test_new_venue_saves_map_coordinates(self):
        self.client.login(username="staff1", password="pass12345")
        day = (timezone.localdate() + timedelta(days=22)).isoformat()
        r = self.client.post(
            reverse("planning:create_event"),
            {
                "titre": "Concert avec carte",
                "date": day,
                "time": "20:00",
                "venue_mode": "new",
                "venue_nom": "Théâtre municipal",
                "venue_ville": "La Roche-sur-Yon",
                "venue_adresse": "Place du Théâtre",
                "venue_latitude": "46.670123",
                "venue_longitude": "-1.426789",
                "type_id": self.event_type.pk,
                "organisme": "Ville de La Roche-sur-Yon",
            },
        )
        self.assertEqual(r.status_code, 302)
        venue = Venue.objects.get(nom="Théâtre municipal")
        self.assertEqual(str(venue.latitude), "46.670123")
        self.assertEqual(str(venue.longitude), "-1.426789")
        event = Event.objects.get(titre="Concert avec carte")
        self.assertEqual(event.organisme, "Ville de La Roche-sur-Yon")
        self.assertTrue(
            Organisme.objects.filter(nom="Ville de La Roche-sur-Yon").exists()
        )

    def test_existing_venue_can_update_coordinates(self):
        self.client.login(username="staff1", password="pass12345")
        day = (timezone.localdate() + timedelta(days=23)).isoformat()
        r = self.client.post(
            reverse("planning:create_event"),
            {
                "titre": "Maj coords",
                "date": day,
                "time": "21:00",
                "venue_mode": "existing",
                "venue_id": self.venue.pk,
                "venue_latitude": "46.671000",
                "venue_longitude": "-1.427000",
                "type_id": self.event_type.pk,
            },
        )
        self.assertEqual(r.status_code, 302)
        self.venue.refresh_from_db()
        self.assertEqual(str(self.venue.latitude), "46.671000")
        self.assertEqual(str(self.venue.longitude), "-1.427000")


class RespondTests(PlanningBaseTestCase):
    def test_respond_yes(self):
        self.client.login(username="musi", password="pass12345")
        r = self.client.post(
            reverse("planning:respond", args=[self.participation.pk]),
            data='{"response":"yes"}',
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["status"]["code"], "confirmed")
        self.participation.refresh_from_db()
        self.assertEqual(self.participation.status.code, "confirmed")

    def test_respond_maybe(self):
        set_participation_response(self.participation, "maybe")
        self.participation.refresh_from_db()
        self.assertEqual(self.participation.status.code, "maybe")
        self.assertTrue(self.participation.maybe_remind_weekly)
        self.assertIsNotNone(self.participation.maybe_remind_at)

    def test_respond_maybe_with_date(self):
        event_day = timezone.localtime(self.event.date_debut).date()
        remind = timezone.localdate() + timedelta(days=2)
        if remind > event_day:
            remind = event_day
        set_participation_response(
            self.participation,
            "maybe",
            maybe_remind_at=remind.isoformat(),
            maybe_remind_weekly=False,
        )
        self.participation.refresh_from_db()
        self.assertEqual(self.participation.status.code, "maybe")
        self.assertEqual(self.participation.maybe_remind_at, remind)
        self.assertTrue(self.participation.maybe_remind_weekly)

    def test_respond_maybe_weekly_via_api(self):
        self.client.login(username="musi", password="pass12345")
        r = self.client.post(
            reverse("planning:respond", args=[self.participation.pk]),
            data='{"response":"maybe","maybe_remind_weekly":true}',
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["status"]["code"], "maybe")
        self.assertTrue(data["maybe_remind"]["weekly"])
        self.participation.refresh_from_db()
        self.assertTrue(self.participation.maybe_remind_weekly)

    def test_yes_clears_maybe_remind(self):
        set_participation_response(
            self.participation, "maybe", maybe_remind_weekly=True
        )
        set_participation_response(self.participation, "yes")
        self.participation.refresh_from_db()
        self.assertIsNone(self.participation.maybe_remind_at)
        self.assertFalse(self.participation.maybe_remind_weekly)

    def test_confirmed_cannot_become_maybe(self):
        set_participation_response(self.participation, "yes")
        with self.assertRaises(ValueError):
            set_participation_response(self.participation, "maybe")
        self.participation.refresh_from_db()
        self.assertEqual(self.participation.status.code, "confirmed")

    def test_api_confirmed_cannot_become_maybe(self):
        set_participation_response(self.participation, "yes")
        self.client.login(username="musi", password="pass12345")
        r = self.client.post(
            reverse("planning:respond", args=[self.participation.pk]),
            data='{"response":"maybe"}',
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.json().get("ok", True))
        self.participation.refresh_from_db()
        self.assertEqual(self.participation.status.code, "confirmed")

    @patch("planning.services.rsvp.notify_users")
    def test_invalidate_confirmed_without_comment_notifies_staff(self, mock_notify):
        mock_notify.return_value = 1
        set_participation_response(self.participation, "yes")
        self.client.login(username="musi", password="pass12345")
        r = self.client.post(
            reverse("planning:respond", args=[self.participation.pk]),
            data='{"response":"no"}',
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.participation.refresh_from_db()
        self.assertEqual(self.participation.status.code, "declined")
        mock_notify.assert_called_once()
        kwargs = mock_notify.call_args.kwargs
        self.assertIn("Empêchement prioritaire", kwargs["title"])
        self.assertIn("déjà confirmé", kwargs["body"])
        self.assertTrue(kwargs.get("force_immediate"))
        self.assertTrue(kwargs.get("requires_response"))
        self.assertEqual(kwargs.get("notify_type"), "staff_alert")
        staff_ids = {u.pk for u in mock_notify.call_args.args[0]}
        self.assertIn(self.staff.pk, staff_ids)
        self.assertNotIn(self.musician.pk, staff_ids)

    @patch("planning.services.rsvp.notify_users")
    def test_invalidate_confirmed_with_comment_notifies_staff(self, mock_notify):
        mock_notify.return_value = 1
        set_participation_response(self.participation, "yes")
        self.client.login(username="musi", password="pass12345")
        r = self.client.post(
            reverse("planning:respond", args=[self.participation.pk]),
            data='{"response":"no","comment":"Empêchement familial"}',
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.participation.refresh_from_db()
        self.assertEqual(self.participation.status.code, "declined")
        self.assertEqual(self.participation.comment, "Empêchement familial")
        mock_notify.assert_called_once()
        kwargs = mock_notify.call_args.kwargs
        self.assertIn("Empêchement prioritaire", kwargs["title"])
        self.assertIn("Empêchement familial", kwargs["body"])
        self.assertIn("déjà confirmé", kwargs["body"])
        self.assertTrue(kwargs.get("force_immediate"))
        self.assertTrue(kwargs.get("requires_response"))
        staff_ids = {u.pk for u in mock_notify.call_args.args[0]}
        self.assertIn(self.staff.pk, staff_ids)
        self.assertNotIn(self.musician.pk, staff_ids)

    def test_decline_from_invited_without_comment_ok(self):
        self.client.login(username="musi", password="pass12345")
        r = self.client.post(
            reverse("planning:respond", args=[self.participation.pk]),
            data='{"response":"no"}',
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.participation.refresh_from_db()
        self.assertEqual(self.participation.status.code, "declined")


class PollTests(PlanningBaseTestCase):
    def test_create_and_vote_and_lock(self):
        self.client.login(username="staff1", password="pass12345")
        starts = (timezone.now() + timedelta(days=14)).strftime("%Y-%m-%dT20:00")
        r = self.client.post(
            reverse("planning:create_poll"),
            {
                "title": "Choix date mars",
                "description": "Test",
                "deadline": (timezone.localdate() + timedelta(days=7)).isoformat(),
                "option_starts_0": starts,
                "option_label_0": "Vendredi",
            },
        )
        self.assertEqual(r.status_code, 302)
        proposal = DateProposal.objects.get(title="Choix date mars")
        self.assertEqual(proposal.status, DateProposal.Status.DRAFT)
        self.assertEqual(proposal.audience, DateProposal.Audience.ALL)
        self.assertEqual(
            proposal.deadline, timezone.localdate() + timedelta(days=7)
        )
        option = proposal.options.get()

        # Lancement staff requis avant vote.
        r = self.client.post(reverse("planning:launch_poll", args=[proposal.pk]))
        self.assertEqual(r.status_code, 302)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, DateProposal.Status.OPEN)
        self.assertEqual(proposal.audience, DateProposal.Audience.ALL)

        # Poll sans événement lié : accès staff uniquement (CreatePollView).
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:vote_option", args=[option.pk]),
            data='{"choice":"yes"}',
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(r.json()["counts"]["yes"], 1)

        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:lock_poll", args=[proposal.pk]),
            {
                "option_id": option.pk,
                "venue_mode": "existing",
                "venue_id": self.venue.pk,
                "type_id": self.event_type.pk,
            },
        )
        self.assertEqual(r.status_code, 302)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, DateProposal.Status.LOCKED)
        self.assertIsNotNone(proposal.linked_event)
        event = proposal.linked_event
        self.assertEqual(event.statut, Event.Statut.CONFIRME)
        # Verrouillage ne convoque plus automatiquement.
        self.assertFalse(
            EventParticipation.objects.filter(
                event=event, user=self.musician
            ).exists()
        )

    def test_poll_detail_shows_confirm_form_for_standalone_poll(self):
        from planning.models import DateOption
        from planning.services import launch_availability_poll

        proposal = DateProposal.objects.create(
            title="sondage test",
            status=DateProposal.Status.DRAFT,
            created_by=self.staff,
        )
        DateOption.objects.create(
            proposal=proposal,
            starts_at=timezone.now() + timedelta(days=7),
            label="Matinale",
        )
        launch_availability_poll(proposal, launched_by=self.staff)

        self.client.login(username="staff1", password="pass12345")
        r = self.client.get(reverse("planning:poll_detail", args=[proposal.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Confirmer l’événement")
        self.assertContains(r, "n’a pas encore d’événement")
        self.assertContains(r, 'name="type_id"')
        self.assertContains(r, 'name="venue_id"')

    def test_lock_linked_event_validates_date(self):
        """Sondage lié à un événement : option_id seul, pas de 2e Event."""
        from planning.models import DateOption
        from planning.services import launch_availability_poll

        starts = timezone.now() + timedelta(days=30)
        proposal = DateProposal.objects.create(
            title="Dispo répète",
            status=DateProposal.Status.DRAFT,
            linked_event=self.event,
            created_by=self.staff,
        )
        option = DateOption.objects.create(
            proposal=proposal,
            starts_at=starts,
            ends_at=starts + timedelta(hours=2),
            label="Option A",
        )
        launch_availability_poll(proposal, launched_by=self.staff)
        before_count = Event.objects.count()

        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:lock_poll", args=[proposal.pk]),
            {"option_id": option.pk},
        )
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Event.objects.count(), before_count)
        proposal.refresh_from_db()
        self.event.refresh_from_db()
        self.assertEqual(proposal.status, DateProposal.Status.LOCKED)
        self.assertEqual(proposal.locked_option_id, option.pk)
        self.assertEqual(proposal.linked_event_id, self.event.pk)
        self.assertEqual(self.event.date_debut, starts)
        self.assertEqual(self.event.statut, Event.Statut.CONFIRME)

    def test_poll_detail_embeds_salon_for_member(self):
        from planning.models import DateOption
        from planning.services import launch_availability_poll

        proposal = DateProposal.objects.create(
            title="Salon embed",
            status=DateProposal.Status.DRAFT,
            linked_event=self.event,
            created_by=self.staff,
        )
        DateOption.objects.create(
            proposal=proposal,
            starts_at=timezone.now() + timedelta(days=10),
            label="Date 1",
        )
        launch_availability_poll(proposal, launched_by=self.staff)

        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:poll_detail", args=[proposal.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Salon «")
        self.assertContains(r, "chat-room--embedded")
        self.assertContains(r, "Oui")
        # Plus de lien-only vers le salon.
        self.assertNotContains(r, 'class="pl-day-events__salon"')
        # Boutons dupliqués (haut + bas) quand salon présent.
        html = r.content.decode()
        self.assertEqual(html.count("@click=\"vote("), 6)  # 3 choices × 2 sections
        self.assertIn('aria-label="Dates proposées (bas de page)"', html)
        self.assertContains(r, "Oui 0 · Peut-être 0 · Non 0")
        self.assertContains(r, "pl-poll-stat")
        self.assertContains(r, "pl-poll-results__lead")

    def test_poll_detail_prefers_source_room_and_lists_siblings(self):
        """Salon source prioritaire + lien vers les autres sondages du salon."""
        from chat.services import create_private_room, ensure_event_room
        from planning.services import create_and_launch_chat_poll

        room = create_private_room(
            title="Salon twin",
            created_by=self.staff,
            invited_users=[self.musician],
        )
        starts = timezone.now() + timedelta(days=20)
        proposal_a, _ = create_and_launch_chat_poll(
            room=room,
            author=self.staff,
            title="Dispo A",
            options=[{"starts_at": starts.isoformat()}],
            audience=DateProposal.Audience.ROOM,
        )
        proposal_b, _ = create_and_launch_chat_poll(
            room=room,
            author=self.staff,
            title="Dispo B",
            options=[{"starts_at": (starts + timedelta(days=7)).isoformat()}],
            audience=DateProposal.Audience.ROOM,
        )
        # Simule une confirmation qui lie un événement (salon événement distinct).
        confirmed = Event.objects.create(
            titre="Dispo A confirmé",
            type=self.event_type,
            venue=self.venue,
            date_debut=starts,
            statut=Event.Statut.CONFIRME,
        )
        proposal_a.linked_event = confirmed
        proposal_a.status = DateProposal.Status.LOCKED
        proposal_a.locked_option = proposal_a.options.get()
        proposal_a.save(
            update_fields=["linked_event", "status", "locked_option", "updated_at"]
        )
        event_room = ensure_event_room(confirmed)
        self.assertNotEqual(event_room.pk, room.pk)

        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:poll_detail", args=[proposal_a.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Salon « Salon twin »")
        self.assertContains(r, "Autre sondage du même salon")
        self.assertContains(r, "Dispo B")
        self.assertContains(
            r, reverse("planning:poll_detail", args=[proposal_b.pk])
        )
        # Le salon embarqué reste le salon source, pas le salon événement.
        self.assertEqual(r.context["room"].pk, room.pk)
        self.assertNotEqual(r.context["room"].pk, event_room.pk)

    def test_poll_detail_shows_vote_counts_for_musician(self):
        from planning.models import DateOption, DateVote
        from planning.services import cast_date_vote, launch_availability_poll

        proposal = DateProposal.objects.create(
            title="Totaux visibles",
            status=DateProposal.Status.DRAFT,
            linked_event=self.event,
            created_by=self.staff,
        )
        option = DateOption.objects.create(
            proposal=proposal,
            starts_at=timezone.now() + timedelta(days=11),
            label="Date A",
        )
        launch_availability_poll(proposal, launched_by=self.staff)
        cast_date_vote(option, self.musician, DateVote.Choice.YES)
        cast_date_vote(option, self.staff, DateVote.Choice.MAYBE)

        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:poll_detail", args=[proposal.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Oui · 1")
        self.assertContains(r, "Peut-être · 1")
        self.assertContains(r, "pl-poll-stat__names")

    def test_poll_detail_options_ordered_most_positive_first(self):
        from planning.models import DateOption, DateVote
        from planning.services import cast_date_vote, launch_availability_poll

        proposal = DateProposal.objects.create(
            title="Ordre positivité",
            status=DateProposal.Status.DRAFT,
            linked_event=self.event,
            created_by=self.staff,
        )
        early = DateOption.objects.create(
            proposal=proposal,
            starts_at=timezone.now() + timedelta(days=12),
            label="Créneau faible",
            sort_order=0,
        )
        later = DateOption.objects.create(
            proposal=proposal,
            starts_at=timezone.now() + timedelta(days=13),
            label="Créneau fort",
            sort_order=1,
        )
        launch_availability_poll(proposal, launched_by=self.staff)
        cast_date_vote(early, self.musician, DateVote.Choice.NO)
        cast_date_vote(later, self.musician, DateVote.Choice.YES)

        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:poll_detail", args=[proposal.pk]))
        self.assertEqual(r.status_code, 200)
        ranked = [item["option"].label for item in r.context["options_data"]]
        self.assertEqual(ranked, ["Créneau fort", "Créneau faible"])

    def test_poll_detail_shows_confirm_cta_for_staff(self):
        from planning.models import DateOption
        from planning.services import launch_availability_poll

        self.event.statut = Event.Statut.TENTATIVE
        self.event.save(update_fields=["statut"])
        proposal = DateProposal.objects.create(
            title="À confirmer",
            status=DateProposal.Status.DRAFT,
            linked_event=self.event,
            created_by=self.staff,
        )
        DateOption.objects.create(
            proposal=proposal,
            starts_at=timezone.now() + timedelta(days=14),
            label="Samedi",
        )
        launch_availability_poll(proposal, launched_by=self.staff)

        self.client.login(username="staff1", password="pass12345")
        r = self.client.get(reverse("planning:poll_detail", args=[proposal.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Confirmer l’événement")
        self.assertContains(r, reverse("planning:lock_poll", args=[proposal.pk]))
        # Musicien : pas le CTA staff
        self.client.login(username="musi", password="pass12345")
        r2 = self.client.get(reverse("planning:poll_detail", args=[proposal.pk]))
        self.assertEqual(r2.status_code, 200)
        self.assertNotContains(r2, "Après le sondage, retenez une date")

    def test_roster_shows_confirm_cta_for_open_poll(self):
        from planning.models import DateOption
        from planning.services import launch_availability_poll

        self.event.statut = Event.Statut.TENTATIVE
        self.event.save(update_fields=["statut"])
        proposal = DateProposal.objects.create(
            title="Roster confirm",
            status=DateProposal.Status.DRAFT,
            linked_event=self.event,
            created_by=self.staff,
        )
        DateOption.objects.create(
            proposal=proposal,
            starts_at=timezone.now() + timedelta(days=15),
        )
        launch_availability_poll(proposal, launched_by=self.staff)

        self.client.login(username="staff1", password="pass12345")
        r = self.client.get(reverse("planning:event_roster", args=[self.event.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Sondage ouvert — confirmer")
        self.assertContains(r, "Confirmer l’événement")

    def test_launch_poll_redirects_to_poll_detail(self):
        from planning.models import DateOption

        proposal = DateProposal.objects.create(
            title="Redirect poll",
            status=DateProposal.Status.DRAFT,
            linked_event=self.event,
            created_by=self.staff,
        )
        DateOption.objects.create(
            proposal=proposal,
            starts_at=timezone.now() + timedelta(days=12),
        )
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(reverse("planning:launch_poll", args=[proposal.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.url, reverse("planning:poll_detail", args=[proposal.pk]))


class OpenPollCalendarAndPendingTests(PlanningBaseTestCase):
    """Sondages lancés → propositions calendrier + CTA pending global."""

    def _make_open_poll(self, *day_offsets, title="Dispo mars"):
        from planning.models import DateOption
        from planning.services import launch_availability_poll

        proposal = DateProposal.objects.create(
            title=title,
            status=DateProposal.Status.DRAFT,
            linked_event=self.event,
            created_by=self.staff,
        )
        options = []
        for i, days in enumerate(day_offsets):
            options.append(
                DateOption.objects.create(
                    proposal=proposal,
                    starts_at=timezone.now() + timedelta(days=days),
                    label=f"Option {i + 1}",
                    sort_order=i,
                )
            )
        launch_availability_poll(proposal, launched_by=self.staff)
        proposal.refresh_from_db()
        return proposal, options

    def test_launched_poll_options_appear_as_calendar_proposals(self):
        from datetime import datetime as dt_cls, time as time_cls

        from planning.services import open_poll_calendar_markers_for_user

        # Dates distinctes de l’événement lié (répétition confirmée).
        proposal, options = self._make_open_poll(40, 47, title="Choix date bal")
        opt_day = timezone.localtime(options[0].starts_at).date()

        tz = timezone.get_current_timezone()
        range_start = timezone.make_aware(
            dt_cls.combine(opt_day.replace(day=1), time_cls.min), tz
        )
        range_end = timezone.now() + timedelta(days=120)

        markers = open_poll_calendar_markers_for_user(
            self.musician, range_start=range_start, range_end=range_end
        )
        self.assertEqual(len(markers), 2)
        self.assertTrue(all(m.cal_summary["is_proposal"] for m in markers))
        self.assertTrue(all(m.cal_summary["is_poll_option"] for m in markers))
        self.assertEqual({m.proposal_id for m in markers}, {proposal.pk})

        self.client.login(username="musi", password="pass12345")
        today = timezone.localdate()
        if opt_day.month >= today.month:
            window_year = opt_day.year
        else:
            window_year = opt_day.year - 1
        r = self.client.get(reverse("planning:dashboard"), {"year": window_year})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "has-proposal")
        self.assertContains(r, "Choix date bal")
        self.assertContains(r, "Proposition")

        # Musicien non invité : pas de marqueurs.
        other = User.objects.create_user(
            username="other_musi", password="pass12345", is_musician=True
        )
        markers_other = open_poll_calendar_markers_for_user(
            other, range_start=range_start, range_end=range_end
        )
        self.assertEqual(markers_other, [])

    def test_pending_polls_for_invited_musician_until_fully_voted(self):
        from planning.models import DateVote
        from planning.services import cast_date_vote, pending_polls_for_user

        proposal, options = self._make_open_poll(15, 22, title="Sondage pending")
        pending = pending_polls_for_user(self.musician)
        self.assertEqual([p.pk for p in pending], [proposal.pk])

        # Musicien non concerné
        other = User.objects.create_user(
            username="stranger", password="pass12345", is_musician=True
        )
        self.assertEqual(pending_polls_for_user(other), [])

        # Vote partiel → encore pending
        cast_date_vote(options[0], self.musician, DateVote.Choice.YES)
        self.assertEqual(
            [p.pk for p in pending_polls_for_user(self.musician)], [proposal.pk]
        )

        # Vote complet → plus pending
        cast_date_vote(options[1], self.musician, DateVote.Choice.NO)
        self.assertEqual(pending_polls_for_user(self.musician), [])

        # Calendrier / mes dates : banner global avec boutons de vote
        self.client.login(username="musi", password="pass12345")
        proposal2, options2 = self._make_open_poll(30, 33, title="Encore un sondage")
        r = self.client.get(reverse("planning:my_board"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "pl-poll-banner")
        self.assertContains(r, "Encore un sondage")
        self.assertContains(r, "Sondage")
        self.assertContains(r, "@click=\"vote(")
        self.assertContains(r, reverse("planning:vote_option", args=[options2[0].pk]))

        r2 = self.client.get(reverse("planning:dashboard"))
        self.assertEqual(r2.status_code, 200)
        self.assertContains(r2, "pl-poll-banner")
        self.assertContains(r2, "Encore un sondage")
        self.assertContains(r2, "Oui")
        self.assertContains(r2, "Peut-être")
        self.assertContains(r2, "Non")

        # Page sondage : pas de banner (vote déjà sur la page)
        r3 = self.client.get(reverse("planning:poll_detail", args=[proposal2.pk]))
        self.assertEqual(r3.status_code, 200)
        self.assertNotContains(r3, "pl-poll-banner")

    def test_calendar_shows_recorded_vote_on_poll_marker(self):
        from datetime import datetime as dt_cls, time as time_cls

        from planning.models import DateVote
        from planning.services import cast_date_vote, open_poll_calendar_markers_for_user

        proposal, options = self._make_open_poll(40, title="Vote visible cal")
        cast_date_vote(options[0], self.musician, DateVote.Choice.YES)
        opt_day = timezone.localtime(options[0].starts_at).date()
        tz = timezone.get_current_timezone()
        markers = open_poll_calendar_markers_for_user(
            self.musician,
            range_start=timezone.make_aware(
                dt_cls.combine(opt_day.replace(day=1), time_cls.min), tz
            ),
            range_end=timezone.now() + timedelta(days=120),
        )
        self.assertEqual(len(markers), 1)
        self.assertEqual(markers[0].cal_summary["my_poll_vote"], "yes")
        self.assertEqual(markers[0].cal_summary["my_poll_vote_label"], "Oui")
        self.assertTrue(markers[0].cal_summary["poll_answered"])
        self.assertEqual(
            markers[0].cal_summary["poll_vote_counts"],
            {"yes": 1, "no": 0, "maybe": 0},
        )
        self.assertEqual(
            markers[0].cal_summary["poll_vote_counts_label"],
            "Oui 1 · Peut-être 0 · Non 0",
        )

        self.client.login(username="musi", password="pass12345")
        today = timezone.localdate()
        window_year = opt_day.year if opt_day.month >= today.month else opt_day.year - 1
        r = self.client.get(
            reverse("planning:dashboard"),
            {"year": window_year, "day": opt_day.isoformat()},
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Sondage — vote enregistré")
        self.assertContains(r, "Voir / modifier")
        self.assertContains(r, "Oui 1 · Peut-être 0 · Non 0")
        self.assertNotContains(r, "Votre réponse :")
        self.assertNotContains(r, "Votre vote est enregistré")
        self.assertNotContains(r, "Sondage ouvert — votez pour cette date")

    def test_same_day_tentative_event_shows_poll_vote_status(self):
        """Événement tentative même jour : marqueur omis, carte Event enrichie."""
        from planning.models import DateOption, DateVote
        from planning.services import (
            attach_calendar_summaries,
            attach_open_poll_info_to_events,
            cast_date_vote,
            launch_availability_poll,
        )

        concert_type = EventType.objects.create(nom="Concert")
        starts = timezone.now() + timedelta(days=35)
        event = Event.objects.create(
            titre="Bal d’été",
            type=concert_type,
            venue=self.venue,
            date_debut=starts,
            statut=Event.Statut.TENTATIVE,
            public=False,
            proposed_by=self.staff,
        )
        EventParticipation.objects.create(
            event=event,
            user=self.musician,
            status=self.statuses["invited"],
        )
        proposal = DateProposal.objects.create(
            title="Bal d’été",
            status=DateProposal.Status.DRAFT,
            linked_event=event,
            created_by=self.staff,
            deadline=timezone.localdate() + timedelta(days=3),
        )
        option = DateOption.objects.create(
            proposal=proposal,
            starts_at=starts,
            label="Matinale",
        )
        launch_availability_poll(proposal, launched_by=self.staff)
        cast_date_vote(option, self.musician, DateVote.Choice.MAYBE)

        attach_calendar_summaries([event])
        attach_open_poll_info_to_events([event], self.musician)
        summary = event.cal_summary
        self.assertTrue(summary["has_open_poll"])
        self.assertEqual(summary["my_poll_vote"], "maybe")
        self.assertEqual(summary["my_poll_vote_label"], "Peut-être")
        self.assertTrue(summary["poll_answered"])
        self.assertEqual(summary["poll_vote_counts"], {"yes": 0, "no": 0, "maybe": 1})
        self.assertEqual(summary["poll_vote_counts_label"], "Oui 0 · Peut-être 1 · Non 0")
        self.assertEqual(summary["proposed_by_label"], self.staff.get_full_name() or self.staff.username)
        self.assertEqual(
            summary["deadline_label"],
            (timezone.localdate() + timedelta(days=3)).strftime("%d/%m/%Y"),
        )

        self.client.login(username="musi", password="pass12345")
        day = timezone.localtime(starts).date()
        today = timezone.localdate()
        window_year = day.year if day.month >= today.month else day.year - 1
        r = self.client.get(
            reverse("planning:dashboard"),
            {"year": window_year, "day": day.isoformat()},
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Sondage — vote enregistré")
        self.assertContains(r, "Voir / modifier")
        self.assertContains(r, "Oui 0 · Peut-être 1 · Non 0")
        self.assertNotContains(r, "Votre réponse :")
        self.assertNotContains(r, "Votre vote est enregistré")

    def test_confirmed_event_hides_open_poll_ui(self):
        """Événement confirmé : pas de bloc proposition / sondage même si poll OPEN."""
        from planning.models import DateOption, DateVote
        from planning.services import (
            attach_calendar_summaries,
            attach_open_poll_info_to_events,
            cast_date_vote,
            launch_availability_poll,
            open_poll_calendar_markers_for_user,
        )

        concert_type = EventType.objects.create(nom="Concert")
        starts = timezone.now() + timedelta(days=40)
        event = Event.objects.create(
            titre="Groove Circle",
            type=concert_type,
            venue=self.venue,
            date_debut=starts,
            statut=Event.Statut.CONFIRME,
            public=False,
            proposed_by=self.staff,
        )
        EventParticipation.objects.create(
            event=event,
            user=self.musician,
            status=self.statuses["invited"],
        )
        proposal = DateProposal.objects.create(
            title="Groove Circle",
            status=DateProposal.Status.DRAFT,
            linked_event=event,
            created_by=self.staff,
            deadline=timezone.localdate() + timedelta(days=3),
        )
        option = DateOption.objects.create(
            proposal=proposal,
            starts_at=starts,
            label="Soirée",
        )
        launch_availability_poll(proposal, launched_by=self.staff)
        cast_date_vote(option, self.musician, DateVote.Choice.YES)

        attach_calendar_summaries([event])
        attach_open_poll_info_to_events([event], self.musician)
        summary = event.cal_summary
        self.assertTrue(summary["is_confirmed"])
        self.assertFalse(summary.get("has_open_poll"))
        self.assertEqual(summary.get("proposed_by_label") or "", "")
        self.assertEqual(summary.get("deadline_label") or "", "")

        markers = open_poll_calendar_markers_for_user(
            self.musician,
            range_start=timezone.now() - timedelta(days=1),
            range_end=timezone.now() + timedelta(days=120),
        )
        self.assertFalse(any(m.pk == option.pk for m in markers))

        from chat.services import ensure_event_room

        room = ensure_event_room(event)
        from chat.models import ChatMembership

        ChatMembership.objects.get_or_create(
            room=room,
            user=self.musician,
            defaults={"subscribed": True},
        )

        self.client.login(username="musi", password="pass12345")
        day = timezone.localtime(starts).date()
        today = timezone.localdate()
        window_year = day.year if day.month >= today.month else day.year - 1
        r = self.client.get(
            reverse("planning:dashboard"),
            {"year": window_year, "day": day.isoformat()},
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Groove Circle")
        self.assertContains(r, "Confirmé")
        self.assertNotContains(r, "Sondage — vote enregistré")
        self.assertNotContains(r, "Répondre au sondage")
        self.assertNotContains(r, "Proposé par")
        self.assertNotContains(r, "Deadline")
        self.assertContains(r, "Ma présence")
        self.assertContains(r, "Salon")
        self.assertContains(r, "calendarChatEmbed")
        self.assertContains(r, reverse("chat:room_embed", args=[room.pk]))


class StaffProposeLaunchPollTests(PlanningBaseTestCase):
    def test_staff_can_launch_poll_from_propose_form(self):
        concert_type = EventType.objects.create(nom="Concert")
        day = (timezone.localdate() + timedelta(days=20)).isoformat()
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:propose_event"),
            {
                "titre": "Nouveau bal",
                "date": day,
                "time": "20:00",
                "type_id": concert_type.pk,
                "venue_mode": "existing",
                "venue_id": self.venue.pk,
                "deadline": (timezone.localdate() + timedelta(days=10)).isoformat(),
                "launch_poll": "1",
                "audience": "all",
            },
        )
        self.assertEqual(r.status_code, 302)
        event = Event.objects.get(titre="Nouveau bal")
        proposal = DateProposal.objects.get(linked_event=event)
        self.assertEqual(proposal.status, DateProposal.Status.OPEN)
        self.assertEqual(proposal.audience, DateProposal.Audience.ALL)
        self.assertIsNotNone(proposal.launched_at)
        self.assertEqual(proposal.launched_by_id, self.staff.pk)
        self.assertEqual(
            proposal.deadline, timezone.localdate() + timedelta(days=10)
        )
        self.assertEqual(event.proposed_by_id, self.staff.pk)

    def test_staff_propose_without_launch_keeps_draft(self):
        concert_type = EventType.objects.create(nom="Concert")
        day = (timezone.localdate() + timedelta(days=21)).isoformat()
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:propose_event"),
            {
                "titre": "Brouillon sondage",
                "date": day,
                "time": "19:00",
                "type_id": concert_type.pk,
                "venue_mode": "existing",
                "venue_id": self.venue.pk,
                "deadline": (timezone.localdate() + timedelta(days=5)).isoformat(),
            },
        )
        self.assertEqual(r.status_code, 302)
        event = Event.objects.get(titre="Brouillon sondage")
        proposal = DateProposal.objects.get(linked_event=event)
        self.assertEqual(proposal.status, DateProposal.Status.DRAFT)
        self.assertEqual(proposal.audience, DateProposal.Audience.ALL)

    def test_double_propose_same_payload_creates_one_event(self):
        from django.core.cache import cache

        cache.clear()
        concert_type = EventType.objects.create(nom="Concert")
        day = (timezone.localdate() + timedelta(days=22)).isoformat()
        payload = {
            "titre": "Guinguette double",
            "date": day,
            "time": "18:00",
            "type_id": concert_type.pk,
            "venue_mode": "existing",
            "venue_id": self.venue.pk,
            "deadline": (timezone.localdate() + timedelta(days=7)).isoformat(),
            "launch_poll": "1",
            "audience": "all",
        }
        self.client.login(username="staff1", password="pass12345")
        r1 = self.client.post(reverse("planning:propose_event"), payload)
        r2 = self.client.post(reverse("planning:propose_event"), payload)
        self.assertEqual(r1.status_code, 302)
        self.assertEqual(r2.status_code, 302)
        events = Event.objects.filter(titre="Guinguette double")
        self.assertEqual(events.count(), 1)
        self.assertEqual(
            DateProposal.objects.filter(linked_event=events.get()).count(), 1
        )


class PollDeadlineEditTests(PlanningBaseTestCase):
    def test_author_can_update_deadline(self):
        proposal = DateProposal.objects.create(
            title="Deadline editable",
            status=DateProposal.Status.DRAFT,
            created_by=self.musician,
            deadline=timezone.localdate() + timedelta(days=2),
            linked_event=self.event,
            deadline_reminder_sent_at=timezone.now(),
        )
        new_deadline = timezone.localdate() + timedelta(days=9)
        self.client.login(username="musi", password="pass12345")
        r = self.client.post(
            reverse("planning:update_poll_deadline", args=[proposal.pk]),
            {"deadline": new_deadline.isoformat()},
        )
        self.assertEqual(r.status_code, 302)
        proposal.refresh_from_db()
        self.assertEqual(proposal.deadline, new_deadline)
        self.assertIsNone(proposal.deadline_reminder_sent_at)

    def test_other_musician_cannot_update_deadline(self):
        proposal = DateProposal.objects.create(
            title="Deadline locked",
            status=DateProposal.Status.OPEN,
            created_by=self.staff,
            deadline=timezone.localdate() + timedelta(days=2),
            linked_event=self.event,
        )
        self.client.login(username="musi", password="pass12345")
        r = self.client.post(
            reverse("planning:update_poll_deadline", args=[proposal.pk]),
            {"deadline": (timezone.localdate() + timedelta(days=20)).isoformat()},
        )
        self.assertEqual(r.status_code, 403)
        proposal.refresh_from_db()
        self.assertEqual(proposal.deadline, timezone.localdate() + timedelta(days=2))


class PollOptionsEditTests(PlanningBaseTestCase):
    def _make_open_poll(self, *, created_by, starts=None):
        starts = starts or (timezone.now() + timedelta(days=10))
        proposal = DateProposal.objects.create(
            title="Options editable",
            status=DateProposal.Status.OPEN,
            created_by=created_by,
            deadline=timezone.localdate() + timedelta(days=5),
            linked_event=self.event,
        )
        option = DateOption.objects.create(
            proposal=proposal,
            starts_at=starts,
            sort_order=0,
        )
        return proposal, option

    def test_author_can_update_option_datetime(self):
        self.event.statut = Event.Statut.TENTATIVE
        self.event.save(update_fields=["statut"])
        proposal, option = self._make_open_poll(created_by=self.musician)
        new_starts = timezone.make_aware(
            datetime.combine(
                timezone.localdate() + timedelta(days=18), time(20, 30)
            )
        )
        self.client.login(username="musi", password="pass12345")
        r = self.client.post(
            reverse("planning:update_poll_options", args=[proposal.pk]),
            {
                f"option_starts_{option.pk}": new_starts.strftime("%Y-%m-%dT%H:%M"),
                f"option_label_{option.pk}": "Soirée",
            },
        )
        self.assertEqual(r.status_code, 302)
        option.refresh_from_db()
        self.assertEqual(
            timezone.localtime(option.starts_at).strftime("%Y-%m-%d %H:%M"),
            new_starts.strftime("%Y-%m-%d %H:%M"),
        )
        self.assertEqual(option.label, "Soirée")
        self.event.refresh_from_db()
        self.assertEqual(
            timezone.localtime(self.event.date_debut).strftime("%Y-%m-%d %H:%M"),
            new_starts.strftime("%Y-%m-%d %H:%M"),
        )

    def test_staff_can_add_option(self):
        proposal, option = self._make_open_poll(created_by=self.staff)
        new_starts = timezone.make_aware(
            datetime.combine(
                timezone.localdate() + timedelta(days=22), time(14, 0)
            )
        )
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:update_poll_options", args=[proposal.pk]),
            {
                f"option_starts_{option.pk}": timezone.localtime(
                    option.starts_at
                ).strftime("%Y-%m-%dT%H:%M"),
                "new_option_starts_0": new_starts.strftime("%Y-%m-%dT%H:%M"),
                "new_option_label_0": "Après-midi",
            },
        )
        self.assertEqual(r.status_code, 302)
        self.assertEqual(proposal.options.count(), 2)
        added = proposal.options.exclude(pk=option.pk).get()
        self.assertEqual(added.label, "Après-midi")

    def test_cannot_delete_last_option(self):
        proposal, option = self._make_open_poll(created_by=self.staff)
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:update_poll_options", args=[proposal.pk]),
            {f"option_delete_{option.pk}": "1"},
        )
        self.assertEqual(r.status_code, 302)
        self.assertEqual(proposal.options.count(), 1)

    def test_other_musician_cannot_update_options(self):
        proposal, option = self._make_open_poll(created_by=self.staff)
        self.client.login(username="musi", password="pass12345")
        r = self.client.post(
            reverse("planning:update_poll_options", args=[proposal.pk]),
            {
                f"option_starts_{option.pk}": (
                    timezone.localdate() + timedelta(days=40)
                ).strftime("%Y-%m-%dT19:00"),
            },
        )
        self.assertEqual(r.status_code, 403)

    def test_locked_poll_options_not_editable(self):
        proposal, option = self._make_open_poll(created_by=self.staff)
        proposal.status = DateProposal.Status.LOCKED
        proposal.save(update_fields=["status"])
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:update_poll_options", args=[proposal.pk]),
            {
                f"option_starts_{option.pk}": (
                    timezone.localdate() + timedelta(days=40)
                ).strftime("%Y-%m-%dT19:00"),
            },
        )
        self.assertEqual(r.status_code, 302)
        option.refresh_from_db()
        # Unchanged (still ~10 days from creation helper)
        self.assertLess(
            abs((option.starts_at - timezone.now()).total_seconds() - 10 * 86400),
            3600,
        )


class RosterStatusTests(PlanningBaseTestCase):
    def test_new_event_does_not_auto_invite(self):
        event = Event.objects.create(
            titre="Nouvelle date",
            type=self.event_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=21),
            statut=Event.Statut.TENTATIVE,
            public=False,
        )
        self.assertFalse(
            EventParticipation.objects.filter(event=event).exists()
        )

    def test_invite_titulaires_endpoint(self):
        # Retirer le titulaire pour retester la convocation manuelle.
        EventParticipation.objects.filter(
            event=self.event, user=self.musician
        ).delete()
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:invite_titulaires", args=[self.event.pk])
        )
        self.assertEqual(r.status_code, 302)
        self.assertTrue(
            EventParticipation.objects.filter(
                event=self.event, user=self.musician
            ).exists()
        )
        part = EventParticipation.objects.get(event=self.event, user=self.musician)
        self.assertEqual(part.poste, MusicianProfile.Poste.TROMPETTE_1)
        self.assertEqual(part.role_kind, EventParticipation.RoleKind.TITULAIRE)
        self.assertFalse(
            EventParticipation.objects.filter(
                event=self.event, user=self.sub
            ).exists()
        )


class PublicationTests(PlanningBaseTestCase):
    def test_roster_organisation_form_has_parent_modes(self):
        self.client.login(username="staff1", password="pass12345")
        r = self.client.get(reverse("planning:event_roster", args=[self.event.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'name="parent_mode"')
        self.assertContains(r, 'name="parent_titre"')
        self.assertContains(r, "CMS concerts")
        self.assertNotContains(r, 'name="public"')

    def test_publication_can_create_new_parent(self):
        self.client.login(username="staff1", password="pass12345")
        before = Event.objects.count()
        r = self.client.post(
            reverse("planning:event_publication", args=[self.event.pk]),
            {
                "organisme": "Festival JOY",
                "parent_mode": "new",
                "parent_titre": "Saison jazz 2026",
            },
        )
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Event.objects.count(), before + 1)
        self.event.refresh_from_db()
        self.assertFalse(self.event.public)
        self.assertEqual(self.event.organisme, "Festival JOY")
        self.assertIsNotNone(self.event.parent_id)
        self.assertEqual(self.event.parent.titre, "Saison jazz 2026")
        self.assertFalse(
            EventParticipation.objects.filter(event=self.event.parent).exists()
        )
        self.assertTrue(Organisme.objects.filter(nom="Festival JOY").exists())

    def test_publication_can_link_existing_parent(self):
        parent = Event.objects.create(
            titre="Festival existant",
            type=self.event_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=30),
            statut=Event.Statut.TENTATIVE,
            public=False,
        )
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:event_publication", args=[self.event.pk]),
            {
                "organisme": "",
                "parent_mode": "existing",
                "parent_id": str(parent.pk),
            },
        )
        self.assertEqual(r.status_code, 302)
        self.event.refresh_from_db()
        self.assertEqual(self.event.parent_id, parent.pk)
        self.assertFalse(self.event.public)

    def test_publication_new_parent_requires_titre(self):
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:event_publication", args=[self.event.pk]),
            {
                "parent_mode": "new",
                "parent_titre": "  ",
            },
        )
        self.assertEqual(r.status_code, 302)
        self.event.refresh_from_db()
        self.assertIsNone(self.event.parent_id)
        self.assertFalse(self.event.public)

    def test_public_toggle_is_on_cms_not_roster(self):
        self.client.login(username="staff1", password="pass12345")
        self.event.public = False
        self.event.save(update_fields=["public"])
        r = self.client.post(
            reverse("planning:event_publication", args=[self.event.pk]),
            {
                "organisme": "",
                "parent_mode": "none",
                "public": "on",
            },
        )
        self.assertEqual(r.status_code, 302)
        self.event.refresh_from_db()
        self.assertFalse(self.event.public)


class AutoPublishTests(PlanningBaseTestCase):
    def setUp(self):
        super().setUp()
        self.concert_type = EventType.objects.create(nom="Concert", is_rehearsal=False)

    def test_lock_poll_publishes_concert(self):
        from planning.models import DateOption

        starts = timezone.now() + timedelta(days=14)
        proposal = DateProposal.objects.create(
            title="Concert mars",
            status=DateProposal.Status.DRAFT,
            created_by=self.staff,
        )
        option = DateOption.objects.create(
            proposal=proposal,
            starts_at=starts,
            label="Vendredi",
        )

        self.client.login(username="staff1", password="pass12345")
        self.client.post(reverse("planning:launch_poll", args=[proposal.pk]))
        r = self.client.post(
            reverse("planning:lock_poll", args=[proposal.pk]),
            {
                "option_id": option.pk,
                "venue_mode": "existing",
                "venue_id": self.venue.pk,
                "type_id": self.concert_type.pk,
            },
        )
        self.assertEqual(r.status_code, 302)
        proposal.refresh_from_db()
        event = proposal.linked_event
        event.refresh_from_db()
        self.assertEqual(event.statut, Event.Statut.CONFIRME)
        self.assertTrue(event.public)

    def test_lock_linked_event_publishes_when_confirmed(self):
        from planning.models import DateOption
        from planning.services import launch_availability_poll

        event = Event.objects.create(
            titre="Concert à valider",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=21),
            statut=Event.Statut.TENTATIVE,
            public=False,
        )
        starts = timezone.now() + timedelta(days=30)
        proposal = DateProposal.objects.create(
            title="Dispo concert",
            status=DateProposal.Status.DRAFT,
            linked_event=event,
            created_by=self.staff,
        )
        option = DateOption.objects.create(
            proposal=proposal,
            starts_at=starts,
            ends_at=starts + timedelta(hours=2),
            label="Option A",
        )
        launch_availability_poll(proposal, launched_by=self.staff)

        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:lock_poll", args=[proposal.pk]),
            {"option_id": option.pk},
        )
        self.assertEqual(r.status_code, 302)
        event.refresh_from_db()
        self.assertEqual(event.statut, Event.Statut.CONFIRME)
        self.assertTrue(event.public)

    def test_rehearsal_stays_private_when_confirmed(self):
        self.assertEqual(self.event.statut, Event.Statut.CONFIRME)
        self.assertTrue(self.event.is_rehearsal)
        self.assertFalse(self.event.public)

    def test_cancelled_event_unpublished(self):
        event = Event.objects.create(
            titre="Concert annulé",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=10),
            statut=Event.Statut.CONFIRME,
            public=True,
        )
        event.statut = Event.Statut.ANNULE
        event.save(update_fields=["statut"])
        event.refresh_from_db()
        self.assertFalse(event.public)

    def test_manual_unpublish_not_overridden_on_edit(self):
        event = Event.objects.create(
            titre="Concert dépublié",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=10),
            statut=Event.Statut.CONFIRME,
            public=True,
        )
        Event.objects.filter(pk=event.pk).update(public=False)
        event.refresh_from_db()
        event.description = "Mise à jour affiche"
        event.save(update_fields=["description"])
        event.refresh_from_db()
        self.assertFalse(event.public)


class SubstituteTests(PlanningBaseTestCase):
    def test_propose_and_accept(self):
        set_participation_response(self.participation, "no")
        req = propose_substitute(self.participation, self.sub)
        self.assertEqual(req.status, SubstituteRequest.Status.PROPOSED)
        self.participation.refresh_from_db()
        self.assertEqual(self.participation.status.code, "replacement_needed")

        respond_substitute_request(req, accept=True)
        req.refresh_from_db()
        self.assertEqual(req.status, SubstituteRequest.Status.ACCEPTED)
        sub_part = EventParticipation.objects.get(event=self.event, user=self.sub)
        self.assertEqual(sub_part.status.code, "confirmed")
        self.participation.refresh_from_db()
        self.assertEqual(self.participation.status.code, "declined")

    def test_claim_endpoint(self):
        set_participation_response(self.participation, "no")
        req = propose_substitute(self.participation, self.sub)
        self.client.login(username="sub1", password="pass12345")
        r = self.client.post(
            reverse("planning:claim_sub", args=[req.pk]),
            data='{"accept":true}',
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])


class EquipmentTests(PlanningBaseTestCase):
    def test_assign_and_update_status(self):
        item = EquipmentItem.objects.create(name="Pupitre chef", category="Scène")
        assignment = EventEquipmentAssignment.objects.create(
            event=self.event,
            item=item,
            assigned_to=self.musician,
        )
        self.client.login(username="musi", password="pass12345")
        r = self.client.post(
            reverse("planning:equipment_status", args=[assignment.pk]),
            data='{"status":"ok"}',
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        assignment.refresh_from_db()
        self.assertEqual(assignment.status, "ok")

    def test_staff_add_equipment(self):
        item = EquipmentItem.objects.create(name="Câbles", category="Sono")
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:add_event_equipment", args=[self.event.pk]),
            {"item_id": item.pk, "assigned_to": self.musician.pk},
        )
        self.assertEqual(r.status_code, 302)
        self.assertTrue(
            EventEquipmentAssignment.objects.filter(
                event=self.event, item=item
            ).exists()
        )

    def test_roster_lists_default_big_band_equipment(self):
        self.client.login(username="staff1", password="pass12345")
        r = self.client.get(reverse("planning:event_roster", args=[self.event.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Système de sonorisation (PA)")
        self.assertContains(r, "Pupitres musiciens (lot)")
        self.assertContains(r, "+ Nouveau matériel")
        self.assertContains(r, "joy-staff-ui")
        self.assertContains(r, "Organisation")
        self.assertContains(r, "Convoquer tous les titulaires")

    def test_musician_can_suggest_equipment(self):
        item = EquipmentItem.objects.create(name="Retours de scène", category="Sono")
        self.client.login(username="musi", password="pass12345")
        r = self.client.post(
            reverse("planning:suggest_event_equipment", args=[self.event.pk]),
            {
                "item_id": item.pk,
                "note": "utile pour la rythmique",
                "next": reverse("planning:event_detail", args=[self.event.pk]),
            },
        )
        self.assertEqual(r.status_code, 302)
        assignment = EventEquipmentAssignment.objects.get(event=self.event, item=item)
        self.assertEqual(assignment.status, "needed")
        self.assertIsNone(assignment.assigned_to_id)
        self.assertIn("Proposé par", assignment.notes)
        self.assertIn("utile pour la rythmique", assignment.notes)

    def test_musician_suggest_free_text(self):
        self.client.login(username="musi", password="pass12345")
        r = self.client.post(
            reverse("planning:suggest_event_equipment", args=[self.event.pk]),
            {
                "item_id": "__new__",
                "item_name": "Pied de partition extra",
                "next": reverse("planning:event_detail", args=[self.event.pk]),
            },
        )
        self.assertEqual(r.status_code, 302)
        self.assertTrue(
            EventEquipmentAssignment.objects.filter(
                event=self.event, item__name="Pied de partition extra"
            ).exists()
        )

    def test_staff_can_add_new_equipment_from_roster(self):
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:add_event_equipment", args=[self.event.pk]),
            {
                "item_id": "__new__",
                "item_name": "Pied de partition pliant",
                "item_category": "Scène",
                "assigned_to": self.musician.pk,
            },
        )
        self.assertEqual(r.status_code, 302)
        item = EquipmentItem.objects.get(name="Pied de partition pliant")
        self.assertEqual(item.category, "Scène")
        self.assertTrue(
            EventEquipmentAssignment.objects.filter(
                event=self.event, item=item
            ).exists()
        )

    def test_new_equipment_rejects_unknown_category(self):
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:add_event_equipment", args=[self.event.pk]),
            {
                "item_id": "__new__",
                "item_name": "Truc inventé",
                "item_category": "Hors catalogue",
            },
        )
        self.assertEqual(r.status_code, 302)
        self.assertFalse(
            EquipmentItem.objects.filter(name="Truc inventé").exists()
        )


class StaffAdminTests(PlanningBaseTestCase):
    def test_admin_staff_only(self):
        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:admin"))
        self.assertIn(r.status_code, (302, 403))

        self.client.login(username="staff1", password="pass12345")
        r = self.client.get(reverse("planning:admin"))
        self.assertEqual(r.status_code, 200)

    def test_musicians_admin_staff_only(self):
        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:admin_musicians"))
        self.assertIn(r.status_code, (302, 403))

        self.client.login(username="staff1", password="pass12345")
        r = self.client.get(reverse("planning:admin_musicians"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Ada")
        self.assertContains(r, "1er trompette")

    def test_create_musician_with_dual_roles(self):
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:admin_musician_add"),
            {
                "first_name": "Billie",
                "last_name": "Holiday",
                "email": "billie@example.com",
                "phone": "+33600000000",
                "poste_titulaire": MusicianProfile.Poste.TROMPETTE_3,
                "poste_remplacant": MusicianProfile.Poste.TROMPETTE_4,
                "poste_remplacant_2": MusicianProfile.Poste.TROMPETTE_2,
                "poste_remplacant_3": "",
                "poste_remplacant_4": "",
                "poste_remplacant_5": "",
                "is_active": "on",
            },
        )
        self.assertEqual(r.status_code, 302)
        user = User.objects.get(email="billie@example.com")
        self.assertTrue(user.is_musician)
        profile = user.musician_profile
        self.assertEqual(profile.poste_titulaire, MusicianProfile.Poste.TROMPETTE_3)
        self.assertEqual(
            profile.postes_remplacant,
            [
                MusicianProfile.Poste.TROMPETTE_4,
                MusicianProfile.Poste.TROMPETTE_2,
            ],
        )
        self.assertTrue(profile.is_titulaire)
        self.assertTrue(profile.is_remplacant)
        self.assertEqual(profile.section.code, "trompette")

    def test_create_musician_with_five_remplacant_postes(self):
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:admin_musician_add"),
            {
                "first_name": "Cinq",
                "last_name": "Remp",
                "email": "cinqremp@example.com",
                "phone": "",
                "poste_titulaire": MusicianProfile.Poste.TROMPETTE_1,
                "poste_remplacant": MusicianProfile.Poste.TROMPETTE_2,
                "poste_remplacant_2": MusicianProfile.Poste.TROMPETTE_3,
                "poste_remplacant_3": MusicianProfile.Poste.TROMPETTE_4,
                "poste_remplacant_4": MusicianProfile.Poste.ALTO_1,
                "poste_remplacant_5": MusicianProfile.Poste.BARYTON,
                "is_active": "on",
            },
        )
        self.assertEqual(r.status_code, 302)
        profile = User.objects.get(email="cinqremp@example.com").musician_profile
        self.assertEqual(
            profile.postes_remplacant,
            [
                MusicianProfile.Poste.TROMPETTE_2,
                MusicianProfile.Poste.TROMPETTE_3,
                MusicianProfile.Poste.TROMPETTE_4,
                MusicianProfile.Poste.ALTO_1,
                MusicianProfile.Poste.BARYTON,
            ],
        )
        self.assertEqual(profile.poste_remplacant_5, MusicianProfile.Poste.BARYTON)

    def test_reject_same_poste_for_both_roles(self):
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:admin_musician_add"),
            {
                "first_name": "Dup",
                "last_name": "Poste",
                "email": "dup@example.com",
                "phone": "",
                "poste_titulaire": MusicianProfile.Poste.PIANO,
                "poste_remplacant": MusicianProfile.Poste.PIANO,
                "poste_remplacant_2": "",
                "poste_remplacant_3": "",
                "poste_remplacant_4": "",
                "poste_remplacant_5": "",
                "is_active": "on",
            },
        )
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(email="dup@example.com").exists())

    def test_reject_duplicate_remplacant_postes(self):
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:admin_musician_add"),
            {
                "first_name": "Dup",
                "last_name": "Remp",
                "email": "dupremp@example.com",
                "phone": "",
                "poste_titulaire": MusicianProfile.Poste.PIANO,
                "poste_remplacant": MusicianProfile.Poste.BASSE,
                "poste_remplacant_2": MusicianProfile.Poste.BASSE,
                "poste_remplacant_3": "",
                "poste_remplacant_4": "",
                "poste_remplacant_5": "",
                "is_active": "on",
            },
        )
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(email="dupremp@example.com").exists())

    def test_section_derived_from_poste_titulaire(self):
        profile = self.musician.musician_profile
        profile.poste_titulaire = MusicianProfile.Poste.ALTO_1
        profile.save()
        profile.refresh_from_db()
        self.assertEqual(profile.section.code, "sax-alto")
        profile.poste_titulaire = ""
        profile.save()
        profile.refresh_from_db()
        self.assertIsNone(profile.section_id)


class CalendarSummaryTests(PlanningBaseTestCase):
    def test_summary_counts_titulaire_and_remplacant(self):
        set_participation_response(self.participation, "yes")
        EventParticipation.objects.create(
            event=self.event,
            user=self.sub,
            status=self.statuses["confirmed"],
            comment="Remplaçant",
        )
        summary = calendar_summaries_for_events([self.event])[self.event.pk]
        self.assertEqual(summary["n_titulaires"], 1)
        self.assertEqual(summary["n_remplacants"], 1)
        self.assertEqual(summary["n_presents"], 2)
        self.assertEqual(summary["instruments_manquants"], [])
        self.assertEqual(summary["lieu"], "Salle Test — La Roche-sur-Yon")

    def test_summary_missing_section_when_no_confirmed(self):
        sax = OrchestraSection.objects.create(
            code="sax", name="Saxophones", sort_order=20
        )
        sax_player = User.objects.create_user(
            username="sax1",
            password="pass12345",
            is_musician=True,
        )
        profile = sax_player.musician_profile
        profile.section = sax
        profile.poste_titulaire = MusicianProfile.Poste.ALTO_1
        profile.save()
        summary = calendar_summaries_for_events([self.event])[self.event.pk]
        self.assertIn("Trompettes", summary["instruments_manquants"])
        self.assertIn("Saxophones altos", summary["instruments_manquants"])

    def test_summary_maybe_shows_remind_on_missing_section(self):
        remind = timezone.localdate() + timedelta(days=3)
        set_participation_response(
            self.participation,
            "maybe",
            maybe_remind_at=remind.isoformat(),
        )
        self.participation.poste = MusicianProfile.Poste.TROMPETTE_1
        self.participation.role_kind = EventParticipation.RoleKind.TITULAIRE
        self.participation.save(update_fields=["poste", "role_kind"])
        summary = calendar_summaries_for_events([self.event])[self.event.pk]
        self.assertEqual(summary["n_maybe"], 1)
        self.assertEqual(summary["n_presents"], 0)
        self.assertIn("Trompettes", summary["instruments_manquants"])
        tromp = next(
            m
            for m in summary["instruments_manquants_detail"]
            if m["name"] == "Trompettes"
        )
        self.assertEqual(len(tromp["maybe"]), 1)
        self.assertEqual(tromp["maybe"][0]["name"], "Ada Lovelace")
        self.assertEqual(tromp["maybe"][0]["remind_at"], remind)
        self.assertTrue(tromp["eligible"] or tromp["eligible"] == [])

    def test_missing_detail_lists_eligible_remplacants(self):
        summary = calendar_summaries_for_events([self.event])[self.event.pk]
        self.assertIn("Trompettes", summary["instruments_manquants"])
        tromp = next(
            d
            for d in summary["instruments_manquants_detail"]
            if d["code"] == "trompette"
        )
        eligible_ids = {e["user_id"] for e in tromp["eligible"]}
        self.assertIn(self.sub.pk, eligible_ids)
        self.assertNotIn(self.musician.pk, eligible_ids)
        slot = next(e["invite_slot"] for e in tromp["eligible"] if e["user_id"] == self.sub.pk)
        self.assertEqual(slot, f"{self.sub.pk}:trompette_2")

    def test_calendar_staff_sees_invite_button_for_missing(self):
        self.client.login(username="staff1", password="pass12345")
        year = timezone.localtime(self.event.date_debut).year
        day = timezone.localtime(self.event.date_debut).date().isoformat()
        r = self.client.get(
            reverse("planning:dashboard"),
            {"year": year, "day": day},
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Trompettes")
        self.assertContains(r, "Inviter")
        self.assertContains(r, f'name="invite_slot"')
        self.assertContains(r, f"{self.sub.pk}:trompette_2")
        self.assertContains(r, "data-missing-invite-locks")
        self.assertContains(r, f'data-user-id="{self.sub.pk}"')
        self.assertContains(r, "initMissingInviteLocks")

    def test_calendar_shows_concert_and_presence_stats(self):
        from planning.services import invite_musician_to_event

        concert_type = EventType.objects.create(nom="Concert")
        concert = Event.objects.create(
            titre="Concert d’été",
            type=concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=21),
            statut=Event.Statut.CONFIRME,
            public=True,
        )
        part, _ = invite_musician_to_event(concert, self.musician, send_notification=False)
        set_participation_response(part, "yes")

        year = timezone.localtime(concert.date_debut).year
        day = timezone.localtime(concert.date_debut).date().isoformat()

        self.client.login(username="musi", password="pass12345")
        r = self.client.get(
            reverse("planning:dashboard"),
            {"year": year, "day": day},
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Concert d’été")
        self.assertContains(r, "has-confirmed")
        # Musicien : ma présence (pas les stats orchestre staff).
        self.assertContains(r, "Ma présence")
        self.assertNotContains(r, "Présents")
        self.assertNotContains(r, "Instruments manquants")

        self.client.login(username="staff1", password="pass12345")
        r_staff = self.client.get(
            reverse("planning:dashboard"),
            {"year": year, "day": day},
        )
        self.assertEqual(r_staff.status_code, 200)
        self.assertContains(r_staff, "Présents")
        self.assertContains(r_staff, "Instruments manquants")
        self.assertContains(r_staff, "(1 tit. · 0 remp.)")

    def test_calendar_hides_rehearsal_presence_from_musician(self):
        set_participation_response(self.participation, "yes")
        year = timezone.localtime(self.event.date_debut).year
        day = timezone.localtime(self.event.date_debut).date().isoformat()

        self.client.login(username="musi", password="pass12345")
        r = self.client.get(
            reverse("planning:dashboard"),
            {"year": year, "day": day},
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Répète vendredi")
        self.assertNotContains(r, "Présents")
        self.assertNotContains(r, "Instruments manquants")
        self.assertContains(r, "Setlist")
        self.assertContains(r, "Pas encore de morceaux")

        self.client.login(username="staff1", password="pass12345")
        r_staff = self.client.get(
            reverse("planning:dashboard"),
            {"year": year, "day": day},
        )
        self.assertEqual(r_staff.status_code, 200)
        self.assertContains(r_staff, "Présents")
        self.assertContains(r_staff, "Instruments manquants")
        self.assertContains(r_staff, "joy-staff-ui")
        self.assertContains(r_staff, "joy-musician-fallback")
        self.assertContains(r_staff, "Pas encore de morceaux")

    def test_calendar_distinguishes_proposal_from_confirmed(self):
        from planning.services import launch_availability_poll

        concert_type = EventType.objects.create(nom="Concert distingué")
        proposal = Event.objects.create(
            titre="Proposition bal",
            type=concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=30),
            statut=Event.Statut.TENTATIVE,
        )
        poll = DateProposal.objects.create(
            title="Proposition bal",
            status=DateProposal.Status.DRAFT,
            linked_event=proposal,
            created_by=self.staff,
            audience=DateProposal.Audience.ALL,
        )
        DateOption.objects.create(
            proposal=poll,
            starts_at=proposal.date_debut,
        )
        launch_availability_poll(poll, launched_by=self.staff)
        confirmed = Event.objects.create(
            titre="Concert validé",
            type=concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=31),
            statut=Event.Statut.CONFIRME,
        )
        summaries = calendar_summaries_for_events([proposal, confirmed, self.event])
        self.assertTrue(summaries[proposal.pk]["is_proposal"])
        self.assertEqual(summaries[proposal.pk]["layer"], "proposal")
        self.assertTrue(summaries[confirmed.pk]["is_confirmed"])
        self.assertEqual(summaries[confirmed.pk]["layer"], "confirmed")
        self.assertTrue(summaries[self.event.pk]["is_rehearsal"])
        self.assertEqual(summaries[self.event.pk]["layer"], "rehearsal")

        self.client.login(username="musi", password="pass12345")
        year = timezone.localtime(proposal.date_debut).year
        r = self.client.get(reverse("planning:dashboard"), {"year": year})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "has-proposal")
        self.assertContains(r, "has-confirmed")
        self.assertContains(r, "Proposition")
        self.assertContains(r, "Confirmé")

    def test_calendar_shows_setlist_link(self):
        from repertoire.models import Setlist

        concert_type = EventType.objects.create(nom="Concert setlist")
        concert = Event.objects.create(
            titre="Bal setlist",
            type=concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=25),
            statut=Event.Statut.CONFIRME,
            public=True,
        )
        sl = Setlist.objects.create(title="Programme bal", event=concert, is_active=True)

        self.client.login(username="musi", password="pass12345")
        year = timezone.localtime(concert.date_debut).year
        r = self.client.get(reverse("planning:dashboard"), {"year": year})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Setlist — Programme bal")
        self.assertContains(r, f"{reverse('planning:event_detail', args=[concert.pk])}#setlist")

        self.client.login(username="staff1", password="pass12345")
        r2 = self.client.get(reverse("planning:dashboard"), {"year": year})
        self.assertEqual(r2.status_code, 200)
        self.assertContains(r2, reverse("repertoire:staff_setlist_edit", args=[sl.pk]))

    def test_calendar_day_panel_order_presence_setlist_roadmap_salon(self):
        """Panneau jour : Ma présence → Setlist → Feuille de route → Salon."""
        from chat.models import ChatMembership
        from chat.services import ensure_event_room
        from planning.models import EventRoadmap
        from repertoire.models import Setlist

        concert_type = EventType.objects.create(nom="Concert ordre panneau")
        concert = Event.objects.create(
            titre="Ordre panneau",
            type=concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=28),
            statut=Event.Statut.CONFIRME,
            public=True,
        )
        EventParticipation.objects.create(
            event=concert,
            user=self.musician,
            status=self.statuses["invited"],
        )
        Setlist.objects.create(title="Programme ordre", event=concert, is_active=True)
        EventRoadmap.objects.create(
            event=concert,
            dress_code="noir",
            material_notes="Partitions",
            notified_at=timezone.now(),
        )
        room = ensure_event_room(concert)
        ChatMembership.objects.get_or_create(room=room, user=self.musician)

        self.client.login(username="musi", password="pass12345")
        year = timezone.localtime(concert.date_debut).year
        day = timezone.localtime(concert.date_debut).date().isoformat()
        r = self.client.get(
            reverse("planning:dashboard"), {"year": year, "day": day}
        )
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        i_presence = html.find("Ma présence")
        i_setlist = html.find("Setlist — Programme ordre")
        i_roadmap = html.find("Feuille de route")
        i_salon = html.find('aria-label="Salon"')
        self.assertGreater(i_presence, 0)
        self.assertGreater(i_setlist, i_presence)
        self.assertGreater(i_roadmap, i_setlist)
        self.assertGreater(i_salon, i_roadmap)

    def test_same_day_events_use_desktop_columns(self):
        """Deux ou trois événements le même jour : panneau en colonnes."""
        concert_type = EventType.objects.create(nom="Concert colonnes")
        day = timezone.localdate() + timedelta(days=12)
        for hour, title in ((15, "Matinée"), (20, "Soirée")):
            Event.objects.create(
                titre=title,
                type=concert_type,
                venue=self.venue,
                date_debut=timezone.make_aware(
                    datetime.combine(day, time(hour, 0))
                ),
                statut=Event.Statut.CONFIRME,
                public=True,
            )
        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:dashboard"), {"year": day.year})
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        iso = day.isoformat()
        today = timezone.localdate()
        month_i = (day.year - today.year) * 12 + (day.month - today.month)
        self.assertIn(
            f'class="pl-day-events pl-day-events--cols" data-day="{iso}" data-count="2" style="--i: {month_i}"',
            html,
        )
        single = timezone.localtime(self.event.date_debut).date().isoformat()
        self.assertIn(
            f'class="pl-day-events" data-day="{single}" data-count="1"',
            html,
        )
        self.assertNotIn(
            f'class="pl-day-events pl-day-events--cols" data-day="{single}"',
            html,
        )

    def test_calendar_shows_chat_link_with_unread(self):
        room = ChatRoom.objects.get(event=self.event)
        post_message(room=room, author=self.staff, body="Coucou orchestre")
        post_message(room=room, author=self.staff, body="Rappel pupitre")

        links = calendar_chat_links_for_user([self.event], self.musician)
        self.assertEqual(links[self.event.pk]["room_id"], room.pk)
        # Tip setlist répé (système) + 2 messages staff.
        self.assertEqual(links[self.event.pk]["unread"], 3)

        self.client.login(username="musi", password="pass12345")
        year = timezone.localtime(self.event.date_debut).year
        r = self.client.get(reverse("planning:dashboard"), {"year": year})
        self.assertEqual(r.status_code, 200)
        # Répé : panneau détail — présence, aperçu salon, proposer un morceau.
        self.assertContains(r, reverse("chat:room", args=[room.pk]))
        self.assertContains(r, 'aria-label="3 non lus"')
        self.assertContains(r, "Ma présence")
        self.assertContains(r, "Proposer un morceau")
        self.assertContains(r, "Rappel pupitre")
        self.assertNotContains(r, f"Salon « {self.event.titre} »")

        detail = self.client.get(reverse("planning:event_detail", args=[self.event.pk]))
        # Répétition : détail planning redirige vers l’app répétitions.
        if detail.status_code == 302:
            detail = self.client.get(detail["Location"])
        self.assertEqual(detail.status_code, 200)
        # Fiche répé : CTA « Proposer un morceau » (pas de bouton Salon redondant).
        self.assertContains(detail, "Proposer un morceau")
        self.assertContains(detail, reverse("chat:room", args=[room.pk]))
        self.assertContains(detail, 'aria-label="3 non lus"')
        self.assertNotContains(detail, f"Salon « {self.event.titre} »")

    def test_calendar_shows_chat_link_for_staff(self):
        room = ChatRoom.objects.get(event=self.event)
        # Staff seedé dans le salon à la création.
        self.assertTrue(
            room.memberships.filter(user=self.staff, left_at__isnull=True).exists()
        )
        links = calendar_chat_links_for_user([self.event], self.staff)
        self.assertEqual(links[self.event.pk]["room_id"], room.pk)

        self.client.login(username="staff1", password="pass12345")
        year = timezone.localtime(self.event.date_debut).year
        r = self.client.get(reverse("planning:dashboard"), {"year": year})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, reverse("chat:room", args=[room.pk]))
        self.assertNotContains(r, f"Salon « {self.event.titre} »")


class InvitePosteChoiceTests(PlanningBaseTestCase):
    def test_invite_single_poste_auto_resolves(self):
        self.participation.delete()
        from planning.services import invite_musician_to_event

        part, created = invite_musician_to_event(
            self.event, self.musician, send_notification=False
        )
        self.assertTrue(created)
        self.assertEqual(part.poste, MusicianProfile.Poste.TROMPETTE_1)
        self.assertEqual(part.role_kind, EventParticipation.RoleKind.TITULAIRE)

    def test_invite_dual_poste_defaults_to_titulaire(self):
        dual = User.objects.create_user(
            username="dual1",
            password="pass12345",
            is_musician=True,
            first_name="Thierry",
            last_name="Chabot",
        )
        profile = dual.musician_profile
        profile.poste_titulaire = MusicianProfile.Poste.BARYTON
        profile.poste_remplacant = MusicianProfile.Poste.ALTO_1
        profile.save()
        from planning.services import invite_musician_to_event, resolve_invite_slot

        part, created = invite_musician_to_event(
            self.event, dual, send_notification=False
        )
        self.assertTrue(created)
        self.assertEqual(part.poste, MusicianProfile.Poste.BARYTON)
        self.assertEqual(part.role_kind, EventParticipation.RoleKind.TITULAIRE)

        poste, role = resolve_invite_slot(dual, MusicianProfile.Poste.ALTO_1)
        self.assertEqual(poste, MusicianProfile.Poste.ALTO_1)
        self.assertEqual(role, EventParticipation.RoleKind.REMPLACANT)

        event2 = Event.objects.create(
            titre="Autre",
            type=self.event_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=14),
            statut=Event.Statut.CONFIRME,
            public=False,
        )
        part3, created3 = invite_musician_to_event(
            event2,
            dual,
            poste=MusicianProfile.Poste.ALTO_1,
            send_notification=False,
        )
        self.assertTrue(created3)
        self.assertEqual(part3.poste, MusicianProfile.Poste.ALTO_1)
        self.assertEqual(part3.role_kind, EventParticipation.RoleKind.REMPLACANT)
        self.assertEqual(part3.poste_label, "1er alto (remp.)")
        self.assertEqual(part3.section_for_roster().code, "sax-alto")

    def test_invite_endpoint_with_slot(self):
        dual = User.objects.create_user(
            username="dual2",
            password="pass12345",
            is_musician=True,
            first_name="Jean",
            last_name="Dupont",
        )
        profile = dual.musician_profile
        profile.poste_titulaire = MusicianProfile.Poste.BARYTON
        profile.poste_remplacant = MusicianProfile.Poste.ALTO_1
        profile.save()
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:invite_musician", args=[self.event.pk]),
            {"invite_slot": f"{dual.pk}:{MusicianProfile.Poste.BARYTON}"},
        )
        self.assertEqual(r.status_code, 302)
        part = EventParticipation.objects.get(event=self.event, user=dual)
        self.assertEqual(part.poste, MusicianProfile.Poste.BARYTON)
        self.assertEqual(part.role_kind, EventParticipation.RoleKind.TITULAIRE)

    def test_roster_lists_separate_slots(self):
        dual = User.objects.create_user(
            username="dual3",
            password="pass12345",
            is_musician=True,
            first_name="Marie",
            last_name="Martin",
        )
        profile = dual.musician_profile
        profile.poste_titulaire = MusicianProfile.Poste.BARYTON
        profile.poste_remplacant = MusicianProfile.Poste.ALTO_1
        profile.save()
        self.client.login(username="staff1", password="pass12345")
        r = self.client.get(reverse("planning:event_roster", args=[self.event.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Marie Martin")
        self.assertContains(r, "Choisir un musicien")
        self.assertContains(r, "Titulaire par défaut")

    def test_invite_multiple_remplacant_slots(self):
        multi = User.objects.create_user(
            username="multi1",
            password="pass12345",
            is_musician=True,
            first_name="Sam",
            last_name="Multi",
        )
        profile = multi.musician_profile
        profile.poste_titulaire = MusicianProfile.Poste.BARYTON
        profile.set_postes_remplacant(
            [
                MusicianProfile.Poste.ALTO_1,
                MusicianProfile.Poste.TENOR_1,
                MusicianProfile.Poste.ALTO_2,
            ]
        )
        profile.save()
        slots = invite_slots_for_profile(profile)
        self.assertEqual(len(slots), 4)
        self.assertEqual(
            [s["poste"] for s in slots],
            [
                MusicianProfile.Poste.BARYTON,
                MusicianProfile.Poste.ALTO_1,
                MusicianProfile.Poste.TENOR_1,
                MusicianProfile.Poste.ALTO_2,
            ],
        )
        self.client.login(username="staff1", password="pass12345")
        r = self.client.get(reverse("planning:event_roster", args=[self.event.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Sam Multi")
        # Données JSON du formulaire (échappement unicode possible)
        self.assertContains(r, '"default_poste": "baryton"')
        self.assertContains(r, '"poste": "alto_1"')
        self.assertContains(r, '"poste": "tenor_1"')
        self.assertContains(r, '"poste": "alto_2"')
        self.assertContains(r, "Titulaire par défaut")


class RosterStageLayoutTests(PlanningBaseTestCase):
    def test_roster_by_stage_order_and_empty_chairs(self):
        stage = roster_by_stage([self.participation])
        self.assertEqual(len(stage["rows"]), 4)
        row1 = [c["poste"] for c in stage["rows"][0]]
        row2 = [c["poste"] for c in stage["rows"][1]]
        row3 = [c["poste"] for c in stage["rows"][2]]
        row4 = [c["poste"] for c in stage["rows"][3]]
        self.assertEqual(
            row1,
            [
                MusicianProfile.Poste.BARYTON,
                MusicianProfile.Poste.ALTO_2,
                MusicianProfile.Poste.ALTO_1,
                MusicianProfile.Poste.TENOR_1,
                MusicianProfile.Poste.TENOR_2,
            ],
        )
        self.assertEqual(
            row2,
            [
                MusicianProfile.Poste.TROMPETTE_4,
                MusicianProfile.Poste.TROMPETTE_3,
                MusicianProfile.Poste.TROMPETTE_1,
                MusicianProfile.Poste.TROMPETTE_2,
                MusicianProfile.Poste.CLARINETTE,
            ],
        )
        self.assertEqual(
            row3,
            [
                MusicianProfile.Poste.TROMBONE_4,
                MusicianProfile.Poste.TROMBONE_3,
                MusicianProfile.Poste.TROMBONE_1,
                MusicianProfile.Poste.TROMBONE_2,
            ],
        )
        self.assertEqual(
            row4,
            [
                MusicianProfile.Poste.CHANT,
                MusicianProfile.Poste.GUITARE,
                MusicianProfile.Poste.BATTERIE,
                MusicianProfile.Poste.BASSE,
                MusicianProfile.Poste.PIANO,
            ],
        )
        tp1 = next(
            c
            for c in stage["rows"][1]
            if c["poste"] == MusicianProfile.Poste.TROMPETTE_1
        )
        self.assertEqual(tp1["parts"], [self.participation])
        empty = next(
            c
            for c in stage["rows"][0]
            if c["poste"] == MusicianProfile.Poste.BARYTON
        )
        self.assertEqual(empty["parts"], [])
        self.assertEqual(stage["extras"], [])
        self.assertEqual(stage["unassigned"], [])

    def test_roster_extras_and_unassigned(self):
        perc = User.objects.create_user(
            username="perc1",
            password="pass12345",
            is_musician=True,
            first_name="Pat",
            last_name="Percu",
        )
        bare = User.objects.create_user(
            username="bare1",
            password="pass12345",
            is_musician=True,
            first_name="Bob",
            last_name="Sansposte",
        )
        part_perc = EventParticipation.objects.create(
            event=self.event,
            user=perc,
            status=self.statuses["confirmed"],
            poste=MusicianProfile.Poste.PERCUSSION,
            role_kind=EventParticipation.RoleKind.TITULAIRE,
        )
        part_bare = EventParticipation.objects.create(
            event=self.event,
            user=bare,
            status=self.statuses["invited"],
            poste="",
            role_kind="",
        )
        stage = roster_by_stage([self.participation, part_perc, part_bare])
        self.assertEqual(len(stage["extras"]), 1)
        self.assertEqual(stage["extras"][0]["poste"], MusicianProfile.Poste.PERCUSSION)
        self.assertEqual(stage["extras"][0]["parts"], [part_perc])
        self.assertEqual(stage["unassigned"], [part_bare])

    def test_roster_page_stage_status_classes_and_remplacant(self):
        set_participation_response(self.participation, "yes")
        remp = User.objects.create_user(
            username="remp_stage",
            password="pass12345",
            is_musician=True,
            first_name="Remy",
            last_name="Stage",
        )
        maybe_u = User.objects.create_user(
            username="maybe_stage",
            password="pass12345",
            is_musician=True,
            first_name="Maya",
            last_name="Maybe",
        )
        no_u = User.objects.create_user(
            username="no_stage",
            password="pass12345",
            is_musician=True,
            first_name="Ned",
            last_name="No",
        )
        EventParticipation.objects.create(
            event=self.event,
            user=remp,
            status=self.statuses["confirmed"],
            poste=MusicianProfile.Poste.TROMPETTE_2,
            role_kind=EventParticipation.RoleKind.REMPLACANT,
        )
        EventParticipation.objects.create(
            event=self.event,
            user=maybe_u,
            status=self.statuses["maybe"],
            poste=MusicianProfile.Poste.TROMPETTE_3,
            role_kind=EventParticipation.RoleKind.TITULAIRE,
        )
        EventParticipation.objects.create(
            event=self.event,
            user=no_u,
            status=self.statuses["declined"],
            poste=MusicianProfile.Poste.TROMPETTE_4,
            role_kind=EventParticipation.RoleKind.TITULAIRE,
        )
        self.client.login(username="staff1", password="pass12345")
        r = self.client.get(reverse("planning:event_roster", args=[self.event.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'class="pl-stage"')
        self.assertContains(r, 'data-poste="trompette_1"')
        self.assertContains(r, 'data-poste="baryton"')
        self.assertContains(r, "pl-stage__person--confirmed")
        self.assertContains(r, "pl-stage__person--maybe")
        self.assertContains(r, "pl-stage__person--declined")
        # Empty chairs keep the same red cell size as non-confirmed seats
        self.assertContains(r, "pl-stage__person--vacant")
        self.assertContains(r, "remplaçant")
        self.assertContains(r, "Ada Lovelace")
        self.assertContains(r, "Remy Stage")
        # Status color carries meaning — no Confirmé badge as primary signal
        self.assertNotContains(r, 'class="pl-badge pl-badge--success"')

    def test_remplacants_for_poste_filters_taken(self):
        eligible = remplacants_for_poste(
            MusicianProfile.Poste.TROMPETTE_2,
            taken_user_ids=set(),
        )
        self.assertTrue(any(e["user_id"] == self.sub.pk for e in eligible))
        self.assertEqual(
            next(e["invite_slot"] for e in eligible if e["user_id"] == self.sub.pk),
            f"{self.sub.pk}:trompette_2",
        )
        blocked = remplacants_for_poste(
            MusicianProfile.Poste.TROMPETTE_2,
            taken_user_ids={self.sub.pk},
        )
        self.assertFalse(any(e["user_id"] == self.sub.pk for e in blocked))

    def test_attach_roster_substitutes_on_open_chairs(self):
        stage = roster_by_stage([self.participation])
        attach_roster_substitutes(stage, taken_user_ids={self.musician.pk})
        tp1 = next(
            c
            for c in stage["rows"][1]
            if c["poste"] == MusicianProfile.Poste.TROMPETTE_1
        )
        tp2 = next(
            c
            for c in stage["rows"][1]
            if c["poste"] == MusicianProfile.Poste.TROMPETTE_2
        )
        # Invited (not confirmed) still needs a substitute proposal
        self.assertTrue(tp1["needs_substitute"])
        self.assertTrue(tp2["needs_substitute"])
        self.assertTrue(any(e["user_id"] == self.sub.pk for e in tp2["eligible"]))
        set_participation_response(self.participation, "yes")
        stage2 = roster_by_stage([self.participation])
        attach_roster_substitutes(stage2, taken_user_ids={self.musician.pk})
        tp1b = next(
            c
            for c in stage2["rows"][1]
            if c["poste"] == MusicianProfile.Poste.TROMPETTE_1
        )
        self.assertFalse(tp1b["needs_substitute"])
        self.assertEqual(tp1b["eligible"], [])

    def test_roster_page_shows_poste_substitute_invite(self):
        self.client.login(username="staff1", password="pass12345")
        r = self.client.get(reverse("planning:event_roster", args=[self.event.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "data-roster-invite-locks")
        self.assertContains(r, 'class="pl-stage__invite"')
        self.assertContains(r, f"{self.sub.pk}:trompette_2")
        self.assertContains(r, 'class="pl-form__actions pl-form__actions--inline"')
        self.assertContains(r, "invite-musician-form--inline")
        self.assertContains(r, "pl-form__row--gear")

    def test_invite_remplacant_from_roster_poste_cell(self):
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:invite_musician", args=[self.event.pk]),
            {"invite_slot": f"{self.sub.pk}:trompette_2"},
        )
        self.assertEqual(r.status_code, 302)
        part = EventParticipation.objects.get(event=self.event, user=self.sub)
        self.assertEqual(part.poste, MusicianProfile.Poste.TROMPETTE_2)
        self.assertEqual(part.role_kind, EventParticipation.RoleKind.REMPLACANT)


class EventPhotosRequestTests(TestCase):
    def setUp(self):
        self.venue = Venue.objects.create(nom="Salle", ville="Yonne")
        self.concert_type = EventType.objects.create(nom="Concert")
        self.member = User.objects.create_user(
            username="mem1",
            password="pass12345",
            email="mem1@example.com",
            is_musician=True,
        )
        self.adherent = User.objects.create_user(
            username="adh1",
            password="pass12345",
            email="adh1@example.com",
            is_association_member=True,
        )

    def test_send_event_photos_requests_marks_and_notifies(self):
        from unittest.mock import patch

        from planning.services import send_event_photos_requests

        event = Event.objects.create(
            titre="Bal photos",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.now() - timedelta(days=7),
            statut=Event.Statut.CONFIRME,
        )
        with patch("planning.services.invites.notify_users", return_value=2) as mocked:
            sent = send_event_photos_requests(
                [event], [self.member, self.adherent]
            )
        self.assertEqual(sent, 2)
        event.refresh_from_db()
        self.assertIsNotNone(event.photos_request_sent_at)
        mocked.assert_called_once()
        kwargs = mocked.call_args.kwargs
        self.assertIn(f"event={event.pk}", kwargs["url"])
        self.assertIn("Photos", kwargs["title"])

    def test_command_picks_events_from_seven_days_ago(self):
        from io import StringIO

        from django.core.management import call_command

        target = timezone.now() - timedelta(days=7)
        due = Event.objects.create(
            titre="Concert J+7",
            type=self.concert_type,
            venue=self.venue,
            date_debut=target,
            statut=Event.Statut.CONFIRME,
        )
        Event.objects.create(
            titre="Trop récent",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.now() - timedelta(days=2),
            statut=Event.Statut.CONFIRME,
        )
        out = StringIO()
        call_command("request_event_photos", "--dry-run", stdout=out)
        text = out.getvalue()
        self.assertIn("Concert J+7", text)
        self.assertNotIn("Trop récent", text)
        due.refresh_from_db()
        self.assertIsNone(due.photos_request_sent_at)

    def test_media_submit_prefills_event(self):
        from core.media_events import ensure_evenement_media_for_event

        event = Event.objects.create(
            titre="Soirée jazz",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.now() - timedelta(days=7),
            statut=Event.Statut.CONFIRME,
        )
        media_ev = ensure_evenement_media_for_event(event)
        r = self.client.get(reverse("proposer_media"), {"event": event.pk})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Soirée jazz")
        self.assertContains(r, f'value="{media_ev.pk}"')
        self.assertContains(r, 'name="event"')

    def test_media_submit_defaults_to_latest_started_concert(self):
        from datetime import datetime, time

        from core.models import EvenementMedia
        from events.models import EventType

        festival = EventType.objects.create(nom="Festival", is_rehearsal=False)
        yesterday = timezone.make_aware(
            datetime.combine(timezone.localdate() - timedelta(days=1), time(18, 30))
        )
        today = timezone.make_aware(
            datetime.combine(timezone.localdate(), time(20, 0))
        )
        future = timezone.make_aware(
            datetime.combine(timezone.localdate() + timedelta(days=30), time(20, 0))
        )
        older = Event.objects.create(
            titre="Concert d’hier",
            type=self.concert_type,
            venue=self.venue,
            date_debut=yesterday,
            statut=Event.Statut.CONFIRME,
        )
        Event.objects.create(
            titre="Festival demain",
            type=festival,
            venue=self.venue,
            date_debut=yesterday,
            statut=Event.Statut.CONFIRME,
        )
        Event.objects.create(
            titre="Concert futur",
            type=self.concert_type,
            venue=self.venue,
            date_debut=future,
            statut=Event.Statut.CONFIRME,
        )

        # Sans concert aujourd’hui → défaut = hier.
        r = self.client.get(reverse("proposer_media"))
        self.assertEqual(r.status_code, 200)
        media_old = EvenementMedia.objects.get(nom="Concert d’hier")
        self.assertEqual(r.context["planning_event"], older)
        self.assertEqual(r.context["prefilled_media_event"], media_old)
        self.assertContains(r, f'value="{media_old.pk}" selected')
        self.assertNotContains(r, "Festival demain")

        # Concert du jour → prend le relais.
        newer = Event.objects.create(
            titre="Concert du jour",
            type=self.concert_type,
            venue=self.venue,
            date_debut=today,
            statut=Event.Statut.CONFIRME,
        )
        r2 = self.client.get(reverse("proposer_media"))
        media_new = EvenementMedia.objects.get(nom="Concert du jour")
        self.assertEqual(r2.context["planning_event"], newer)
        self.assertEqual(r2.context["prefilled_media_event"], media_new)
        self.assertContains(r2, f'value="{media_new.pk}" selected')


class EventMorningReminderTests(TestCase):
    def setUp(self):
        from planning.services import ensure_participation_statuses
        from planning.services.roadmap import get_or_create_roadmap

        planning_services._constants._STATUS_CACHE = None
        self.statuses = ensure_participation_statuses(force=True)
        self.venue = Venue.objects.create(
            nom="Le Stella",
            adresse="10 Bd du Souvenir",
            ville="Les Sables",
            latitude=46.5,
            longitude=-1.78,
        )
        self.concert_type = EventType.objects.create(nom="Concert")
        self.rehearsal_type = EventType.objects.create(
            nom="Répétition", is_rehearsal=True
        )
        self.musician = User.objects.create_user(
            username="morn1",
            password="pass12345",
            email="morn1@example.com",
            is_musician=True,
            first_name="Ada",
            last_name="Lovelace",
        )
        self.other = User.objects.create_user(
            username="morn2",
            password="pass12345",
            is_musician=True,
        )
        start = timezone.make_aware(
            datetime.combine(timezone.localdate(), time(18, 30))
        )
        self.concert = Event.objects.create(
            titre="Groove Test",
            type=self.concert_type,
            venue=self.venue,
            date_debut=start,
            statut=Event.Statut.CONFIRME,
        )
        get_or_create_roadmap(self.concert)
        roadmap = self.concert.roadmap
        roadmap.arrival_start = time(15, 30)
        roadmap.arrival_end = time(16, 15)
        roadmap.save(update_fields=["arrival_start", "arrival_end", "updated_at"])
        from repertoire.models import Setlist

        Setlist.objects.create(
            title="Programme test",
            event=self.concert,
            is_active=True,
        )
        EventParticipation.objects.create(
            event=self.concert,
            user=self.musician,
            status=self.statuses["confirmed"],
            poste=MusicianProfile.Poste.TROMPETTE_1,
            role_kind=EventParticipation.RoleKind.TITULAIRE,
        )
        EventParticipation.objects.create(
            event=self.concert,
            user=self.other,
            status=self.statuses["declined"],
            poste=MusicianProfile.Poste.TROMPETTE_2,
            role_kind=EventParticipation.RoleKind.TITULAIRE,
        )

    @patch(
        "planning.services.morning_reminders.forecast_for_event",
        return_value={
            "temp_c": 18,
            "label": "Peu nuageux",
            "at_hour": "18h",
            "precip_prob": 10,
            "unreliable": False,
        },
    )
    @patch("planning.services.morning_reminders.notify_users", return_value=1)
    def test_send_morning_reminder_to_presents(self, mock_notify, _wx):
        from planning.services import send_event_morning_reminders

        sent = send_event_morning_reminders([self.concert])
        self.assertEqual(sent, 1)
        self.concert.refresh_from_db()
        self.assertIsNotNone(self.concert.morning_reminder_sent_at)
        mock_notify.assert_called_once()
        kwargs = mock_notify.call_args.kwargs
        users = list(mock_notify.call_args.args[0])
        self.assertEqual([u.pk for u in users], [self.musician.pk])
        self.assertIn("grand jour", kwargs["title"].lower())
        self.assertIn("🎺", kwargs["title"])
        self.assertIn("entre 15h30 et 16h15", kwargs["body"])
        self.assertIn("++entre 15h30 et 16h15++", kwargs["body"])
        self.assertNotIn("rendez-vous vers 18h30", kwargs["body"])
        self.assertIn("Le Stella", kwargs["body"])
        self.assertIn("📍 **Le Stella**", kwargs["body"])
        self.assertIn("10 Bd du Souvenir", kwargs["body"])
        self.assertNotIn("📍 **Lieu**", kwargs["body"])
        self.assertIn("18 °C", kwargs["body"])
        self.assertIn("/feuille-de-route/", kwargs["url"])
        self.assertIn("Feuille de route", kwargs["body"])
        self.assertIn("[Feuille de route](", kwargs["body"])
        self.assertIn("[Setlist « Programme test »](", kwargs["body"])
        self.assertIn("#setlist", kwargs["body"])
        self.assertIn("Programme test", kwargs["body"])
        self.assertIn("**«", kwargs["body"])
        self.assertIn("### ✅", kwargs["body"])
        # Pas d’URL collée en clair après un libellé « : https://… ».
        self.assertNotIn("Feuille de route : http", kwargs["body"])
        self.assertNotIn("Setlist « Programme test » : http", kwargs["body"])
        self.assertTrue(kwargs["force_immediate"])
        from chat.models import ChatMessage, ChatRoom

        room = ChatRoom.objects.get(event=self.concert)
        sys_msgs = ChatMessage.objects.filter(
            room=room, kind=ChatMessage.Kind.SYSTEM
        )
        self.assertEqual(sys_msgs.count(), 1)
        chat_body = sys_msgs.first().body
        self.assertIn("grand jour", chat_body.lower())
        self.assertTrue(
            chat_body.startswith("## ") and "grand jour" in chat_body.lower()
        )
        self.assertIn("entre 15h30 et 16h15", chat_body)

    @patch("planning.services.morning_reminders.notify_users", return_value=1)
    def test_only_user_does_not_mark_by_default_via_command(self, mock_notify):
        from io import StringIO

        from django.core.management import call_command

        out = StringIO()
        call_command(
            "remind_event_morning",
            f"--force-event={self.concert.pk}",
            f"--only-user={self.musician.username}",
            stdout=out,
        )
        self.concert.refresh_from_db()
        self.assertIsNone(self.concert.morning_reminder_sent_at)
        self.assertIn("non marqué", out.getvalue())
        mock_notify.assert_called_once()

    def test_events_due_skips_rehearsal_and_already_sent(self):
        from planning.services import events_due_for_morning_reminder

        Event.objects.create(
            titre="Répète du jour",
            type=self.rehearsal_type,
            venue=self.venue,
            date_debut=self.concert.date_debut,
            statut=Event.Statut.CONFIRME,
        )
        due = events_due_for_morning_reminder()
        self.assertEqual([e.pk for e in due], [self.concert.pk])
        self.concert.morning_reminder_sent_at = timezone.now()
        self.concert.save(update_fields=["morning_reminder_sent_at"])
        self.assertEqual(events_due_for_morning_reminder(), [])

    @patch("planning.services.morning_reminders.notify_users", return_value=1)
    def test_past_event_is_not_reminded(self, mock_notify):
        from planning.services import send_event_morning_reminders

        self.concert.date_debut = timezone.now() - timedelta(days=11)
        self.concert.save(update_fields=["date_debut"])
        sent = send_event_morning_reminders([self.concert])
        self.assertEqual(sent, 0)
        mock_notify.assert_not_called()
        self.concert.refresh_from_db()
        self.assertIsNone(self.concert.morning_reminder_sent_at)


class MaybeRemindTests(PlanningBaseTestCase):
    @patch("planning.services.rsvp.notify_users", return_value=1)
    def test_send_due_maybe_reminds(self, mock_notify):
        from planning.services import send_due_maybe_reminds

        set_participation_response(
            self.participation, "maybe", maybe_remind_weekly=True
        )
        self.participation.maybe_remind_at = timezone.localdate()
        self.participation.save(update_fields=["maybe_remind_at"])

        treated, sent = send_due_maybe_reminds()
        self.assertEqual(treated, 1)
        self.assertEqual(sent, 1)
        mock_notify.assert_called_once()
        self.assertIn("Relance disponibilité", mock_notify.call_args.kwargs["title"])
        self.participation.refresh_from_db()
        self.assertIsNotNone(self.participation.maybe_last_reminded_at)
        self.assertEqual(
            self.participation.maybe_remind_at,
            timezone.localdate() + timedelta(days=7),
        )

    @patch("planning.services.rsvp.notify_users", return_value=1)
    def test_command_dry_run(self, mock_notify):
        from io import StringIO

        from django.core.management import call_command

        set_participation_response(
            self.participation, "maybe", maybe_remind_weekly=True
        )
        self.participation.maybe_remind_at = timezone.localdate()
        self.participation.save(update_fields=["maybe_remind_at"])
        out = StringIO()
        call_command("remind_maybe_participations", "--dry-run", stdout=out)
        self.assertIn("1 participation", out.getvalue())
        mock_notify.assert_not_called()
        self.participation.refresh_from_db()
        self.assertIsNone(self.participation.maybe_last_reminded_at)

    def test_event_detail_shows_poste_and_date(self):
        concert_type = EventType.objects.create(nom="Concert")
        self.event.type = concert_type
        self.event.save(update_fields=["type"])
        self.client.login(username="musi", password="pass12345")
        self.participation.poste = MusicianProfile.Poste.TROMPETTE_1
        self.participation.role_kind = EventParticipation.RoleKind.TITULAIRE
        self.participation.save(update_fields=["poste", "role_kind"])
        r = self.client.get(
            reverse("planning:event_detail", args=[self.event.pk])
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Votre poste")
        self.assertContains(r, "1er trompette")

    def test_event_detail_salon_shows_unread_count(self):
        from chat.services import ensure_event_room, post_message

        concert_type = EventType.objects.create(nom="Concert salon")
        concert = Event.objects.create(
            titre="Groove Unread",
            type=concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=2),
            statut=Event.Statut.CONFIRME,
            public=False,
        )
        from planning.services import invite_musician_to_event

        invite_musician_to_event(concert, self.musician, send_notification=False)
        room = ensure_event_room(concert)
        post_message(room=room, author=self.staff, body="Info salon")
        post_message(room=room, author=self.staff, body="Deuxième")

        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:event_detail", args=[concert.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, f"Salon « {concert.titre} »")
        self.assertContains(r, 'aria-label="2 non lus"')
        self.assertContains(r, "non lus")
        self.assertContains(r, reverse("chat:room", args=[room.pk]))

    def test_event_setlist_shows_titles_and_order_only(self):
        from repertoire.models import Piece, Setlist, SetlistItem

        concert_type = EventType.objects.create(nom="Concert setlist")
        concert = Event.objects.create(
            titre="Bal setlist",
            type=concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=14),
            statut=Event.Statut.CONFIRME,
            public=True,
        )
        from planning.services import invite_musician_to_event

        invite_musician_to_event(concert, self.musician, send_notification=False)

        a = Piece.objects.create(title="Take the A Train", is_published=True)
        b = Piece.objects.create(title="Satin Doll", is_published=True)
        sl = Setlist.objects.create(title="Programme", event=concert, is_active=True)
        SetlistItem.objects.create(
            setlist=sl, piece=a, position=1, note="note-interne-setlist-xyz"
        )
        SetlistItem.objects.create(setlist=sl, piece=b, position=2)

        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:event_detail", args=[concert.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Take the A Train")
        self.assertContains(r, "Satin Doll")
        self.assertContains(r, reverse("repertoire:detail", args=[a.slug]))
        self.assertNotContains(r, 'name="poste_tit"')
        self.assertNotContains(r, 'name="poste_remp"')
        self.assertNotContains(r, "note-interne-setlist-xyz")
        self.assertNotContains(r, "part_pdf")
        self.assertContains(r, "Livret PDF")
        self.assertContains(r, reverse("repertoire:setlist_poste_pdf", args=[sl.pk]))

    def test_event_setlist_highlights_first_time_pieces(self):
        from repertoire.models import Piece, Setlist, SetlistItem

        concert_type = EventType.objects.create(nom="Concert première fois")
        past = Event.objects.create(
            titre="Concert passé",
            type=concert_type,
            venue=self.venue,
            date_debut=timezone.now() - timedelta(days=40),
            statut=Event.Statut.CONFIRME,
            public=False,
        )
        concert = Event.objects.create(
            titre="Concert neuf",
            type=concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=12),
            statut=Event.Statut.CONFIRME,
            public=False,
        )
        from planning.services import invite_musician_to_event

        invite_musician_to_event(concert, self.musician, send_notification=False)
        known = Piece.objects.create(title="Satin Doll", is_published=True)
        fresh = Piece.objects.create(title="Morceau Inédit", is_published=True)
        old = Setlist.objects.create(title="Ancien programme", event=past, is_active=True)
        SetlistItem.objects.create(setlist=old, piece=known, position=1)
        sl = Setlist.objects.create(title="Programme neuf", event=concert, is_active=True)
        SetlistItem.objects.create(setlist=sl, piece=known, position=1)
        SetlistItem.objects.create(setlist=sl, piece=fresh, position=2)

        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:event_detail", args=[concert.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "1 première")
        body = r.content.decode()
        known_at = body.find("Satin Doll")
        fresh_at = body.find("Morceau Inédit")
        badge_at = body.find('aria-label="Première fois dans une setlist"')
        self.assertLess(known_at, fresh_at)
        self.assertLess(fresh_at, badge_at)
        self.assertEqual(body.count('aria-label="Première fois dans une setlist"'), 1)
        self.assertIn("pl-setlist__item--premiere", body)
        self.assertEqual(r.context["first_time_piece_ids"], {fresh.pk})

    def test_event_setlist_pdf_preview_stays_on_page(self):
        import tempfile

        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings

        from repertoire.models import Part, PartPoste, Piece, Setlist, SetlistItem

        media = tempfile.mkdtemp()
        with override_settings(MEDIA_ROOT=media):
            concert_type = EventType.objects.create(nom="Concert pdf setlist")
            concert = Event.objects.create(
                titre="Bal pdf",
                type=concert_type,
                venue=self.venue,
                date_debut=timezone.now() + timedelta(days=9),
                statut=Event.Statut.CONFIRME,
                public=False,
            )
            from planning.services import invite_musician_to_event

            invite_musician_to_event(concert, self.musician, send_notification=False)
            piece = Piece.objects.create(title="In a Mellotone", is_published=True)
            hidden = Piece.objects.create(title="Secret Chart", is_published=False)
            trumpet = Part.objects.create(
                piece=piece,
                poste=PartPoste.TROMPETTE_1,
                file=SimpleUploadedFile(
                    "tp.pdf", b"%PDF-1.4\n%", content_type="application/pdf"
                ),
            )
            bass = Part.objects.create(
                piece=piece,
                poste=PartPoste.BASSE,
                file=SimpleUploadedFile(
                    "bs.pdf", b"%PDF-1.4\n%", content_type="application/pdf"
                ),
            )
            secret = Part.objects.create(
                piece=hidden,
                poste=PartPoste.TROMPETTE_1,
                file=SimpleUploadedFile(
                    "sec.pdf", b"%PDF-1.4\n%", content_type="application/pdf"
                ),
            )
            sl = Setlist.objects.create(title="Programme pdf", event=concert, is_active=True)
            SetlistItem.objects.create(setlist=sl, piece=piece, position=1)
            SetlistItem.objects.create(setlist=sl, piece=hidden, position=2)

            self.client.login(username="musi", password="pass12345")
            r = self.client.get(reverse("planning:event_detail", args=[concert.pk]))
            self.assertEqual(r.status_code, 200)
            body = r.content.decode()
            self.assertIn("Aperçu PDF — In a Mellotone", body)
            self.assertIn("Retour à la setlist", body)
            self.assertIn(reverse("repertoire:part_pdf", args=[trumpet.pk]) + "?inline=1", body)
            self.assertIn(reverse("repertoire:part_pdf", args=[bass.pk]), body)
            self.assertIn(f'"defaultId": {trumpet.pk}', body.replace("&quot;", '"'))
            self.assertNotIn(reverse("repertoire:part_pdf", args=[secret.pk]), body)
            self.assertIn("<button", body[body.find("data-setlist-pdf") - 180 : body.find("data-setlist-pdf")])
            self.assertNotIn(
                'target="_blank"',
                body[body.find("data-setlist-pdf") - 220 : body.find("data-setlist-pdf") + 80],
            )

            self.client.login(username="staff1", password="pass12345")
            staff = self.client.get(reverse("planning:event_detail", args=[concert.pk]))
            self.assertEqual(staff.status_code, 200)
            self.assertContains(
                staff, reverse("repertoire:part_pdf", args=[secret.pk]) + "?inline=1"
            )


class ActionNotifyVisibilityTests(PlanningBaseTestCase):
    """Titres / corps des notifs sondage et événement confirmé."""

    @patch("planning.services.polls.notify_users", return_value=1)
    def test_availability_poll_notify_is_action_labelled(self, mock_notify):
        from planning.models import DateOption
        from planning.services.polls import notify_availability_poll

        proposal = DateProposal.objects.create(
            title="Dispo bal",
            status=DateProposal.Status.OPEN,
            linked_event=self.event,
            created_by=self.staff,
        )
        DateOption.objects.create(
            proposal=proposal,
            starts_at=timezone.now() + timedelta(days=10),
        )
        notify_availability_poll(proposal)
        self.assertTrue(mock_notify.called)
        kwargs = mock_notify.call_args.kwargs
        self.assertIn("À répondre", kwargs["title"])
        self.assertIn("Sondage", kwargs["title"])
        self.assertIn("Dispo bal", kwargs["body"])
        self.assertTrue(kwargs["requires_response"])

    @patch("planning.services.invites.notify_users", return_value=1)
    def test_confirmed_event_invite_is_action_labelled(self, mock_notify):
        from planning.services.invites import notify_event_invite

        concert_type = EventType.objects.create(nom="Concert")
        event = Event.objects.create(
            titre="Bal d’automne",
            type=concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=14),
            statut=Event.Statut.CONFIRME,
        )
        notify_event_invite(event, [self.musician])
        kwargs = mock_notify.call_args.kwargs
        self.assertIn("À répondre", kwargs["title"])
        self.assertIn("Événement confirmé", kwargs["title"])
        self.assertIn("Bal d’automne", kwargs["body"])
        self.assertIn("confirmé", kwargs["body"].lower())
        self.assertTrue(kwargs["requires_response"])

    @patch("planning.services.invites.notify_users", return_value=1)
    def test_tentative_event_invite_mentions_unconfirmed(self, mock_notify):
        from planning.services.invites import notify_event_invite

        concert_type = EventType.objects.create(nom="Concert 2")
        event = Event.objects.create(
            titre="Date flottante",
            type=concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=21),
            statut=Event.Statut.TENTATIVE,
        )
        notify_event_invite(event, [self.musician])
        kwargs = mock_notify.call_args.kwargs
        self.assertIn("Invitation", kwargs["title"])
        self.assertIn("à confirmer", kwargs["body"])


class PollDeadlineRemindTests(PlanningBaseTestCase):
    def _open_poll(self, *, deadline, title="Sondage J-7"):
        from planning.models import DateOption
        from planning.services import launch_availability_poll

        proposal = DateProposal.objects.create(
            title=title,
            status=DateProposal.Status.DRAFT,
            linked_event=self.event,
            created_by=self.staff,
            deadline=deadline,
        )
        DateOption.objects.create(
            proposal=proposal,
            starts_at=timezone.now() + timedelta(days=20),
            label="Option A",
        )
        launch_availability_poll(proposal, launched_by=self.staff)
        proposal.refresh_from_db()
        return proposal

    @patch("planning.services.polls.notify_users", return_value=1)
    def test_send_due_poll_deadline_reminders(self, mock_notify):
        from planning.services import send_due_poll_deadline_reminders

        due = self._open_poll(deadline=timezone.localdate() + timedelta(days=7))
        self._open_poll(
            deadline=timezone.localdate() + timedelta(days=10),
            title="Trop tôt",
        )
        mock_notify.reset_mock()

        treated, sent = send_due_poll_deadline_reminders()
        self.assertEqual(treated, 1)
        self.assertEqual(sent, 1)
        mock_notify.assert_called_once()
        self.assertIn("Rappel sondage", mock_notify.call_args.kwargs["title"])
        due.refresh_from_db()
        self.assertIsNotNone(due.deadline_reminder_sent_at)

        # Second run : déjà marqué → rien.
        treated2, sent2 = send_due_poll_deadline_reminders()
        self.assertEqual(treated2, 0)
        self.assertEqual(sent2, 0)

    @patch("planning.services.polls.notify_users", return_value=1)
    def test_skips_users_who_already_answered(self, mock_notify):
        from planning.models import DateVote
        from planning.services import cast_date_vote, send_due_poll_deadline_reminders

        proposal = self._open_poll(deadline=timezone.localdate() + timedelta(days=7))
        option = proposal.options.get()
        cast_date_vote(option, self.musician, DateVote.Choice.YES)
        mock_notify.reset_mock()

        treated, sent = send_due_poll_deadline_reminders()
        self.assertEqual(treated, 1)
        proposal.refresh_from_db()
        self.assertIsNotNone(proposal.deadline_reminder_sent_at)
        if mock_notify.called:
            users = mock_notify.call_args.args[0]
            self.assertNotIn(self.musician, users)

    @patch("planning.services.polls.notify_users", return_value=1)
    def test_command_dry_run(self, mock_notify):
        from io import StringIO

        from django.core.management import call_command

        proposal = self._open_poll(deadline=timezone.localdate() + timedelta(days=7))
        mock_notify.reset_mock()
        out = StringIO()
        call_command("remind_poll_deadlines", "--dry-run", stdout=out)
        self.assertIn("1 sondage", out.getvalue())
        mock_notify.assert_not_called()
        proposal.refresh_from_db()
        self.assertIsNone(proposal.deadline_reminder_sent_at)


class EventRoadmapTests(PlanningBaseTestCase):
    def setUp(self):
        super().setUp()
        self.concert_type = EventType.objects.create(nom="Concert")
        self.concert = Event.objects.create(
            titre="Concert Bergerie",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=14),
            date_fin=timezone.now() + timedelta(days=14, hours=2),
            statut=Event.Statut.CONFIRME,
        )
        EventParticipation.objects.create(
            event=self.concert,
            user=self.musician,
            status=self.statuses["confirmed"],
            poste=MusicianProfile.Poste.TROMPETTE_1,
            role_kind=EventParticipation.RoleKind.TITULAIRE,
        )

    def test_staff_creates_prefilled_roadmap(self):
        from planning.services.roadmap import get_or_create_roadmap

        self.client.login(username="staff1", password="pass12345")
        url = reverse("planning:event_roadmap_edit", args=[self.concert.pk])
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Feuille de route")
        self.assertContains(r, "noir")

        roadmap = get_or_create_roadmap(self.concert)
        self.assertEqual(roadmap.dress_code, "noir")
        self.assertTrue(roadmap.material_notes)
        self.assertIsNotNone(roadmap.arrival_start)
        # Défauts : −75 / −60 / −45 / 0
        start = timezone.localtime(self.concert.date_debut)
        expected_ready = start.time().replace(second=0, microsecond=0)
        self.assertEqual(roadmap.ready_at, expected_ready)

    def test_musician_reads_roadmap_via_notification_url(self):
        from planning.services.roadmap import get_or_create_roadmap, notify_roadmap

        get_or_create_roadmap(self.concert, user=self.staff)
        with patch("planning.services.roadmap.notify_users") as mock_notify:
            mock_notify.return_value = 1
            n = notify_roadmap(self.concert)
            self.assertEqual(n, 1)
            mock_notify.assert_called_once()
            kwargs = mock_notify.call_args.kwargs
            self.assertIn("/feuille-de-route/", kwargs["url"])

        self.client.login(username="musi", password="pass12345")
        r = self.client.get(
            reverse("planning:event_roadmap", args=[self.concert.pk])
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Horaires")
        self.assertContains(r, "Matériel à prévoir")

    def test_detail_shows_roadmap_link(self):
        from planning.services.roadmap import get_or_create_roadmap

        get_or_create_roadmap(self.concert, user=self.staff)
        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:event_detail", args=[self.concert.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Feuille de route")
        self.assertContains(
            r, reverse("planning:event_roadmap", args=[self.concert.pk])
        )

    def test_same_venue_suggests_parking(self):
        from planning.models import EventRoadmap
        from planning.services.roadmap import suggest_defaults

        EventRoadmap.objects.create(
            event=Event.objects.create(
                titre="Ancien concert",
                type=self.concert_type,
                venue=self.venue,
                date_debut=timezone.now() - timedelta(days=30),
            ),
            parking_info="Stationnement gratuit sur place",
            dress_code="noir",
            material_notes="• Instrument",
        )
        defaults = suggest_defaults(self.concert)
        self.assertEqual(defaults["parking_info"], "Stationnement gratuit sur place")
        self.assertIsNotNone(defaults["source_same_venue"])

    def test_calendar_summary_shows_roadmap_when_notified(self):
        from planning.models import EventRoadmap
        from planning.services import attach_calendar_roadmaps

        roadmap = EventRoadmap.objects.create(
            event=self.concert,
            dress_code="noir",
            material_notes="- Instrument",
            arrival_start=timezone.localtime(self.concert.date_debut).time(),
        )
        attach_calendar_roadmaps([self.concert])
        self.assertIsNone(self.concert.cal_roadmap)

        roadmap.notified_at = timezone.now()
        roadmap.save(update_fields=["notified_at"])
        attach_calendar_roadmaps([self.concert])
        self.assertEqual(self.concert.cal_roadmap["id"], roadmap.pk)

        self.client.login(username="musi", password="pass12345")
        day = timezone.localtime(self.concert.date_debut).date()
        r = self.client.get(
            reverse("planning:dashboard"),
            {"year": day.year, "day": day.isoformat()},
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Feuille de route")
        self.assertContains(
            r, reverse("planning:event_roadmap", args=[self.concert.pk])
        )

    def test_roadmap_renders_chat_like_markdown(self):
        from planning.models import EventRoadmap

        EventRoadmap.objects.create(
            event=self.concert,
            parking_info="**Gratuit** sur place",
            material_notes="- Instrument\n- Partitions",
            closing_note="> Merci à tous",
            notified_at=timezone.now(),
        )
        self.client.login(username="musi", password="pass12345")
        r = self.client.get(
            reverse("planning:event_roadmap", args=[self.concert.pk])
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "<strong>Gratuit</strong>")
        self.assertContains(r, "<li>")
        self.assertContains(r, "md-cite")
        self.assertContains(r, "Merci à tous")

    def test_staff_edit_has_format_toolbar(self):
        self.client.login(username="staff1", password="pass12345")
        r = self.client.get(
            reverse("planning:event_roadmap_edit", args=[self.concert.pk])
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'data-pl-md')
        self.assertContains(r, 'data-md="bold"')
        self.assertNotContains(r, "maps_url")
        self.assertContains(r, "roadmap_md.js")

    def test_staff_edit_shows_venue_map_and_gps(self):
        self.venue.adresse = "1 rue du Jazz"
        self.venue.latitude = "46.670000"
        self.venue.longitude = "-1.420000"
        self.venue.save()
        self.client.login(username="staff1", password="pass12345")
        r = self.client.get(
            reverse("planning:event_roadmap_edit", args=[self.concert.pk])
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "1 rue du Jazz")
        self.assertContains(r, "GPS")
        self.assertContains(r, "openstreetmap.org")
        self.assertContains(r, "event-map")
        self.assertContains(r, reverse("admin_venue_edit", args=[self.venue.pk]))

class PollMetaAndTextEditTests(PlanningBaseTestCase):
    def test_author_can_update_text_options_and_meta(self):
        from chat.services import create_thematic_room

        room = create_thematic_room(
            "Edit poll room",
            musician_users=[self.musician, self.sub],
            created_by=self.staff,
        )
        proposal = DateProposal.objects.create(
            title="Ancien titre",
            description="desc",
            status=DateProposal.Status.OPEN,
            created_by=self.musician,
            option_kind=DateProposal.OptionKind.TEXT,
            audience=DateProposal.Audience.ROOM,
            source_room=room,
            launched_at=timezone.now(),
            launched_by=self.musician,
        )
        opt = DateOption.objects.create(
            proposal=proposal, label="Swing", sort_order=0, starts_at=None
        )
        DateOption.objects.create(
            proposal=proposal, label="Bebop", sort_order=1, starts_at=None
        )

        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:poll_detail", args=[proposal.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Question et audience")
        self.assertContains(r, "Options texte")
        self.assertContains(r, reverse("planning:update_poll_meta", args=[proposal.pk]))

        r = self.client.post(
            reverse("planning:update_poll_meta", args=[proposal.pk]),
            {
                "title": "Nouveau titre",
                "description": "Nouvelle desc",
                "audience": "all",
            },
        )
        self.assertEqual(r.status_code, 302)
        proposal.refresh_from_db()
        self.assertEqual(proposal.title, "Nouveau titre")
        self.assertEqual(proposal.description, "Nouvelle desc")
        self.assertEqual(proposal.audience, DateProposal.Audience.ALL)

        r = self.client.post(
            reverse("planning:update_poll_options", args=[proposal.pk]),
            {
                f"option_label_{opt.pk}": "Cool jazz",
                "new_option_label_0": "Latin",
                f"option_delete_{proposal.options.exclude(pk=opt.pk).get().pk}": "1",
            },
        )
        self.assertEqual(r.status_code, 302)
        labels = list(
            proposal.options.order_by("sort_order").values_list("label", flat=True)
        )
        self.assertEqual(labels, ["Cool jazz", "Latin"])

    def test_other_musician_cannot_update_meta(self):
        proposal = DateProposal.objects.create(
            title="Privé",
            status=DateProposal.Status.OPEN,
            created_by=self.staff,
            option_kind=DateProposal.OptionKind.TEXT,
            audience=DateProposal.Audience.ALL,
            launched_at=timezone.now(),
        )
        DateOption.objects.create(proposal=proposal, label="A", starts_at=None)
        self.client.login(username="musi", password="pass12345")
        r = self.client.post(
            reverse("planning:update_poll_meta", args=[proposal.pk]),
            {"title": "Hack", "description": "", "audience": "all"},
        )
        self.assertEqual(r.status_code, 403)

    def test_author_sees_manage_actions_and_can_remind_and_delete(self):
        from unittest.mock import patch

        from chat.services import create_thematic_room

        room = create_thematic_room(
            "Manage poll room",
            musician_users=[self.musician, self.sub],
            created_by=self.musician,
        )
        proposal = DateProposal.objects.create(
            title="Qui est dispo ?",
            status=DateProposal.Status.OPEN,
            created_by=self.musician,
            option_kind=DateProposal.OptionKind.TEXT,
            audience=DateProposal.Audience.ROOM,
            source_room=room,
            launched_at=timezone.now(),
            launched_by=self.musician,
        )
        DateOption.objects.create(
            proposal=proposal, label="Oui", sort_order=0, starts_at=None
        )

        self.client.login(username="musi", password="pass12345")
        page = self.client.get(reverse("planning:poll_detail", args=[proposal.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Gérer ce sondage")
        self.assertContains(page, "Relancer les non-répondants")
        self.assertContains(page, "Modifier le sondage")
        self.assertContains(page, "Clôturer (archiver)")
        self.assertContains(page, "Supprimer")
        self.assertContains(page, reverse("planning:remind_poll", args=[proposal.pk]))
        self.assertContains(page, reverse("planning:cancel_poll", args=[proposal.pk]))
        # Bloc gestion avant les frères / le vote : présent dès le haut de page.
        manage_idx = page.content.find(b"G\xc3\xa9rer ce sondage")
        self.assertGreater(manage_idx, 0)

        with patch(
            "planning.services.polls.notify_users", return_value=2
        ) as mock_notify:
            reminded = self.client.post(
                reverse("planning:remind_poll", args=[proposal.pk])
            )
        self.assertEqual(reminded.status_code, 302)
        mock_notify.assert_called_once()
        recipients = {u.pk for u in mock_notify.call_args.args[0]}
        self.assertIn(self.sub.pk, recipients)
        self.assertGreaterEqual(len(recipients), 1)

        cancelled = self.client.post(
            reverse("planning:cancel_poll", args=[proposal.pk])
        )
        self.assertEqual(cancelled.status_code, 302)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, DateProposal.Status.CANCELLED)

    def test_non_author_cannot_remind_or_delete(self):
        proposal = DateProposal.objects.create(
            title="Staff poll",
            status=DateProposal.Status.OPEN,
            created_by=self.staff,
            option_kind=DateProposal.OptionKind.TEXT,
            audience=DateProposal.Audience.ALL,
            launched_at=timezone.now(),
        )
        DateOption.objects.create(proposal=proposal, label="A", starts_at=None)
        self.client.login(username="musi", password="pass12345")
        self.assertEqual(
            self.client.post(
                reverse("planning:remind_poll", args=[proposal.pk])
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                reverse("planning:cancel_poll", args=[proposal.pk])
            ).status_code,
            403,
        )
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, DateProposal.Status.OPEN)

    def test_author_can_delete_draft_poll(self):
        proposal = DateProposal.objects.create(
            title="Brouillon mariage",
            status=DateProposal.Status.DRAFT,
            created_by=self.musician,
            option_kind=DateProposal.OptionKind.DATES,
            audience=DateProposal.Audience.ALL,
            linked_event=self.event,
        )
        DateOption.objects.create(
            proposal=proposal,
            starts_at=timezone.now() + timedelta(days=30),
            sort_order=0,
        )

        self.client.login(username="musi", password="pass12345")
        page = self.client.get(reverse("planning:poll_detail", args=[proposal.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Gérer ce sondage")
        self.assertContains(page, "encore en brouillon")
        self.assertContains(page, "Supprimer")
        self.assertContains(page, reverse("planning:cancel_poll", args=[proposal.pk]))
        self.assertNotContains(page, reverse("planning:close_poll", args=[proposal.pk]))
        self.assertNotContains(page, reverse("planning:remind_poll", args=[proposal.pk]))

        cancelled = self.client.post(
            reverse("planning:cancel_poll", args=[proposal.pk])
        )
        self.assertEqual(cancelled.status_code, 302)
        self.assertEqual(
            cancelled.url, reverse("planning:event_detail", args=[self.event.pk])
        )
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, DateProposal.Status.CANCELLED)

    def test_staff_can_delete_other_author_draft(self):
        proposal = DateProposal.objects.create(
            title="Draft Cedric",
            status=DateProposal.Status.DRAFT,
            created_by=self.musician,
            option_kind=DateProposal.OptionKind.DATES,
            audience=DateProposal.Audience.ALL,
        )
        DateOption.objects.create(
            proposal=proposal,
            starts_at=timezone.now() + timedelta(days=40),
            sort_order=0,
        )
        self.client.login(username="staff1", password="pass12345")
        page = self.client.get(reverse("planning:poll_detail", args=[proposal.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Supprimer")
        cancelled = self.client.post(
            reverse("planning:cancel_poll", args=[proposal.pk])
        )
        self.assertEqual(cancelled.status_code, 302)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, DateProposal.Status.CANCELLED)

    def test_cannot_delete_locked_poll(self):
        proposal = DateProposal.objects.create(
            title="Déjà clôturé",
            status=DateProposal.Status.LOCKED,
            created_by=self.musician,
            option_kind=DateProposal.OptionKind.TEXT,
            audience=DateProposal.Audience.ALL,
            launched_at=timezone.now(),
        )
        DateOption.objects.create(proposal=proposal, label="A", starts_at=None)
        self.client.login(username="musi", password="pass12345")
        page = self.client.get(reverse("planning:poll_detail", args=[proposal.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, reverse("planning:cancel_poll", args=[proposal.pk]))
        refused = self.client.post(
            reverse("planning:cancel_poll", args=[proposal.pk])
        )
        self.assertEqual(refused.status_code, 302)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, DateProposal.Status.LOCKED)


class PollAudienceIntentTests(PlanningBaseTestCase):
    """Intention d’audience explicite (orchestre vs salon/invités)."""

    def test_audience_all_shows_calendar_markers_for_non_invitee(self):
        from datetime import datetime as dt_cls, time as time_cls

        from planning.services import (
            launch_availability_poll,
            open_poll_calendar_markers_for_user,
        )

        proposal = DateProposal.objects.create(
            title="Dispo Chantonnay",
            status=DateProposal.Status.DRAFT,
            linked_event=self.event,
            created_by=self.staff,
            audience=DateProposal.Audience.ALL,
        )
        opt_a = DateOption.objects.create(
            proposal=proposal,
            starts_at=timezone.now() + timedelta(days=40),
            label="Date A",
            sort_order=0,
        )
        DateOption.objects.create(
            proposal=proposal,
            starts_at=timezone.now() + timedelta(days=47),
            label="Date B",
            sort_order=1,
        )
        launch_availability_poll(proposal, launched_by=self.staff)

        outsider = User.objects.create_user(
            username="outsider",
            password="pass12345",
            is_musician=True,
        )
        opt_day = timezone.localtime(opt_a.starts_at).date()
        tz = timezone.get_current_timezone()
        range_start = timezone.make_aware(
            dt_cls.combine(opt_day.replace(day=1), time_cls.min), tz
        )
        range_end = timezone.now() + timedelta(days=120)
        markers = open_poll_calendar_markers_for_user(
            outsider, range_start=range_start, range_end=range_end
        )
        self.assertEqual(len(markers), 2)
        self.assertEqual({m.proposal_id for m in markers}, {proposal.pk})

    def test_launch_room_without_recipients_is_blocked(self):
        from chat.models import ChatMembership
        from chat.services import create_thematic_room
        from planning.services import launch_availability_poll, poll_recipient_count

        room = create_thematic_room(
            "Salon vide musiciens",
            musician_users=[],
            created_by=self.staff,
        )
        # Retirer les musiciens éventuellement seedés (staff musicien).
        ChatMembership.objects.filter(
            room=room, user__is_musician=True, left_at__isnull=True
        ).update(left_at=timezone.now())

        proposal = DateProposal.objects.create(
            title="Salon sans destinataires",
            status=DateProposal.Status.DRAFT,
            created_by=self.staff,
            audience=DateProposal.Audience.ROOM,
            source_room=room,
        )
        DateOption.objects.create(
            proposal=proposal,
            starts_at=timezone.now() + timedelta(days=15),
        )
        self.assertEqual(poll_recipient_count(proposal), 0)
        with self.assertRaises(ValueError) as ctx:
            launch_availability_poll(
                proposal,
                launched_by=self.staff,
                require_recipients=True,
            )
        self.assertIn("Aucun musicien", str(ctx.exception))
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, DateProposal.Status.DRAFT)

    def test_launch_view_blocks_room_without_recipients(self):
        from chat.models import ChatMembership
        from chat.services import create_thematic_room

        room = create_thematic_room(
            "Salon launch view",
            musician_users=[],
            created_by=self.staff,
        )
        ChatMembership.objects.filter(
            room=room, user__is_musician=True, left_at__isnull=True
        ).update(left_at=timezone.now())
        proposal = DateProposal.objects.create(
            title="Bloqué à l’envoi",
            status=DateProposal.Status.DRAFT,
            created_by=self.staff,
            audience=DateProposal.Audience.ROOM,
            source_room=room,
        )
        DateOption.objects.create(
            proposal=proposal,
            starts_at=timezone.now() + timedelta(days=16),
        )
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:launch_poll", args=[proposal.pk]),
            {"audience": "room"},
        )
        self.assertEqual(r.status_code, 302)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, DateProposal.Status.DRAFT)

    def test_propose_with_room_audience_without_invitees_keeps_draft_on_failed_launch(
        self,
    ):
        """launch_poll + audience=room sans invités → événement créé, sondage reste brouillon."""
        concert_type = EventType.objects.create(nom="Concert")
        # Staff non musicien → pas dans les destinataires ROOM du salon événement.
        self.staff.is_musician = False
        self.staff.save(update_fields=["is_musician"])
        day = (timezone.localdate() + timedelta(days=25)).isoformat()
        self.client.login(username="staff1", password="pass12345")
        r = self.client.post(
            reverse("planning:propose_event"),
            {
                "titre": "Chantonnay room only",
                "date": day,
                "time": "20:00",
                "type_id": concert_type.pk,
                "venue_mode": "existing",
                "venue_id": self.venue.pk,
                "deadline": (timezone.localdate() + timedelta(days=8)).isoformat(),
                "launch_poll": "1",
                "audience": "room",
            },
        )
        self.assertEqual(r.status_code, 302)
        event = Event.objects.get(titre="Chantonnay room only")
        proposal = DateProposal.objects.get(linked_event=event)
        self.assertEqual(proposal.audience, DateProposal.Audience.ROOM)
        self.assertEqual(proposal.status, DateProposal.Status.DRAFT)


class CalendarPresenceDotsAndBlinkTests(PlanningBaseTestCase):
    """Points vert/rouge (présent par défaut) + clignotement des événements sans réponse."""

    @staticmethod
    def _day_in_months(months, target_iso: str) -> dict | None:
        for month in months:
            for week in month["weeks"]:
                for day in week:
                    if day and day["iso"] == target_iso:
                        return day
        return None

    def test_rehearsal_default_present_green_dot_no_blink_and_absent_red_dot(self):
        # Par défaut sur une répé : présent (point vert) et ne clignote pas.
        rehearsal_day = timezone.localtime(self.event.date_debut).date()
        today = timezone.localdate()
        window_year = (
            rehearsal_day.year
            if rehearsal_day.month >= today.month
            else rehearsal_day.year - 1
        )
        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:dashboard"), {"year": window_year})
        self.assertEqual(r.status_code, 200)
        day_ctx = self._day_in_months(r.context["months"], rehearsal_day.isoformat())
        self.assertIsNotNone(day_ctx)
        self.assertEqual(day_ctx["presence_status"], "present")
        self.assertFalse(day_ctx["is_absent"])
        self.assertFalse(day_ctx["needs_response"])
        self.assertContains(r, "pl-cal__dot--present")

        # Même un musicien non convoqué à la répé est considéré présent par défaut.
        self.client.login(username="sub1", password="pass12345")
        r_sub = self.client.get(reverse("planning:dashboard"), {"year": window_year})
        sub_day = self._day_in_months(
            r_sub.context["months"], rehearsal_day.isoformat()
        )
        self.assertEqual(sub_day["presence_status"], "present")
        self.assertFalse(sub_day["needs_response"])

        # Absence déclarée → point rouge, pas de clignotement.
        set_participation_response(self.participation, "no")
        self.client.login(username="musi", password="pass12345")
        r2 = self.client.get(reverse("planning:dashboard"), {"year": window_year})
        day_ctx2 = self._day_in_months(
            r2.context["months"], rehearsal_day.isoformat()
        )
        self.assertEqual(day_ctx2["presence_status"], "absent")
        self.assertTrue(day_ctx2["is_absent"])
        self.assertFalse(day_ctx2["needs_response"])
        self.assertContains(r2, "pl-cal__dot--absent")

    def test_event_blinks_until_answered_and_updates_dot_color(self):
        concert_type = EventType.objects.create(nom="Concert", is_rehearsal=False)
        concert = Event.objects.create(
            titre="Concert Printemps",
            type=concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=18),
            statut=Event.Statut.CONFIRME,
            public=False,
        )
        concert_day = timezone.localtime(concert.date_debut).date()
        today = timezone.localdate()
        window_year = (
            concert_day.year
            if concert_day.month >= today.month
            else concert_day.year - 1
        )

        # 1) Aucune participation encore : présent par défaut (vert) + case clignotante.
        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:dashboard"), {"year": window_year})
        day_ctx = self._day_in_months(r.context["months"], concert_day.isoformat())
        self.assertEqual(day_ctx["presence_status"], "present")
        self.assertFalse(day_ctx["is_absent"])
        self.assertTrue(day_ctx["needs_response"])
        self.assertContains(r, "needs-response")

        # 2) Invité sans réponse : toujours clignotant + point vert.
        from planning.services import invite_musician_to_event

        part, _ = invite_musician_to_event(
            concert, self.musician, send_notification=False
        )
        r_inv = self.client.get(reverse("planning:dashboard"), {"year": window_year})
        day_inv = self._day_in_months(
            r_inv.context["months"], concert_day.isoformat()
        )
        self.assertEqual(day_inv["presence_status"], "present")
        self.assertTrue(day_inv["needs_response"])

        # 3) Réponse Non : point rouge + arrêt du clignotement.
        set_participation_response(part, "no")
        r_no = self.client.get(reverse("planning:dashboard"), {"year": window_year})
        day_no = self._day_in_months(
            r_no.context["months"], concert_day.isoformat()
        )
        self.assertEqual(day_no["presence_status"], "absent")
        self.assertTrue(day_no["is_absent"])
        self.assertFalse(day_no["needs_response"])

        # 4) Réponse Oui : point vert + arrêt du clignotement.
        set_participation_response(part, "yes")
        r_yes = self.client.get(reverse("planning:dashboard"), {"year": window_year})
        day_yes = self._day_in_months(
            r_yes.context["months"], concert_day.isoformat()
        )
        self.assertEqual(day_yes["presence_status"], "present")
        self.assertFalse(day_yes["is_absent"])
        self.assertFalse(day_yes["needs_response"])

    def test_open_poll_marker_blinks_when_unvoted_and_turns_red_on_no(self):
        from planning.models import DateVote
        from planning.services import cast_date_vote, launch_availability_poll

        proposal = DateProposal.objects.create(
            title="Sondage Automne",
            status=DateProposal.Status.DRAFT,
            created_by=self.staff,
            audience=DateProposal.Audience.ALL,
            deadline=timezone.localdate() + timedelta(days=5),
        )
        opt = DateOption.objects.create(
            proposal=proposal,
            starts_at=timezone.now() + timedelta(days=24),
        )
        launch_availability_poll(proposal, launched_by=self.staff)
        opt_day = timezone.localtime(opt.starts_at).date()
        today = timezone.localdate()
        window_year = (
            opt_day.year if opt_day.month >= today.month else opt_day.year - 1
        )

        self.client.login(username="musi", password="pass12345")
        r1 = self.client.get(reverse("planning:dashboard"), {"year": window_year})
        day1 = self._day_in_months(r1.context["months"], opt_day.isoformat())
        self.assertEqual(day1["presence_status"], "present")
        self.assertTrue(day1["needs_response"])

        cast_date_vote(opt, self.musician, DateVote.Choice.NO)
        r2 = self.client.get(reverse("planning:dashboard"), {"year": window_year})
        day2 = self._day_in_months(r2.context["months"], opt_day.isoformat())
        self.assertEqual(day2["presence_status"], "absent")
        self.assertTrue(day2["is_absent"])
        self.assertFalse(day2["needs_response"])


class UnifiedProposalAndPollWorkflowTests(PlanningBaseTestCase):
    """Tests du cycle unifié en 3 étapes : Proposition -> Sondage -> Événement confirmé."""

    def setUp(self):
        super().setUp()
        self.concert_type = EventType.objects.create(nom="Concert", is_rehearsal=False)
        self.other_musician = User.objects.create_user(
            username="musi2",
            password="pass12345",
            is_musician=True,
            first_name="Miles",
            last_name="Davis",
        )
        other_profile = self.other_musician.musician_profile
        other_profile.section = self.section
        other_profile.poste_titulaire = MusicianProfile.Poste.TROMPETTE_2
        other_profile.save()

    def test_musician_proposes_multi_date_event_restricted_until_launched(self):
        day1 = (timezone.localdate() + timedelta(days=20)).isoformat()
        day2 = (timezone.localdate() + timedelta(days=27)).isoformat()
        deadline = (timezone.localdate() + timedelta(days=10)).isoformat()

        self.client.login(username="musi", password="pass12345")
        r = self.client.post(
            reverse("planning:propose_event"),
            {
                "titre": "Festival Jazz Vendée",
                "type_id": self.concert_type.pk,
                "venue_mode": "existing",
                "venue_id": self.venue.pk,
                "date": day1,
                "time": "20:30",
                "date_label": "Soirée ouverture",
                "extra_date_0": day2,
                "extra_time_0": "18:00",
                "extra_label_0": "Clôture dimanche",
                "deadline": deadline,
            },
        )
        self.assertEqual(r.status_code, 302)
        event = Event.objects.get(titre="Festival Jazz Vendée")
        self.assertEqual(event.statut, Event.Statut.TENTATIVE)
        self.assertFalse(event.public)
        proposal = DateProposal.objects.get(linked_event=event)
        self.assertEqual(proposal.status, DateProposal.Status.DRAFT)
        self.assertEqual(proposal.options.count(), 2)
        self.assertEqual(
            r.url, reverse("planning:poll_detail", args=[proposal.pk])
        )

        # Tant que le sondage est en brouillon : visible par l’auteur et le staff,
        # mais invisible des autres musiciens sur le calendrier et la fiche événement.
        today = timezone.localdate()
        d1 = datetime.fromisoformat(day1).date()
        window_year = d1.year if d1.month >= today.month else d1.year - 1

        cal_author = self.client.get(
            reverse("planning:dashboard"), {"year": window_year}
        )
        self.assertContains(cal_author, "Festival Jazz Vendée")
        self.assertContains(cal_author, "En attente du staff")
        detail_author = self.client.get(
            reverse("planning:event_detail", args=[event.pk])
        )
        self.assertEqual(detail_author.status_code, 200)
        self.assertNotContains(detail_author, 'x-data="respondButtons(')

        self.client.login(username="musi2", password="pass12345")
        cal_other = self.client.get(
            reverse("planning:dashboard"), {"year": window_year}
        )
        self.assertNotContains(cal_other, "Festival Jazz Vendée")
        detail_other = self.client.get(
            reverse("planning:event_detail", args=[event.pk])
        )
        self.assertEqual(detail_other.status_code, 403)

        self.client.login(username="staff1", password="pass12345")
        cal_staff = self.client.get(
            reverse("planning:dashboard"), {"year": window_year}
        )
        self.assertContains(cal_staff, "Festival Jazz Vendée")

    def test_staff_can_create_confirmed_event_directly_or_launch_poll_immediately(self):
        day_confirmed = (timezone.localdate() + timedelta(days=18)).isoformat()
        self.client.login(username="staff1", password="pass12345")

        r_conf = self.client.post(
            reverse("planning:create_event"),
            {
                "creation_mode": "confirmed",
                "titre": "Concert Ferme Mairie",
                "type_id": self.concert_type.pk,
                "venue_mode": "existing",
                "venue_id": self.venue.pk,
                "date": day_confirmed,
                "time": "21:00",
            },
        )
        self.assertEqual(r_conf.status_code, 302)
        ev_conf = Event.objects.get(titre="Concert Ferme Mairie")
        self.assertEqual(ev_conf.statut, Event.Statut.CONFIRME)
        self.assertTrue(ev_conf.public)
        self.assertFalse(DateProposal.objects.filter(linked_event=ev_conf).exists())
        self.assertEqual(
            r_conf.url, reverse("planning:event_roster", args=[ev_conf.pk])
        )

        day_poll_1 = (timezone.localdate() + timedelta(days=25)).isoformat()
        day_poll_2 = (timezone.localdate() + timedelta(days=26)).isoformat()
        r_poll = self.client.post(
            reverse("planning:create_event"),
            {
                "creation_mode": "poll",
                "titre": "Gala Automne",
                "type_id": self.concert_type.pk,
                "venue_mode": "existing",
                "venue_id": self.venue.pk,
                "date": day_poll_1,
                "time": "20:00",
                "extra_date_0": day_poll_2,
                "extra_time_0": "20:30",
                "deadline": (timezone.localdate() + timedelta(days=10)).isoformat(),
            },
        )
        self.assertEqual(r_poll.status_code, 302)
        ev_poll = Event.objects.get(titre="Gala Automne")
        self.assertEqual(ev_poll.statut, Event.Statut.TENTATIVE)
        poll = DateProposal.objects.get(linked_event=ev_poll)
        self.assertEqual(poll.status, DateProposal.Status.OPEN)
        self.assertEqual(poll.options.count(), 2)
        self.assertEqual(
            r_poll.url, reverse("planning:poll_detail", args=[poll.pk])
        )

    def test_single_response_path_and_votes_carried_over_on_lock(self):
        from planning.models import DateVote
        from planning.services import cast_date_vote, launch_availability_poll

        event = Event.objects.create(
            titre="Soirée Swing",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=22),
            statut=Event.Statut.TENTATIVE,
            proposed_by=self.staff,
        )
        poll = DateProposal.objects.create(
            title="Soirée Swing",
            status=DateProposal.Status.DRAFT,
            linked_event=event,
            created_by=self.staff,
            audience=DateProposal.Audience.ALL,
        )
        opt1 = DateOption.objects.create(
            proposal=poll,
            starts_at=event.date_debut,
            sort_order=0,
        )
        opt2 = DateOption.objects.create(
            proposal=poll,
            starts_at=event.date_debut + timedelta(days=1),
            sort_order=1,
        )
        launch_availability_poll(poll, launched_by=self.staff)

        # Tant que l’événement est tentative, la réponse directe RSVP est bloquée.
        self.client.login(username="musi", password="pass12345")
        r_direct = self.client.post(
            reverse("planning:respond_event", args=[event.pk]),
            data='{"response":"yes"}',
            content_type="application/json",
        )
        self.assertEqual(r_direct.status_code, 400)
        self.assertFalse(r_direct.json()["ok"])
        self.assertIn("sondage", r_direct.json()["error"].lower())

        # « Mes dates » affiche le sondage à répondre, pas l’événement tentative dans pending.
        board = self.client.get(reverse("planning:my_board"))
        self.assertIn(poll, list(board.context["open_date_polls"]))
        self.assertNotIn(event.pk, [r.event.pk for r in board.context["pending"]])

        # Votes sur le créneau 2 (sans EventParticipation préexistante).
        cast_date_vote(opt2, self.musician, DateVote.Choice.YES)
        cast_date_vote(opt2, self.other_musician, DateVote.Choice.MAYBE)
        cast_date_vote(opt2, self.sub, DateVote.Choice.NO)

        self.client.login(username="staff1", password="pass12345")
        r_lock = self.client.post(
            reverse("planning:lock_poll", args=[poll.pk]),
            {"option_id": opt2.pk},
        )
        self.assertEqual(r_lock.status_code, 302)
        event.refresh_from_db()
        poll.refresh_from_db()
        self.assertEqual(event.statut, Event.Statut.CONFIRME)
        self.assertTrue(event.public)
        self.assertEqual(event.date_debut, opt2.starts_at)
        self.assertEqual(poll.status, DateProposal.Status.LOCKED)

        # Les votes ont créé automatiquement les EventParticipation correspondantes.
        p_yes = EventParticipation.objects.get(event=event, user=self.musician)
        p_maybe = EventParticipation.objects.get(event=event, user=self.other_musician)
        p_no = EventParticipation.objects.get(event=event, user=self.sub)
        self.assertEqual(p_yes.status.code, "confirmed")
        self.assertEqual(p_yes.poste, MusicianProfile.Poste.TROMPETTE_1)
        self.assertEqual(p_maybe.status.code, "maybe")
        self.assertEqual(p_no.status.code, "declined")

    def test_cancelling_poll_or_event_synchronizes_and_hides_from_calendar(self):
        from planning.services import launch_availability_poll

        # 1) Annuler le sondage d’une proposition tentative annule aussi l’événement.
        ev1 = Event.objects.create(
            titre="Proposition Annulée Via Sondage",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=16),
            statut=Event.Statut.TENTATIVE,
            proposed_by=self.musician,
        )
        poll1 = DateProposal.objects.create(
            title=ev1.titre,
            status=DateProposal.Status.DRAFT,
            linked_event=ev1,
            created_by=self.musician,
            audience=DateProposal.Audience.ALL,
        )
        DateOption.objects.create(proposal=poll1, starts_at=ev1.date_debut)
        launch_availability_poll(poll1, launched_by=self.staff)

        self.client.login(username="musi", password="pass12345")
        r_cancel_poll = self.client.post(
            reverse("planning:cancel_poll", args=[poll1.pk])
        )
        self.assertEqual(r_cancel_poll.status_code, 302)
        poll1.refresh_from_db()
        ev1.refresh_from_db()
        self.assertEqual(poll1.status, DateProposal.Status.CANCELLED)
        self.assertEqual(ev1.statut, Event.Statut.ANNULE)
        self.assertFalse(ev1.public)

        today = timezone.localdate()
        d1 = timezone.localtime(ev1.date_debut).date()
        window_year = d1.year if d1.month >= today.month else d1.year - 1
        cal = self.client.get(
            reverse("planning:dashboard"), {"year": window_year}
        )
        cal_event_ids = {
            e.pk
            for m in cal.context["months"]
            for w in m["weeks"]
            for day in w
            if day
            for e in day["events"]
        }
        self.assertNotIn(ev1.pk, cal_event_ids)

        # 2) CancelEventView annule un événement et tous ses sondages ouverts.
        ev2 = Event.objects.create(
            titre="Concert Annulé Par Staff",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=19),
            statut=Event.Statut.CONFIRME,
            public=True,
        )
        poll2 = DateProposal.objects.create(
            title="Sondage rattaché",
            status=DateProposal.Status.OPEN,
            linked_event=ev2,
            created_by=self.staff,
            launched_at=timezone.now(),
        )
        # Un simple musicien ne peut pas annuler un événement confirmé.
        self.assertEqual(
            self.client.post(
                reverse("planning:cancel_event", args=[ev2.pk])
            ).status_code,
            403,
        )
        self.client.login(username="staff1", password="pass12345")
        r_cancel_ev = self.client.post(
            reverse("planning:cancel_event", args=[ev2.pk])
        )
        self.assertEqual(r_cancel_ev.status_code, 302)
        ev2.refresh_from_db()
        poll2.refresh_from_db()
        self.assertEqual(ev2.statut, Event.Statut.ANNULE)
        self.assertFalse(ev2.public)
        self.assertEqual(poll2.status, DateProposal.Status.CANCELLED)



class CalendarFeedIcsTests(PlanningBaseTestCase):
    def setUp(self):
        super().setUp()
        self.concert_type = EventType.objects.create(nom="Concert", is_rehearsal=False)
        self.concert = Event.objects.create(
            titre="Concert JOY",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=10),
            statut=Event.Statut.CONFIRME,
            public=False,
        )
        self.tentative = Event.objects.create(
            titre="Proposition",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=12),
            statut=Event.Statut.TENTATIVE,
            public=False,
        )
        from planning.services import (
            ensure_calendar_feed_token,
            invite_musician_to_event,
            set_participation_response,
        )

        self.token = ensure_calendar_feed_token(self.musician)
        self.part, _ = invite_musician_to_event(
            self.concert, self.musician, send_notification=False
        )
        set_participation_response(self.part, "yes")

    def test_invalid_token_404(self):
        r = self.client.get(
            reverse("planning:ics_orchestra", kwargs={"token": "nope-token-too-short"})
        )
        self.assertEqual(r.status_code, 404)
        r = self.client.get(
            reverse(
                "planning:ics_orchestra",
                kwargs={"token": "x" * 32},
            )
        )
        self.assertEqual(r.status_code, 404)

    def test_orchestra_feed_excludes_rehearsal_and_tentative(self):
        r = self.client.get(
            reverse("planning:ics_orchestra", kwargs={"token": self.token})
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "text/calendar; charset=utf-8")
        body = r.content.decode("utf-8")
        self.assertIn("BEGIN:VCALENDAR", body)
        self.assertIn("X-WR-CALNAME:JOY — Orchestre", body)
        self.assertIn("Concert JOY", body)
        self.assertNotIn("Répète vendredi", body)
        self.assertNotIn("Proposition", body)

    def test_mine_feed_filters_rsvp(self):
        from planning.services import invite_musician_to_event, set_participation_response

        other = Event.objects.create(
            titre="Autre concert",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=15),
            statut=Event.Statut.CONFIRME,
            public=False,
        )
        declined_ev = Event.objects.create(
            titre="Concert décliné",
            type=self.concert_type,
            venue=self.venue,
            date_debut=timezone.now() + timedelta(days=16),
            statut=Event.Statut.CONFIRME,
            public=False,
        )
        invited_part, _ = invite_musician_to_event(
            other, self.musician, send_notification=False
        )
        self.assertEqual(invited_part.status.code, "invited")
        declined_part, _ = invite_musician_to_event(
            declined_ev, self.musician, send_notification=False
        )
        set_participation_response(declined_part, "no")

        r = self.client.get(
            reverse("planning:ics_mine", kwargs={"token": self.token})
        )
        self.assertEqual(r.status_code, 200)
        body = r.content.decode("utf-8")
        self.assertIn("Concert JOY", body)
        self.assertIn("STATUS:CONFIRMED", body)
        self.assertIn("Autre concert", body)
        self.assertIn("STATUS:TENTATIVE", body)
        self.assertNotIn("Concert décliné", body)
        self.assertNotIn("Répète vendredi", body)

    def test_regenerate_invalidates_old_token(self):
        from planning.services import regenerate_calendar_feed_token

        old = self.token
        new = regenerate_calendar_feed_token(self.musician)
        self.assertNotEqual(old, new)
        self.assertEqual(
            self.client.get(
                reverse("planning:ics_orchestra", kwargs={"token": old})
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                reverse("planning:ics_orchestra", kwargs={"token": new})
            ).status_code,
            200,
        )

    def test_account_shows_feeds_and_regenerate_post(self):
        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("account_home"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Synchro agenda perso")
        self.assertContains(r, "S’abonner (webcal)")
        self.assertContains(r, "orchestre.ics")
        self.assertContains(r, "mes-dates.ics")
        old = self.musician.calendar_feed_token
        r2 = self.client.post(
            reverse("account_home"),
            {"action": "regenerate_calendar_feed"},
        )
        self.assertEqual(r2.status_code, 302)
        self.musician.refresh_from_db()
        self.assertNotEqual(self.musician.calendar_feed_token, old)

    def test_event_ics_ok_for_confirmed_concert(self):
        self.client.login(username="musi", password="pass12345")
        r = self.client.get(reverse("planning:event_ics", args=[self.concert.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertIn("Concert JOY", r.content.decode("utf-8"))

    def test_event_ics_refuses_rehearsal_and_tentative(self):
        self.client.login(username="musi", password="pass12345")
        self.assertEqual(
            self.client.get(
                reverse("planning:event_ics", args=[self.event.pk])
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                reverse("planning:event_ics", args=[self.tentative.pk])
            ).status_code,
            404,
        )

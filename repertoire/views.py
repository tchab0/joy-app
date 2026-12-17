from __future__ import annotations

import io
import tempfile
from pathlib import Path
from urllib.parse import urlencode

from django.core.exceptions import ObjectDoesNotExist
from django.contrib import messages
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Case, IntegerField, When
from django.http import FileResponse, Http404, HttpRequest
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.views import View
from django.views.generic import DetailView, FormView, ListView

from chat.services import (
    attach_piece_chat_stats,
    ensure_piece_room,
    notify_piece_chorus_update,
)
from core.safe_redirect import is_safe_local_path
from planning.models import MusicianProfile
from planning.views import PlanningStaffRequiredMixin
from repertoire.booklet import (
    booklet_download_filename,
    booklet_preview,
    poste_booklet_filename,
    prepare_poste_booklet,
    prepare_setlist_booklet,
)
from repertoire.chorus import solo_builder_context
from repertoire import split_store
from repertoire.forms import (
    ImagesToPartForm,
    PartUploadForm,
    PdfSplitForm,
    PieceCreateForm,
    PieceForm,
    SetlistDuplicateForm,
    SetlistForm,
)
from repertoire.models import (
    MusicianPieceFlag,
    Part,
    PartPoste,
    Piece,
    Setlist,
    SetlistItem,
    attach_piece_flags,
    part_sort_order,
    piece_ids_seen_in_earlier_setlists,
    setlist_play_moment,
)
from repertoire.pdf_utils import (
    extract_pdf_pages_bytes,
    images_to_pdf_bytes,
)
from users.roles import MusicianRequiredMixin


def _user_postes(user) -> list[str]:
    """Postes du musicien (titulaire puis remplaçants), sans doublon."""
    try:
        profile = user.musician_profile
    except MusicianProfile.DoesNotExist:
        return []
    postes: list[str] = []
    if profile.poste_titulaire:
        postes.append(profile.poste_titulaire)
    for poste in profile.postes_remplacant:
        if poste not in postes:
            postes.append(poste)
    return postes


def _user_default_poste(user) -> str:
    """Poste affiché par défaut : titulaire s’il existe, sinon 1er remplaçant."""
    postes = _user_postes(user)
    return postes[0] if postes else ""


def attach_setlist_pdf_previews(items, user, participation=None) -> None:
    """Annote chaque morceau de setlist avec les PDF ouvrables sur la page.

    ``item.pdf_preview_json`` est un JSON (ou chaîne vide) :
    pieceId, title, defaultId (poste du musicien sur l’événement, sinon
    son poste de profil, sinon la première partition), parts[].
    Les morceaux non publiés restent masqués hors staff.
    """
    import json

    is_staff = bool(getattr(user, "is_staff", False) or getattr(user, "is_superuser", False))
    preferred: list[str] = []
    poste = getattr(participation, "poste", "") if participation is not None else ""
    if poste:
        preferred.append(poste)
    for code in _user_postes(user):
        if code not in preferred:
            preferred.append(code)

    for item in items:
        piece = item.piece
        item.pdf_preview_json = ""
        if not piece.is_published and not is_staff:
            continue
        parts_payload = []
        poste_ids: dict[str, int] = {}
        for part in piece.parts.all():
            if not part.file:
                continue
            url = reverse("repertoire:part_pdf", args=[part.pk])
            parts_payload.append(
                {
                    "id": part.pk,
                    "label": part.get_poste_display(),
                    "previewUrl": f"{url}?inline=1",
                    "downloadUrl": url,
                }
            )
            poste_ids[part.poste] = part.pk
        if not parts_payload:
            continue
        default_id = next((poste_ids[code] for code in preferred if code in poste_ids), None)
        if default_id is None:
            default_id = parts_payload[0]["id"]
        item.pdf_preview_json = json.dumps(
            {
                "pieceId": piece.pk,
                "title": piece.title,
                "defaultId": default_id,
                "parts": parts_payload,
            },
            ensure_ascii=False,
        )


def _poste_filter_choices(user) -> list[tuple[str, str]]:
    """Postes du musicien en tête, puis le reste de l’orchestre."""
    labels = dict(PartPoste.choices)
    mine = _user_postes(user)
    seen = set(mine)
    ordered: list[tuple[str, str]] = [(p, labels.get(p, p)) for p in mine]
    for value, label in PartPoste.choices:
        if value not in seen:
            ordered.append((value, label))
    return ordered


def _save_part_pdf(piece: Piece, poste: str, data: bytes, filename: str, source_name: str = "") -> Part:
    part, _ = Part.objects.update_or_create(
        piece=piece,
        poste=poste,
        defaults={
            "source_name": source_name or filename,
            "sort_order": part_sort_order(poste),
        },
    )
    part.file.save(filename, ContentFile(data), save=True)
    return part


# ---------------------------------------------------------------------------
# Musician-facing
# ---------------------------------------------------------------------------


def _setlist_filter_choices():
    """Setlists utilisables comme filtre (au moins un morceau publié)."""
    return (
        Setlist.objects.filter(items__piece__is_published=True)
        .select_related("event")
        .distinct()
        .order_by("-updated_at")
    )


def _parse_setlist_id(raw: str) -> int | None:
    raw = (raw or "").strip()
    if not raw.isdigit():
        return None
    return int(raw)


class PieceListView(MusicianRequiredMixin, ListView):
    template_name = "repertoire/piece_list.html"
    context_object_name = "pieces"

    def get_queryset(self):
        qs = Piece.objects.filter(is_published=True).prefetch_related("parts")
        poste = self.request.GET.get("poste", "").strip()
        if poste == "":
            poste = _user_default_poste(self.request.user)
        self._poste = poste
        self._search_q = self.request.GET.get("q", "").strip()
        setlist_id = _parse_setlist_id(self.request.GET.get("setlist", ""))
        self._setlist_id = setlist_id
        self._setlist_ordered_ids: list[int] = []

        if setlist_id is not None:
            if not Setlist.objects.filter(pk=setlist_id).exists():
                self._setlist_id = None
            else:
                ordered_ids = list(
                    SetlistItem.objects.filter(setlist_id=setlist_id)
                    .order_by("position", "id")
                    .values_list("piece_id", flat=True)
                )
                self._setlist_ordered_ids = ordered_ids
                qs = qs.filter(pk__in=ordered_ids)

        if poste and poste != "all":
            qs = qs.filter(parts__poste=poste).distinct()

        # Ordre setlist (position) si filtrée ; sinon titre (Meta Piece).
        if self._setlist_id and self._setlist_ordered_ids:
            whens = [
                When(pk=pk, then=pos)
                for pos, pk in enumerate(self._setlist_ordered_ids)
            ]
            qs = qs.annotate(
                _setlist_pos=Case(*whens, output_field=IntegerField())
            ).order_by("_setlist_pos", "title")

        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        poste = getattr(self, "_poste", "") or "all"
        ctx["selected_poste"] = poste if poste else "all"
        ctx["poste_choices"] = _poste_filter_choices(self.request.user)
        ctx["user_postes"] = _user_postes(self.request.user)
        ctx["is_planning_staff"] = self.request.user.is_staff or self.request.user.is_superuser
        ctx["search_q"] = getattr(self, "_search_q", "") or ""
        ctx["selected_setlist"] = getattr(self, "_setlist_id", None)
        ctx["setlist_choices"] = _setlist_filter_choices()
        ctx["booklet_action"] = _booklet_list_action(
            poste, getattr(self, "_setlist_id", None)
        )
        # Annotate matching part for current filter
        parts_by_piece = {}
        if poste and poste != "all":
            for piece in ctx["pieces"]:
                part = next((p for p in piece.parts.all() if p.poste == poste), None)
                parts_by_piece[piece.pk] = part
                piece.matching_part = part
        ctx["parts_by_piece"] = parts_by_piece
        attach_piece_chat_stats(ctx["pieces"], self.request.user)
        attach_piece_flags(self.request.user, ctx["pieces"])
        return ctx


class PieceDetailView(MusicianRequiredMixin, DetailView):
    template_name = "repertoire/piece_detail.html"
    context_object_name = "piece"
    slug_url_kwarg = "slug"

    def get_queryset(self):
        qs = Piece.objects.prefetch_related("parts")
        if not (self.request.user.is_staff or self.request.user.is_superuser):
            qs = qs.filter(is_published=True)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        poste = self.request.GET.get("poste", "").strip()
        if poste == "":
            poste = _user_default_poste(self.request.user)
        parts = list(self.object.parts.all())
        if poste and poste != "all":
            filtered = [p for p in parts if p.poste == poste]
        else:
            filtered = parts
        ctx["selected_poste"] = poste if poste else "all"
        ctx["poste_choices"] = _poste_filter_choices(self.request.user)
        ctx["user_postes"] = _user_postes(self.request.user)
        ctx["parts"] = filtered
        ctx["all_parts"] = parts
        ctx["is_planning_staff"] = self.request.user.is_staff or self.request.user.is_superuser
        attach_piece_flags(self.request.user, [self.object])
        try:
            ctx["chat_room"] = self.object.chat_room
        except ObjectDoesNotExist:
            ctx["chat_room"] = None
        return ctx


class PieceFlagsUpdateView(MusicianRequiredMixin, View):
    """POST : coche ou décoche un repère personnel (difficile / impro)."""

    def post(self, request, slug: str):
        qs = Piece.objects.all()
        if not (request.user.is_staff or request.user.is_superuser):
            qs = qs.filter(is_published=True)
        piece = get_object_or_404(qs, slug=slug)

        existing = MusicianPieceFlag.objects.filter(
            user=request.user, piece=piece
        ).first()
        difficult = bool(existing and existing.is_difficult)
        improv = bool(existing and existing.has_improv)
        flag = (request.POST.get("flag") or "").strip()
        raw_value = (request.POST.get("value") or "").strip()
        if flag in ("difficult", "improv") and raw_value in ("0", "1"):
            desired = raw_value == "1"
            if flag == "difficult":
                difficult = desired
            else:
                improv = desired
        elif flag == "difficult":
            difficult = not difficult
        elif flag == "improv":
            improv = not improv
        else:
            difficult = request.POST.get("difficult") == "on"
            improv = request.POST.get("improv") == "on"

        if difficult or improv:
            MusicianPieceFlag.objects.update_or_create(
                user=request.user,
                piece=piece,
                defaults={"is_difficult": difficult, "has_improv": improv},
            )
        elif existing is not None:
            existing.delete()

        nxt = (request.POST.get("next") or "").strip()
        if is_safe_local_path(nxt, request):
            return redirect(nxt)
        return redirect("repertoire:detail", slug=piece.slug)


class PartDownloadView(MusicianRequiredMixin, View):
    def get(self, request, pk: int):
        part = get_object_or_404(Part.objects.select_related("piece"), pk=pk)
        if not part.piece.is_published and not (
            request.user.is_staff or request.user.is_superuser
        ):
            raise Http404
        if not part.file:
            raise Http404
        from stats.tracking import record_usage

        inline = request.GET.get("inline") in ("1", "true", "yes")
        record_usage(
            name="repertoire.pdf_preview" if inline else "repertoire.pdf",
            user=request.user,
            path=request.path,
        )
        # Ouvrir via le chemin disque (pas FieldFile) : flux fiable sous gunicorn.
        # Téléchargement en octet-stream : Chrome crée parfois un PDF vide avec
        # Content-Disposition: attachment + Content-Type: application/pdf.
        # Le stockage média est un UUID ; le nom proposé au navigateur = morceau-poste.
        path = Path(part.file.path)
        if not path.is_file():
            raise Http404
        response = FileResponse(
            path.open("rb"),
            as_attachment=not inline,
            filename=part.download_filename(),
            content_type="application/pdf" if inline else "application/octet-stream",
        )
        response["X-Content-Type-Options"] = "nosniff"
        if inline:
            # Autorise l’embed dans une modale same-origin (prod = DENY par défaut).
            response["X-Frame-Options"] = "SAMEORIGIN"
        return response


def _booklet_list_action(poste: str, setlist_id: int | None) -> dict:
    """Lien du bouton « toutes les partitions du poste » sur la liste."""
    action = {
        "url": "",
        "title": "Choisissez un poste.",
    }
    if not poste or poste == "all" or poste not in PartPoste.values:
        return action
    labels = dict(PartPoste.choices)
    poste_label = labels.get(poste, poste)
    if setlist_id:
        setlist = Setlist.objects.select_related("event").filter(pk=setlist_id).first()
        if setlist is None:
            return action
        preview = booklet_preview(setlist, poste, published_only=True)
        ready = preview["ready"] if preview else 0
        missing = preview["missing"] if preview else []
        if not ready:
            action["title"] = f"Aucune partition {poste_label} dans « {setlist.title} »."
            return action
        url = reverse("repertoire:setlist_poste_pdf", args=[setlist.pk])
        action["url"] = f"{url}?{urlencode({'poste': poste, 'published': '1'})}"
        word = "partition" if ready == 1 else "partitions"
        title = f"{ready} {word} · {setlist.title}"
        if missing:
            title += " · sans fichier : " + ", ".join(missing)
        action["title"] = title
        return action
    ready = (
        Part.objects.filter(poste=poste, piece__is_published=True)
        .exclude(file="")
        .count()
    )
    if not ready:
        action["title"] = f"Aucune partition {poste_label}."
        return action
    url = reverse("repertoire:poste_pdf", args=[poste])
    action["url"] = f"{url}?published=1"
    word = "partition" if ready == 1 else "partitions"
    action["title"] = f"{ready} {word} du répertoire."
    return action


def _booklet_download_response(request, booklet, *, filename: str):
    if not booklet.data:
        return None
    from stats.tracking import record_usage

    record_usage(
        name="repertoire.pdf_booklet",
        user=request.user,
        path=request.path,
    )
    response = FileResponse(
        io.BytesIO(booklet.data),
        as_attachment=True,
        filename=filename,
        content_type="application/octet-stream",
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response


def _booklet_empty_redirect(setlist: Setlist, poste: str, *, published_only: bool):
    if not published_only:
        return redirect("repertoire:staff_setlist_edit", pk=setlist.pk)
    query = urlencode({"poste": poste, "setlist": setlist.pk})
    return redirect(f"{reverse('repertoire:list')}?{query}")


class SetlistPostePdfView(MusicianRequiredMixin, View):
    """Un seul PDF : les partitions d’un poste, dans l’ordre de la setlist."""

    def get(self, request, pk: int):
        setlist = get_object_or_404(Setlist.objects.select_related("event"), pk=pk)
        poste = (request.GET.get("poste") or "").strip()
        if poste not in PartPoste.values:
            raise Http404
        is_staff = request.user.is_staff or request.user.is_superuser
        # Le répertoire musicien ne montre que les morceaux publiés : le lien
        # passe published=1 pour que le PDF corresponde à la liste.
        published_only = (not is_staff) or request.GET.get("published") == "1"
        booklet = prepare_setlist_booklet(
            setlist, poste, published_only=published_only
        )
        response = _booklet_download_response(
            request,
            booklet,
            filename=booklet_download_filename(setlist, poste),
        )
        if response is not None:
            return response
        label = dict(PartPoste.choices).get(poste, poste)
        if booklet.unreadable and booklet.missing == booklet.unreadable:
            messages.error(
                request,
                f"Les partitions {label} de « {setlist.title} » ne peuvent pas être lues.",
            )
        else:
            messages.error(
                request,
                f"Aucune partition {label} dans « {setlist.title} ».",
            )
        return _booklet_empty_redirect(
            setlist, poste, published_only=published_only
        )


class PostePdfView(MusicianRequiredMixin, View):
    """Un seul PDF : toutes les partitions publiées d’un poste."""

    def get(self, request, poste: str):
        if poste not in PartPoste.values:
            raise Http404
        is_staff = request.user.is_staff or request.user.is_superuser
        published_only = (not is_staff) or request.GET.get("published") == "1"
        booklet = prepare_poste_booklet(poste, published_only=published_only)
        response = _booklet_download_response(
            request,
            booklet,
            filename=poste_booklet_filename(poste),
        )
        if response is not None:
            return response
        label = dict(PartPoste.choices).get(poste, poste)
        messages.error(request, f"Aucune partition {label}.")
        return redirect(f"{reverse('repertoire:list')}?{urlencode({'poste': poste})}")


class PieceAudioDownloadView(MusicianRequiredMixin, View):
    def get(self, request, slug: str):
        piece = get_object_or_404(Piece, slug=slug)
        if not piece.is_published and not (
            request.user.is_staff or request.user.is_superuser
        ):
            raise Http404
        if not piece.audio_recording:
            raise Http404
        from stats.tracking import record_usage

        record_usage(
            name="repertoire.audio",
            user=request.user,
            path=request.path,
        )
        name = Path(piece.audio_recording.name).name
        response = FileResponse(
            piece.audio_recording.open("rb"),
            as_attachment=False,
            filename=name,
        )
        response["X-Content-Type-Options"] = "nosniff"
        return response


class CreatePieceSalonView(MusicianRequiredMixin, View):
    def get(self, request, slug: str):
        return self.post(request, slug)

    def post(self, request, slug: str):
        piece = get_object_or_404(Piece, slug=slug)
        if not piece.is_published and not (
            request.user.is_staff or request.user.is_superuser
        ):
            raise Http404
        room = ensure_piece_room(piece)
        return redirect("chat:room", room_id=room.pk)


# ---------------------------------------------------------------------------
# Staff — pieces
# ---------------------------------------------------------------------------


class StaffPieceListView(PlanningStaffRequiredMixin, ListView):
    template_name = "repertoire/staff_piece_list.html"
    context_object_name = "pieces"
    queryset = Piece.objects.prefetch_related("parts").order_by("title")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["is_planning_staff"] = True
        return ctx


def _uploaded_pdf_label(uploaded) -> str:
    name = Path(getattr(uploaded, "name", "") or "source.pdf").name
    name = name.replace("\x00", "").strip()[:255]
    return name or "source.pdf"


class StaffPieceCreateView(PlanningStaffRequiredMixin, FormView):
    """Étape 1 : titre + PDF multi-parties facultatif. Le reste est sur la fiche."""

    template_name = "repertoire/staff_piece_form.html"
    form_class = PieceCreateForm

    def form_valid(self, form):
        uploaded = form.cleaned_data.get("multipart_pdf")
        source = None
        if uploaded:
            label = _uploaded_pdf_label(uploaded)
            try:
                source = split_store.create_from_upload(uploaded, source_name=label)
                uploaded.seek(0)
            except ValueError as exc:
                form.add_error("multipart_pdf", str(exc))
                return self.form_invalid(form)
            form.instance.multipart_pdf_name = label
        piece = form.save()
        if source is not None:
            split_store.save_to_session(self.request.session, piece.pk, source)
        messages.success(self.request, f"Morceau « {piece.title} » créé.")
        return redirect("repertoire:staff_piece_edit", slug=piece.slug)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["piece"] = None
        ctx["is_planning_staff"] = True
        return ctx


class StaffPieceEditView(PlanningStaffRequiredMixin, View):
    template_name = "repertoire/staff_piece_form.html"

    def get_piece(self, slug: str) -> Piece:
        return get_object_or_404(Piece.objects.prefetch_related("parts"), slug=slug)

    def get(self, request, slug: str):
        piece = self.get_piece(slug)
        form = PieceForm(instance=piece)
        return self._render(request, piece, form)

    def post(self, request, slug: str):
        piece = self.get_piece(slug)
        old_chorus = piece.chorus_order
        form = PieceForm(request.POST, request.FILES, instance=piece)
        if not form.is_valid():
            return self._render(request, piece, form)
        piece = form.save(commit=False)
        new_chorus = (piece.chorus_order or "").strip()
        if new_chorus != (old_chorus or "").strip():
            piece.chorus_order_updated_at = timezone.now()
            piece.save()
            notify_piece_chorus_update(piece, author=request.user)
        else:
            piece.save()
        messages.success(request, "Morceau enregistré.")
        return redirect("repertoire:staff_piece_edit", slug=piece.slug)

    def _render(self, request, piece, form):
        from django.template.response import TemplateResponse

        chorus = ""
        if form.is_bound:
            chorus = form.data.get("chorus_order", "") or ""
        elif form.instance and form.instance.pk:
            chorus = form.instance.chorus_order or ""
        return TemplateResponse(
            request,
            self.template_name,
            {
                "form": form,
                "piece": piece,
                "parts": list(piece.parts.all()),
                "upload_form": PartUploadForm(),
                "images_form": ImagesToPartForm(),
                "split_form": PdfSplitForm(),
                "is_planning_staff": True,
                **solo_builder_context(chorus),
            },
        )


class StaffPartUploadView(PlanningStaffRequiredMixin, View):
    def post(self, request, slug: str):
        piece = get_object_or_404(Piece, slug=slug)
        form = PartUploadForm(request.POST, request.FILES)
        if not form.is_valid():
            messages.error(request, "Upload invalide.")
            return redirect("repertoire:staff_piece_edit", slug=slug)
        f = form.cleaned_data["file"]
        data = f.read()
        filename = f"{slugify(piece.title)}-{form.cleaned_data['poste']}.pdf"
        _save_part_pdf(
            piece,
            form.cleaned_data["poste"],
            data,
            filename,
            source_name=form.cleaned_data.get("source_name") or f.name,
        )
        messages.success(request, "Partition enregistrée.")
        return redirect("repertoire:staff_piece_edit", slug=slug)


class StaffPartImagesView(PlanningStaffRequiredMixin, View):
    def post(self, request, slug: str):
        piece = get_object_or_404(Piece, slug=slug)
        form = ImagesToPartForm(request.POST, request.FILES)
        files = request.FILES.getlist("images")
        if not form.is_valid() or not files:
            messages.error(request, "Sélectionnez au moins une image.")
            return redirect("repertoire:staff_piece_edit", slug=slug)
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for i, f in enumerate(files):
                dest = Path(tmp) / f"{i:03d}_{f.name}"
                dest.write_bytes(f.read())
                paths.append(dest)
            try:
                data = images_to_pdf_bytes(paths)
            except Exception as exc:
                messages.error(request, f"Conversion impossible : {exc}")
                return redirect("repertoire:staff_piece_edit", slug=slug)
        filename = f"{slugify(piece.title)}-{form.cleaned_data['poste']}.pdf"
        _save_part_pdf(piece, form.cleaned_data["poste"], data, filename, source_name="images")
        messages.success(request, f"PDF créé à partir de {len(files)} image(s).")
        return redirect("repertoire:staff_piece_edit", slug=slug)


class StaffPartSplitView(PlanningStaffRequiredMixin, View):
    """Fallback numérique — préférer StaffPieceDecoupeView."""

    def post(self, request, slug: str):
        piece = get_object_or_404(Piece, slug=slug)
        form = PdfSplitForm(request.POST, request.FILES)
        if not form.is_valid():
            messages.error(request, "Découpe invalide.")
            return redirect("repertoire:staff_piece_edit", slug=slug)
        src = form.cleaned_data["source_pdf"]
        with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
            tmp.write(src.read())
            tmp.flush()
            try:
                data = extract_pdf_pages_bytes(
                    tmp.name,
                    form.cleaned_data["page_start"],
                    form.cleaned_data["page_end"],
                )
            except Exception as exc:
                messages.error(request, f"Découpe impossible : {exc}")
                return redirect("repertoire:staff_piece_edit", slug=slug)
        filename = f"{slugify(piece.title)}-{form.cleaned_data['poste']}.pdf"
        _save_part_pdf(
            piece,
            form.cleaned_data["poste"],
            data,
            filename,
            source_name=src.name,
        )
        messages.success(
            request,
            f"Pages {form.cleaned_data['page_start']}–{form.cleaned_data['page_end']} "
            f"extraites vers {dict(PartPoste.choices).get(form.cleaned_data['poste'])}.",
        )
        return redirect("repertoire:staff_piece_edit", slug=slug)


class StaffPartDeleteView(PlanningStaffRequiredMixin, View):
    def post(self, request, pk: int):
        part = get_object_or_404(Part.objects.select_related("piece"), pk=pk)
        slug = part.piece.slug
        part.file.delete(save=False)
        part.delete()
        messages.success(request, "Partition supprimée.")
        return redirect("repertoire:staff_piece_edit", slug=slug)


# ---------------------------------------------------------------------------
# Staff — setlists
# ---------------------------------------------------------------------------


def _parse_setlist_piece_ids(request) -> list[int]:
    raw = request.POST.getlist("piece_ids")
    ids: list[int] = []
    for value in raw:
        try:
            ids.append(int(value))
        except (TypeError, ValueError):
            continue
    return ids


def _parse_setlist_notes(request, piece_ids: list[int]) -> dict[int, str]:
    notes: dict[int, str] = {}
    for pid in piece_ids:
        notes[pid] = (request.POST.get(f"note_{pid}") or "").strip()
    return notes


def _builder_event(setlist: Setlist | None, form):
    """Événement de référence pour le badge « Première fois » (formulaire en cours)."""
    if form.is_bound:
        raw = form.data.get("event")
        if not raw:
            return None
        from events.models import Event

        return Event.objects.filter(pk=raw).first()
    if setlist is not None and setlist.event_id:
        return setlist.event
    return form.initial.get("event")


def _setlist_builder_context(setlist: Setlist | None, form) -> dict:
    event = _builder_event(setlist, form)
    if event is not None and getattr(event, "date_debut", None):
        moment = event.date_debut
    elif setlist is not None and setlist.pk:
        moment = setlist_play_moment(setlist)
    else:
        moment = timezone.now()
    seen = piece_ids_seen_in_earlier_setlists(
        moment,
        exclude_setlist_id=setlist.pk if setlist is not None and setlist.pk else None,
    )
    pieces = [
        {
            "id": row["id"],
            "title": row["title"],
            "first_time": row["id"] not in seen,
        }
        for row in Piece.objects.order_by("title").values("id", "title")
    ]
    by_id = {row["id"]: row for row in pieces}
    selected: list[dict] = []
    if setlist is not None and setlist.pk:
        selected = [
            {
                "id": item.piece_id,
                "title": item.piece.title,
                "note": item.note,
                "first_time": item.piece_id not in seen,
            }
            for item in setlist.items.select_related("piece").order_by("position", "id")
        ]
    return {
        "builder_pieces": pieces,
        "builder_selected": selected,
        "builder_piece_by_id": by_id,
    }


def _selected_rows_from_post(piece_ids, notes, pieces_by_id) -> list[dict]:
    notes = notes or {}
    rows = []
    for pid in piece_ids:
        meta = pieces_by_id.get(pid)
        if meta is None:
            continue
        rows.append(
            {
                "id": pid,
                "title": meta["title"],
                "note": notes.get(pid, ""),
                "first_time": meta["first_time"],
            }
        )
    return rows


class StaffSetlistListView(PlanningStaffRequiredMixin, ListView):
    template_name = "repertoire/staff_setlist_list.html"
    context_object_name = "setlists"
    queryset = Setlist.objects.select_related("event").order_by("-updated_at")


class StaffSetlistCreateView(PlanningStaffRequiredMixin, View):
    template_name = "repertoire/staff_setlist_form.html"

    def get(self, request):
        initial = {}
        event_id = request.GET.get("event")
        if event_id:
            from events.models import Event

            event = Event.objects.filter(pk=event_id).first()
            if event:
                initial["event"] = event
                initial["title"] = event.titre
        return self._render(request, SetlistForm(initial=initial), None)

    def post(self, request):
        form = SetlistForm(request.POST)
        piece_ids = _parse_setlist_piece_ids(request)
        notes = _parse_setlist_notes(request, piece_ids)
        if not form.is_valid():
            return self._render(request, form, None, piece_ids=piece_ids, notes=notes)
        with transaction.atomic():
            setlist = form.save(commit=False)
            setlist.created_by = request.user
            if setlist.event_id and setlist.is_active:
                Setlist.objects.filter(event_id=setlist.event_id, is_active=True).update(
                    is_active=False
                )
            setlist.save()
            setlist.sync_items(piece_ids, notes)
        messages.success(request, "Setlist créée.")
        return redirect("repertoire:staff_setlist_edit", pk=setlist.pk)

    def _render(self, request, form, setlist, piece_ids=None, notes=None):
        from django.template.response import TemplateResponse

        ctx = {
            "form": form,
            "setlist": setlist,
            "is_planning_staff": True,
            **_setlist_builder_context(setlist, form),
        }
        if piece_ids is not None:
            ctx["builder_selected"] = _selected_rows_from_post(
                piece_ids, notes, ctx.pop("builder_piece_by_id")
            )
        else:
            ctx.pop("builder_piece_by_id", None)
        return TemplateResponse(request, self.template_name, ctx)


class StaffSetlistAttachView(PlanningStaffRequiredMixin, View):
    """Lie une setlist existante à un événement (depuis la fiche planning)."""

    def post(self, request, event_id: int):
        from events.models import Event

        event = get_object_or_404(Event, pk=event_id)
        setlist = get_object_or_404(Setlist, pk=request.POST.get("setlist_id"))
        with transaction.atomic():
            Setlist.objects.filter(event=event, is_active=True).exclude(
                pk=setlist.pk
            ).update(is_active=False)
            setlist.event = event
            setlist.is_active = True
            setlist.save(update_fields=["event", "is_active", "updated_at"])
        messages.success(request, f"Setlist « {setlist.title} » liée à l’événement.")
        return redirect("planning:event_detail", pk=event.pk)


class StaffSetlistEditView(PlanningStaffRequiredMixin, View):
    template_name = "repertoire/staff_setlist_form.html"

    def get(self, request, pk: int):
        setlist = get_object_or_404(Setlist, pk=pk)
        return self._render(request, SetlistForm(instance=setlist), setlist)

    def post(self, request, pk: int):
        setlist = get_object_or_404(Setlist, pk=pk)
        form = SetlistForm(request.POST, instance=setlist)
        piece_ids = _parse_setlist_piece_ids(request)
        notes = _parse_setlist_notes(request, piece_ids)
        if not form.is_valid():
            return self._render(
                request, form, setlist, piece_ids=piece_ids, notes=notes
            )
        with transaction.atomic():
            setlist = form.save(commit=False)
            if setlist.event_id and setlist.is_active:
                Setlist.objects.filter(event_id=setlist.event_id, is_active=True).exclude(
                    pk=setlist.pk
                ).update(is_active=False)
            setlist.save()
            setlist.sync_items(piece_ids, notes)
        messages.success(request, "Setlist enregistrée.")
        return redirect("repertoire:staff_setlist_edit", pk=setlist.pk)

    def _render(self, request, form, setlist, piece_ids=None, notes=None):
        from django.template.response import TemplateResponse

        ctx = {
            "form": form,
            "setlist": setlist,
            "duplicate_form": SetlistDuplicateForm(
                initial={"title": f"{setlist.title} (copie)"}
            ),
            "is_planning_staff": True,
            "booklet_postes": list(PartPoste.choices),
            **_setlist_builder_context(setlist, form),
        }
        if piece_ids is not None:
            ctx["builder_selected"] = _selected_rows_from_post(
                piece_ids, notes, ctx.pop("builder_piece_by_id")
            )
        else:
            ctx.pop("builder_piece_by_id", None)
        return TemplateResponse(request, self.template_name, ctx)


class StaffSetlistDuplicateView(PlanningStaffRequiredMixin, View):
    def post(self, request, pk: int):
        setlist = get_object_or_404(Setlist, pk=pk)
        form = SetlistDuplicateForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Duplication invalide.")
            return redirect("repertoire:staff_setlist_edit", pk=pk)
        event = form.cleaned_data.get("event")
        with transaction.atomic():
            if event:
                Setlist.objects.filter(event=event, is_active=True).update(is_active=False)
            new = setlist.duplicate(
                title=form.cleaned_data["title"],
                event=event,
                created_by=request.user,
            )
        messages.success(request, f"Setlist dupliquée : {new.title}.")
        return redirect("repertoire:staff_setlist_edit", pk=new.pk)

"""Livret PDF : partitions d’un poste, dans l’ordre d’une setlist."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from django.utils import timezone
from django.utils.text import slugify

from repertoire.models import Part, PartPoste, Setlist
from repertoire.pdf_utils import BookletPdf, build_setlist_booklet_pdf


@dataclass(frozen=True)
class BookletEntry:
    title: str
    path: Path | None
    missing_reason: str = ""


def booklet_download_filename(setlist: Setlist, poste: str) -> str:
    base = slugify(setlist.title) or "setlist"
    poste_slug = slugify(poste) or "poste"
    return f"{base}-{poste_slug}.pdf"


def poste_booklet_filename(poste: str) -> str:
    return f"{slugify(poste) or 'poste'}.pdf"


def collect_setlist_poste_entries(
    setlist: Setlist,
    poste: str,
    *,
    published_only: bool,
) -> list[BookletEntry]:
    """Morceaux de la setlist, dans l’ordre, avec le PDF du poste s’il est lisible sur disque."""
    items = setlist.items.select_related("piece").order_by("position", "id")
    if published_only:
        items = items.filter(piece__is_published=True)
    items = list(items)
    piece_ids = [item.piece_id for item in items]
    parts = {
        part.piece_id: part
        for part in Part.objects.filter(piece_id__in=piece_ids, poste=poste)
    }
    entries: list[BookletEntry] = []
    for item in items:
        title = item.piece.title
        part = parts.get(item.piece_id)
        if part is None or not part.file:
            entries.append(BookletEntry(title, None, "partition manquante"))
            continue
        path = Path(part.file.path)
        if not path.is_file():
            entries.append(BookletEntry(title, None, "fichier absent"))
            continue
        entries.append(BookletEntry(title, path, ""))
    return entries


def booklet_preview(
    setlist: Setlist,
    poste: str,
    *,
    published_only: bool,
) -> dict | None:
    """Résumé affiché avant téléchargement. None si la setlist n’a aucun morceau retenu."""
    if poste not in PartPoste.values:
        return None
    entries = collect_setlist_poste_entries(
        setlist, poste, published_only=published_only
    )
    if not entries:
        return None
    labels = dict(PartPoste.choices)
    return {
        "setlist": setlist,
        "poste_label": labels.get(poste, poste),
        "ready": sum(1 for entry in entries if entry.path is not None),
        "missing": [entry.title for entry in entries if entry.path is None],
    }


def _event_date_label(setlist: Setlist) -> str:
    event = setlist.event
    if event is None or not event.date_debut:
        return ""
    moment = event.date_debut
    if isinstance(moment, datetime) and timezone.is_aware(moment):
        moment = timezone.localtime(moment)
    return moment.strftime("%d/%m/%Y")


def collect_poste_entries(poste: str, *, published_only: bool) -> list[BookletEntry]:
    """Partitions publiées d’un poste, par titre de morceau."""
    parts = (
        Part.objects.filter(poste=poste)
        .select_related("piece")
        .order_by("piece__title", "piece_id")
    )
    if published_only:
        parts = parts.filter(piece__is_published=True)
    entries: list[BookletEntry] = []
    for part in parts:
        title = part.piece.title
        if not part.file:
            entries.append(BookletEntry(title, None, "partition manquante"))
            continue
        path = Path(part.file.path)
        if not path.is_file():
            entries.append(BookletEntry(title, None, "fichier absent"))
            continue
        entries.append(BookletEntry(title, path, ""))
    return entries


def prepare_poste_booklet(poste: str, *, published_only: bool) -> BookletPdf:
    entries = collect_poste_entries(poste, published_only=published_only)
    slots = [
        (index, entry.title, entry.path, entry.missing_reason)
        for index, entry in enumerate(entries, start=1)
    ]
    return build_setlist_booklet_pdf(
        title="Répertoire",
        poste_label=dict(PartPoste.choices).get(poste, poste),
        slots=slots,
    )


def prepare_setlist_booklet(
    setlist: Setlist,
    poste: str,
    *,
    published_only: bool,
) -> BookletPdf:
    entries = collect_setlist_poste_entries(
        setlist, poste, published_only=published_only
    )
    slots = [
        (index, entry.title, entry.path, entry.missing_reason)
        for index, entry in enumerate(entries, start=1)
    ]
    return build_setlist_booklet_pdf(
        title=setlist.title,
        poste_label=dict(PartPoste.choices).get(poste, poste),
        date_label=_event_date_label(setlist),
        slots=slots,
    )

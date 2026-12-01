"""Helpers PDF : fusion d’images, extraction de plages et livrets de setlist."""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

from django.core.files.base import ContentFile


def images_to_pdf_bytes(image_paths: list[str | Path]) -> bytes:
    """Fusionne des images (JPG/PNG) en un seul PDF."""
    from PIL import Image

    if not image_paths:
        raise ValueError("Aucune image à convertir.")

    pages: list[Image.Image] = []
    for path in image_paths:
        img = Image.open(path)
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")
        elif img.mode != "RGB":
            img = img.convert("RGB")
        pages.append(img)

    buf = io.BytesIO()
    first, rest = pages[0], pages[1:]
    first.save(buf, format="PDF", save_all=True, append_images=rest)
    for img in pages:
        img.close()
    return buf.getvalue()


def extract_pdf_pages_bytes(source_path: str | Path, start: int, end: int) -> bytes:
    """
    Extrait les pages [start, end] (1-indexées, inclusives) d’un PDF.
    """
    import pikepdf

    if start < 1 or end < start:
        raise ValueError("Plage de pages invalide.")

    with pikepdf.open(source_path) as src:
        n = len(src.pages)
        if end > n:
            raise ValueError(f"Le PDF n’a que {n} page(s).")
        dst = pikepdf.Pdf.new()
        for i in range(start - 1, end):
            dst.pages.append(src.pages[i])
        buf = io.BytesIO()
        dst.save(buf)
        return buf.getvalue()


def pdf_page_count(source_path: str | Path) -> int:
    import pikepdf

    with pikepdf.open(source_path) as pdf:
        return len(pdf.pages)


def rotate_pdf_page(source_path: str | Path, page: int, degrees: int) -> int:
    """
    Tourne la page `page` (1-indexée) de `degrees` (±90 / ±180 / ±270).
    Retourne l’angle /Rotate résultant (0–359).
    """
    import pikepdf

    if page < 1:
        raise ValueError("Numéro de page invalide.")
    if degrees % 90 != 0 or degrees == 0:
        raise ValueError("Rotation invalide (multiples de ±90°).")

    path = Path(source_path)
    tmp = path.with_name(path.stem + ".rotating.pdf")
    try:
        with pikepdf.open(path) as pdf:
            n = len(pdf.pages)
            if page > n:
                raise ValueError(f"Le PDF n’a que {n} page(s).")
            pg = pdf.pages[page - 1]
            pg.rotate(degrees, relative=True)
            new_angle = int(pg.get("/Rotate", 0) or 0) % 360
            pdf.save(tmp)
        tmp.replace(path)
        return new_angle
    except Exception:
        if tmp.is_file():
            tmp.unlink(missing_ok=True)
        raise


def render_pdf_page_jpeg(
    source_path: str | Path,
    page: int,
    *,
    max_width: int = 720,
    quality: int = 72,
) -> bytes:
    """
    Rasterise la page `page` (1-indexée) en JPEG.
    `max_width` borne la largeur pour les miniatures / aperçu.
    """
    import fitz

    if page < 1:
        raise ValueError("Numéro de page invalide.")
    if max_width < 64:
        max_width = 64

    doc = fitz.open(source_path)
    try:
        if page > doc.page_count:
            raise ValueError(f"Le PDF n’a que {doc.page_count} page(s).")
        pg = doc.load_page(page - 1)
        rect = pg.rect
        scale = max_width / float(rect.width) if rect.width else 1.0
        if scale > 2.0:
            scale = 2.0
        pix = pg.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        # PyMuPDF: quality via output params when available
        try:
            return pix.tobytes("jpeg", jpg_quality=quality)
        except TypeError:
            return pix.tobytes("jpeg")
    finally:
        doc.close()


def content_file_from_bytes(data: bytes, filename: str) -> ContentFile:
    return ContentFile(data, name=filename)


@dataclass(frozen=True)
class BookletPdf:
    """PDF assemblé, ou ``data is None`` s’il n’y a aucune page de musique."""

    data: bytes | None
    included: int
    missing: int
    unreadable: int


_DEJAVU = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
_DEJAVU_BOLD = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
_PAGE_W = 595.28
_PAGE_H = 841.89
_MARGIN_X = 56.0
_MARGIN_TOP = 64.0
_MARGIN_BOTTOM = 56.0
_TEXT = (0.12, 0.12, 0.14)
_MUTED = (0.38, 0.38, 0.42)


def _pdf_line(text: str, *, unicode_ok: bool) -> str:
    cleaned = " ".join((text or "").replace("\x00", " ").split())
    if unicode_ok:
        return cleaned
    return cleaned.encode("latin-1", "replace").decode("latin-1")


def _wrap_line(text: str, font, size: float, width: float) -> list[str]:
    if not text:
        return []
    words = text.split(" ")
    lines: list[str] = []
    current = ""
    for word in words:
        trial = word if not current else f"{current} {word}"
        if font.text_length(trial, fontsize=size) <= width:
            current = trial
            continue
        if current:
            lines.append(current)
        current = word
    if current:
        lines.append(current)
    return lines


def _booklet_meta(date_label: str, included: int, missing: int) -> str:
    word = "partition" if included == 1 else "partitions"
    parts = [p for p in (date_label.strip(), f"{included} {word}") if p]
    if missing:
        mword = "manquante" if missing == 1 else "manquantes"
        parts.append(f"{missing} {mword}")
    return " · ".join(parts)


def _outline_label(number: int, title: str) -> str:
    label = f"{number}. {title}".strip()
    if len(label) > 180:
        return label[:177].rstrip() + "..."
    return label


def _cover_pdf_bytes(
    title: str,
    poste_label: str,
    meta: str,
    rows: list[tuple[str, bool]],
) -> bytes:
    """Page(s) de garde A4 : titre, poste, liste ordonnée des morceaux."""
    import fitz

    unicode_ok = _DEJAVU.is_file()
    bold_ok = unicode_ok and _DEJAVU_BOLD.is_file()
    measure = fitz.Font(fontfile=str(_DEJAVU)) if unicode_ok else fitz.Font("helv")
    measure_bold = (
        fitz.Font(fontfile=str(_DEJAVU_BOLD))
        if bold_ok
        else (measure if unicode_ok else fitz.Font("hebo"))
    )
    width = _PAGE_W - 2 * _MARGIN_X

    blocks: list[tuple[str, float, bool, tuple[float, float, float], float]] = [
        (_pdf_line(title, unicode_ok=unicode_ok) or "Setlist", 20, True, _TEXT, 8),
        (_pdf_line(poste_label, unicode_ok=unicode_ok), 14, False, _TEXT, 6),
    ]
    if meta:
        blocks.append((_pdf_line(meta, unicode_ok=unicode_ok), 11, False, _MUTED, 16))
    for text, muted in rows:
        blocks.append(
            (
                _pdf_line(text, unicode_ok=unicode_ok),
                12,
                False,
                _MUTED if muted else _TEXT,
                4,
            )
        )

    doc = fitz.open()

    def prepare(page):
        if unicode_ok:
            page.insert_font(fontname="joy", fontfile=str(_DEJAVU))
            if bold_ok:
                page.insert_font(fontname="joyb", fontfile=str(_DEJAVU_BOLD))
        return page

    page = prepare(doc.new_page(width=_PAGE_W, height=_PAGE_H))
    y = _MARGIN_TOP

    def new_page():
        nonlocal page, y
        page = prepare(doc.new_page(width=_PAGE_W, height=_PAGE_H))
        y = _MARGIN_TOP

    for text, size, bold, color, gap in blocks:
        if not text:
            y += gap
            continue
        face = measure_bold if bold else measure
        if bold and (bold_ok or not unicode_ok):
            fontname = "joyb" if bold_ok else "hebo"
        else:
            fontname = "joy" if unicode_ok else "helv"
        for line in _wrap_line(text, face, size, width):
            if y + size > _PAGE_H - _MARGIN_BOTTOM:
                new_page()
            baseline = y + size
            page.insert_text(
                (_MARGIN_X, baseline),
                line,
                fontname=fontname,
                fontsize=size,
                color=color,
            )
            y = baseline + size * 0.45
        y += gap

    if unicode_ok:
        try:
            doc.subset_fonts()
        except Exception:
            pass
    try:
        return doc.tobytes(garbage=4, deflate=True)
    finally:
        doc.close()


def build_setlist_booklet_pdf(
    *,
    title: str,
    poste_label: str,
    date_label: str = "",
    slots: list[tuple[int, str, Path | None, str]],
) -> BookletPdf:
    """
    Assemble les PDF d’un poste.

    ``slots`` : (numéro, titre, chemin ou None, motif si absent).
    Les fichiers illisibles restent sur la page de garde, sans être fusionnés.
    """
    import pikepdf

    sources: list = []
    try:
        included: list[tuple[int, str, object]] = []
        rows: list[tuple[str, bool]] = []
        missing = 0
        unreadable = 0
        for number, raw_title, path, reason in slots:
            part_title = (raw_title or "Morceau").replace("\x00", "").strip() or "Morceau"
            if path is None:
                missing += 1
                why = (reason or "partition manquante").strip() or "partition manquante"
                rows.append((f"{number}. {part_title} — {why}", True))
                continue
            try:
                src = pikepdf.open(path)
            except Exception:
                unreadable += 1
                missing += 1
                rows.append((f"{number}. {part_title} — fichier illisible", True))
                continue
            sources.append(src)
            if len(src.pages) < 1:
                unreadable += 1
                missing += 1
                rows.append((f"{number}. {part_title} — fichier illisible", True))
                continue
            included.append((number, part_title, src))
            rows.append((f"{number}. {part_title}", False))

        if not included:
            return BookletPdf(None, 0, missing, unreadable)

        cover = pikepdf.open(
            io.BytesIO(
                _cover_pdf_bytes(
                    title or "Setlist",
                    poste_label,
                    _booklet_meta(date_label, len(included), missing),
                    rows,
                )
            )
        )
        sources.append(cover)
        dst = pikepdf.Pdf.new()
        sources.append(dst)
        dst.pages.extend(cover.pages)
        cursor = len(dst.pages)
        outline_items = []
        for number, part_title, src in included:
            outline_items.append(
                pikepdf.OutlineItem(_outline_label(number, part_title), cursor)
            )
            n_pages = len(src.pages)
            dst.pages.extend(src.pages)
            cursor += n_pages
        with dst.open_outline() as outline:
            for item in outline_items:
                outline.root.append(item)
        try:
            dst.docinfo["/Title"] = f"{title} — {poste_label}"
        except Exception:
            pass
        buf = io.BytesIO()
        dst.save(buf)
        return BookletPdf(buf.getvalue(), len(included), missing, unreadable)
    finally:
        for src in sources:
            src.close()

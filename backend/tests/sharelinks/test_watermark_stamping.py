"""How the watermark is applied to a PDF's pages.

The visual result is covered elsewhere; these tests are about the shape of the
output file, because stamping every page with its own copy of the watermark's
drawing operators inflates a large deck several-fold.
"""
import os
import re
import shutil
import subprocess
from io import BytesIO
from unittest.mock import MagicMock, patch

import pytest
from django.conf import settings
from django.test import RequestFactory
from pypdf import PdfReader
from pypdf.generic import DictionaryObject, IndirectObject, NameObject
from reportlab.lib import colors
from reportlab.pdfgen import canvas

from sharelinks.views import (
    _REGISTERED_PDF_WATERMARK_FONTS,
    _generate_watermarked_pdf,
    _get_pdf_watermark_font_name,
)


def build_pdf(pages=3, text="the quick brown fox", mediabox_origin=(0, 0), dirty_state=False,
              lines=1, compressed=True):
    """
    A small multi-page PDF with a real text layer.

    `lines` controls how much content stream each page carries, which is what
    compression acts on; a one-line page is mostly incompressible structure.

    reportlab compresses by default. `compressed=False` produces the kind of
    input that gains most from the optimization pass.
    """
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792), pageCompression=1 if compressed else 0)
    for i in range(pages):
        c.setFont("Helvetica", 11)
        for line in range(lines):
            c.drawString(72, 720 - line * 15, f"Page {i + 1} line {line}: {text}")
        if dirty_state:
            # Leave a transform active when the page's content stream ends.
            c.saveState()
            c.translate(300, 300)
            c.setFillColor(colors.red)
            c.rect(0, 0, 40, 40, fill=1)
        c.showPage()
    c.save()
    data = buf.getvalue()

    if mediabox_origin != (0, 0):
        from pypdf import PdfWriter

        ox, oy = mediabox_origin
        reader, writer = PdfReader(BytesIO(data)), PdfWriter()
        for page in reader.pages:
            page.mediabox.lower_left = (ox, oy)
            page.mediabox.upper_right = (ox + 612, oy + 792)
            writer.add_page(page)
        out = BytesIO()
        writer.write(out)
        data = out.getvalue()
    return data


@pytest.fixture
def stamp(db):
    """Run the real generator over an in-memory source PDF."""
    def _stamp(source_bytes, watermark_text="Confidential {{email}}", viewer_email="viewer@example.com"):
        document = MagicMock()
        document.type = 'pdf'
        document.name = "Deck.pdf"
        version = MagicMock()
        version.original_storage_key = "path/to/original.pdf"
        version.file_size = len(source_bytes)

        response = MagicMock()
        response.raise_for_status.return_value = None
        response.content = source_bytes

        request = RequestFactory().get('/', REMOTE_ADDR='203.0.113.7')
        with patch('sharelinks.views.fileserver_client.generate_download_url', return_value="/x"), \
             patch('sharelinks.views.requests.get', return_value=response):
            return _generate_watermarked_pdf(
                document, version, watermark_text, request, viewer_email
            ).getvalue()
    return _stamp


def watermark_refs(reader):
    """The indirect references each page uses for a watermark form XObject."""
    refs = []
    for page in reader.pages:
        xobjects = page.get(NameObject("/Resources"), DictionaryObject()).get_object().get(
            NameObject("/XObject")
        )
        if xobjects is None:
            continue
        for name, ref in xobjects.get_object().items():
            obj = ref.get_object()
            if obj.get("/Subtype") == "/Form":
                refs.append((name, ref))
    return refs


@pytest.mark.django_db
class TestWatermarkStamping:

    def test_all_pages_share_a_single_watermark_object(self, stamp):
        """
        The whole point: one form stored once, invoked per page. Per-page copies
        are what make a 39-page deck balloon.
        """
        reader = PdfReader(BytesIO(stamp(build_pdf(pages=5))))

        refs = watermark_refs(reader)
        assert len(refs) == 5, "every page should carry a watermark form"
        targets = {(r.idnum, r.generation) for _, r in refs}
        assert len(targets) == 1, f"expected one shared object, got {len(targets)}"

    def test_the_watermark_form_is_a_valid_reusable_xobject(self, stamp):
        reader = PdfReader(BytesIO(stamp(build_pdf(pages=2))))

        _, ref = watermark_refs(reader)[0]
        form = ref.get_object()
        assert isinstance(ref, IndirectObject)
        assert form["/Type"] == "/XObject"
        assert form["/Subtype"] == "/Form"
        # It must carry its own resources, or the font it draws with is unresolvable.
        assert "/Font" in form["/Resources"].get_object()
        bbox = [float(v) for v in form["/BBox"]]
        assert bbox == [0.0, 0.0, 612.0, 792.0]

    def test_watermark_form_font_resources_resolve_to_valid_fonts(self, stamp):
        reader = PdfReader(BytesIO(stamp(build_pdf(pages=2))))

        _, ref = watermark_refs(reader)[0]
        form = ref.get_object()
        fonts = form["/Resources"].get_object()["/Font"].get_object()
        assert len(fonts) >= 1
        for font_ref in fonts.values():
            font_obj = font_ref.get_object()
            assert font_obj.get("/Type") == "/Font"
            assert "/Producer" not in font_obj

    def test_the_source_text_layer_survives(self, stamp):
        reader = PdfReader(BytesIO(stamp(build_pdf(pages=2, text="revenue grew eleven percent"))))

        assert "revenue grew eleven percent" in reader.pages[0].extract_text()

    def test_the_watermark_names_the_viewer(self, stamp):
        """Templating still resolves, even though the text now lives in the form."""
        out = stamp(build_pdf(pages=1), watermark_text="Seen by {{email}} at {{ip-address}}")

        form = watermark_refs(PdfReader(BytesIO(out)))[0][1].get_object()
        drawn = form.get_data()
        assert b"viewer@example.com" in drawn
        assert b"203.0.113.7" in drawn

    def test_does_not_clobber_an_existing_xobject_on_the_page(self, stamp):
        """A source page may already use the name we would like for the watermark."""
        source = build_pdf(pages=1)
        # Give the page an XObject under a name the stamper might want.
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, NumberObject, ArrayObject, FloatObject

        reader, writer = PdfReader(BytesIO(source)), PdfWriter()
        page = reader.pages[0]
        decoy = DecodedStreamObject()
        decoy.set_data(b"")
        decoy[NameObject("/Type")] = NameObject("/XObject")
        decoy[NameObject("/Subtype")] = NameObject("/Form")
        decoy[NameObject("/FormType")] = NumberObject(1)
        decoy[NameObject("/BBox")] = ArrayObject([FloatObject(0)] * 4)
        decoy[NameObject("/Resources")] = DictionaryObject()
        writer.add_page(page)
        target = writer.pages[0]
        resources = target[NameObject("/Resources")].get_object()
        xobjects = DictionaryObject()
        xobjects[NameObject("/ConeshareWatermark")] = writer._add_object(decoy)
        resources[NameObject("/XObject")] = xobjects
        buf = BytesIO()
        writer.write(buf)

        out = stamp(buf.getvalue())

        forms = watermark_refs(PdfReader(BytesIO(out)))
        # Both the decoy and the real watermark must survive, under distinct names.
        names = {name for name, _ in forms}
        assert len(names) == 2, f"watermark overwrote an existing XObject: {names}"

    @pytest.mark.parametrize('dirty', [False, True])
    def test_invokes_the_form_in_a_clean_graphics_state(self, stamp, dirty):
        """
        A source page can end its content stream with transforms still open. If
        the watermark inherits one it lands somewhere other than the page.

        Depth must be exactly 1 at the `Do` — the stamper's own `q`, and nothing
        left over from the page.
        """
        out = stamp(build_pdf(pages=1, dirty_state=dirty))

        operations = PdfReader(BytesIO(out)).pages[0].get_contents().operations
        depth, depth_at_do = 0, None
        for operands, operator in operations:
            if operator == b'q':
                depth += 1
            elif operator == b'Q':
                depth -= 1
            elif operator == b'Do' and str(operands[0]).startswith('/ConeshareWatermark'):
                depth_at_do = depth

        assert depth_at_do == 1, f"watermark invoked at graphics-state depth {depth_at_do}"

    def test_failed_font_registration_is_cached_and_warns_once(self, settings, caplog):
        missing_path = "/nonexistent/path/missing-watermark-font.ttf"
        settings.WATERMARK_FONT_PATH = missing_path
        _REGISTERED_PDF_WATERMARK_FONTS.pop(missing_path, None)
        try:
            with caplog.at_level("WARNING", logger="sharelinks.views"):
                assert _get_pdf_watermark_font_name() == "Helvetica"
                assert _get_pdf_watermark_font_name() == "Helvetica"
            warnings = [
                record for record in caplog.records
                if "Could not register TTF font" in record.getMessage()
            ]
            assert len(warnings) == 1
        finally:
            _REGISTERED_PDF_WATERMARK_FONTS.pop(missing_path, None)


@pytest.mark.skipif(shutil.which('pdftoppm') is None, reason="poppler not installed")
@pytest.mark.django_db
class TestWatermarkRendersVisibly:
    """A structurally valid form is worthless if it does not actually draw."""

    def test_the_watermark_changes_what_the_page_looks_like(self, stamp):
        from pdf2image import convert_from_bytes
        from PIL import ImageChops

        source = build_pdf(pages=1)
        plain = convert_from_bytes(source, dpi=72)[0].convert('RGB')
        stamped = convert_from_bytes(stamp(source), dpi=72)[0].convert('RGB')

        assert plain.size == stamped.size
        diff = ImageChops.difference(plain, stamped)
        assert diff.getbbox() is not None, "the watermark did not render"
        # It should mark most of the page, not a single corner.
        left, top, right, bottom = diff.getbbox()
        assert (right - left) > plain.size[0] * 0.5
        assert (bottom - top) > plain.size[1] * 0.5

    def test_pdftoppm_renders_watermarked_pdf_without_stderr_errors(self, stamp, tmp_path):
        pdf_path = tmp_path / "watermarked.pdf"
        pdf_path.write_bytes(stamp(build_pdf(pages=2)))

        result = subprocess.run(
            ["pdftoppm", "-png", "-r", "72", str(pdf_path), str(tmp_path / "page")],
            capture_output=True,
            text=True,
            check=False,
        )

        assert result.returncode == 0
        assert result.stderr == ""

    def test_chinese_watermark_embeds_truetype_font_and_renders_visibly(self, stamp, tmp_path):
        if not os.path.exists(settings.WATERMARK_FONT_PATH):
            pytest.skip(f"TrueType watermark font not installed at {settings.WATERMARK_FONT_PATH}")

        from pdf2image import convert_from_bytes
        from PIL import ImageChops

        source = build_pdf(pages=1)
        out = stamp(source, watermark_text="机密文档")

        _, ref = watermark_refs(PdfReader(BytesIO(out)))[0]
        form = ref.get_object()
        fonts = [
            font_ref.get_object()
            for font_ref in form["/Resources"].get_object()["/Font"].get_object().values()
        ]
        assert any(
            font_obj.get("/Subtype") == "/TrueType" and font_obj.get("/BaseFont") != "/Helvetica"
            for font_obj in fonts
        ), f"expected embedded TrueType font, got {fonts}"

        pdf_path = tmp_path / "cjk_watermarked.pdf"
        pdf_path.write_bytes(out)

        extracted = subprocess.run(
            ["pdftotext", str(pdf_path), "-"],
            capture_output=True,
            text=True,
            check=True,
        )
        # 45-degree rotated glyphs are emitted on separate lines by pdftotext.
        for ch in "机密文档":
            assert ch in extracted.stdout

        rendered = subprocess.run(
            ["pdftoppm", "-png", "-r", "72", str(pdf_path), str(tmp_path / "cjk_page")],
            capture_output=True,
            text=True,
            check=False,
        )
        assert rendered.returncode == 0
        assert rendered.stderr == ""

        plain = convert_from_bytes(source, dpi=72)[0].convert('RGB')
        stamped = convert_from_bytes(out, dpi=72)[0].convert('RGB')
        diff = ImageChops.difference(plain, stamped)
        assert diff.getbbox() is not None, "the Chinese watermark did not render"
        left, top, right, bottom = diff.getbbox()
        assert (right - left) > plain.size[0] * 0.5
        assert (bottom - top) > plain.size[1] * 0.5


def _object_offsets(data):
    """Byte end offset of every `N 0 obj ... endobj` body in a PDF."""
    offsets = {}
    for m in re.finditer(rb'(?m)^(\d+) 0 obj\b', data):
        obj_id = int(m.group(1))
        end_match = re.search(rb'[\r\n]endobj\b', data[m.end():]) or re.search(rb'\bendobj\b', data[m.end():])
        offsets[obj_id] = m.end() + end_match.end() if end_match else m.start()
    return offsets


def _page_one_ready_at(data):
    """
    How far into the file a reader must get before page 1 is renderable,
    as a percentage, following every indirect reference page 1 depends on.
    """
    from pypdf.generic import IndirectObject

    reader = PdfReader(BytesIO(data))
    offsets = _object_offsets(data)
    seen, stack, worst = set(), [reader.pages[0].indirect_reference], 0
    while stack:
        node = stack.pop()
        if isinstance(node, IndirectObject):
            if node.idnum in seen:
                continue
            seen.add(node.idnum)
            worst = max(worst, offsets.get(node.idnum, 0))
            node = node.get_object()
        if hasattr(node, 'items'):
            for key, value in node.items():
                if key in ('/Parent', '/Annots'):
                    continue
                stack.append(value)
        elif isinstance(node, list):
            stack.extend(node)
    return worst / len(data) * 100


@pytest.mark.django_db
class TestStampedPdfIsFrontLoaded:
    """
    pdf.js renders page 1 from the front of the file. Byte-range support is
    wasted if page 1 depends on an object sitting at the far end.
    """

    def test_page_one_does_not_depend_on_the_tail_of_the_file(self, stamp):
        # Give each page realistic unique text so pages 2-40 represent a ~100 KB+
        # deck rather than a tiny stub dwarfed by the ~16 KB embedded TrueType
        # watermark font subset referenced by page 1.
        buf = BytesIO()
        c = canvas.Canvas(buf, pagesize=(612, 792), pageCompression=1)
        for p in range(40):
            c.setFont("Helvetica", 10)
            for line in range(120):
                c.drawString(
                    36,
                    750 - (line % 45) * 15,
                    f"Page {p + 1} line {line:02d} {(p * 1000 + line) * 2654435761 % 999999937:09d}",
                )
            c.showPage()
        c.save()

        out = stamp(buf.getvalue())

        ready_at = _page_one_ready_at(out)
        assert ready_at < 25, (
            f"page 1 only becomes renderable {ready_at:.1f}% into the file"
        )

    def test_page_one_ready_at_reflects_large_first_page_stream(self, stamp):
        buf = BytesIO()
        c = canvas.Canvas(buf, pagesize=(612, 792), pageCompression=1)
        c.setFont("Helvetica", 10)
        for line in range(1500):
            c.drawString(
                36 + (line % 5) * 40,
                750 - (line % 45) * 15,
                f"Unique-P1-line-{line:04d}-{line * 2654435761 % 999999937:09d}",
            )
        c.showPage()
        for p in range(4):
            c.setFont("Helvetica", 11)
            c.drawString(72, 720, f"Small page {p + 2}")
            c.showPage()
        c.save()

        out = stamp(buf.getvalue())
        ready_at = _page_one_ready_at(out)
        assert ready_at > 50, (
            f"expected large page 1 stream to push ready_at past 50%, got {ready_at:.1f}%"
        )

    def test_content_streams_are_compressed(self, stamp):
        """An uncompressed stamped deck is several times larger over the wire."""
        from pypdf.generic import NameObject

        reader = PdfReader(BytesIO(stamp(build_pdf(pages=3))))

        page = reader.pages[0]
        assert '/FlateDecode' in str(page.get(NameObject('/Contents')).get_object().get('/Filter'))
        form = watermark_refs(reader)[0][1].get_object()
        assert '/FlateDecode' in str(form.get('/Filter'))

    def test_compression_does_not_change_the_text_layer(self, stamp):
        out = stamp(build_pdf(pages=2, text="revenue grew eleven percent"))

        assert "revenue grew eleven percent" in PdfReader(BytesIO(out)).pages[0].extract_text()


@pytest.mark.django_db
class TestOptimizeWithoutWatermark:
    """
    The optimization pass is what makes a preview fast. It has to run on its own,
    not only as a side effect of stamping, or an unwatermarked preview stays slow.
    """

    def test_compresses_and_front_loads_without_adding_a_watermark(self):
        from sharelinks.views import _build_pdf_derivative

        source = build_pdf(pages=40)

        out = _build_pdf_derivative(source, resolved_watermark_text='', optimize=True)

        reader = PdfReader(BytesIO(out))
        filters = [str(p.get(NameObject('/Contents')).get_object().get('/Filter')) for p in reader.pages]
        assert all('/FlateDecode' in f for f in filters), "streams were not compressed"
        assert _page_one_ready_at(out) < 25
        assert not watermark_refs(reader), "an unwatermarked build must add no form"

    def test_leaves_the_file_smaller_when_the_source_is_uncompressed(self):
        """reportlab's default output is uncompressed, as is plenty of real input."""
        from sharelinks.views import _build_pdf_derivative

        source = build_pdf(pages=40, lines=45, compressed=False)

        out = _build_pdf_derivative(source, resolved_watermark_text='', optimize=True)

        assert len(out) < len(source) / 2

    def test_leaves_the_text_layer_intact(self):
        from sharelinks.views import _build_pdf_derivative

        source = build_pdf(pages=2, text="revenue grew eleven percent")

        out = _build_pdf_derivative(source, resolved_watermark_text='', optimize=True)

        assert "revenue grew eleven percent" in PdfReader(BytesIO(out)).pages[0].extract_text()

    def test_watermark_text_is_used_as_given(self):
        """The builder receives resolved text; it must not re-template it."""
        from sharelinks.views import _build_pdf_derivative

        out = _build_pdf_derivative(
            build_pdf(pages=1), resolved_watermark_text='Seen by amy@example.com', optimize=True
        )

        drawn = watermark_refs(PdfReader(BytesIO(out)))[0][1].get_data()
        assert b'Seen by amy@example.com' in drawn
        assert b'{{' not in drawn

"""Passport and visa photo: the arithmetic, the files and the list of
documents. The photo is never retouched: it is only cut to the frame
and stored at the size the document asks for."""
import json
import os
import random
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from app import passport_photo as pp
from app.imaging import load_image


def _photo(tmp_path, size=(3000, 4000), name="crew.jpg", gps=False, noise=False):
    if noise:
        rnd = random.Random(7)
        img = Image.frombytes("RGB", size, rnd.randbytes(size[0] * size[1] * 3))
    else:
        img = Image.linear_gradient("L").resize(size).convert("RGB")
    path = tmp_path / name
    extra = {}
    if gps:
        exif = Image.Exif()
        exif[0x0132] = "2026:12:30 10:00:00"
        exif[0x8825] = {1: "N", 2: (14.0, 35.0, 0.0), 3: "E", 4: (120.0, 58.0, 0.0)}
        extra["exif"] = exif.tobytes()
    img.save(path, quality=90, **extra)
    return str(path)


# --- the list of documents ---------------------------------------------------

def test_the_list_of_documents_has_the_right_shape():
    raw = json.loads(pp.documents_file().read_text(encoding="utf-8"))
    assert pp.check_documents(raw) == []
    docs = pp.load_documents()
    assert len(docs) >= 10
    assert len({d["id"] for d in docs}) == len(docs) and len({d["name"] for d in docs}) == len(docs)
    for d in docs:
        if pp.is_id_size(d):
            continue   # a common size: its own test below
        assert d["source"]["authority"] and d["source"]["page"] and d["source"]["url"].startswith("https://")
        assert d["checked"].split()[-1].isdigit()
        spec = pp.spec_of(d)
        assert 0.5 < spec.aspect < 1.5
        if spec.head_mm:
            assert 0 < spec.head_mm[0] <= spec.head_mm[1] < spec.height_mm


@pytest.mark.parametrize("change, word", [
    (lambda d: d.pop("source"), "source"),
    (lambda d: d["source"].update(url="http://example.com"), "https"),
    (lambda d: d.update(width_mm=-3), "width_mm"),
    (lambda d: d.update(head_mm=[40, 30]), "head_mm"),
    (lambda d: d.update(head_mm=[30, 99]), "head_mm"),
    (lambda d: d.update(checked=""), "checked"),
    (lambda d: d.update(width_mm=None, height_mm=None, head_mm=None), "size"),
    (lambda d: d.update(upload={"max_kb": 0}), "max_kb"),
    (lambda d: d.update(upload={"width_px": [500, 400], "height_px": [1, 2], "max_kb": 9}), "width_px"),
])
def test_a_wrong_entry_is_named(change, word):
    doc = {"id": "x", "name": "X", "width_mm": 35, "height_mm": 45, "head_mm": [29, 34], "background": "white",
           "note": "", "upload": None, "source": {"authority": "A", "page": "P", "url": "https://a.example"},
           "checked": "January 2027"}
    assert pp.check_documents({"documents": [doc]}) == []
    change(doc)
    problems = pp.check_documents({"documents": [doc]})
    assert problems and word in problems[0]


def test_the_text_of_an_entry_names_size_head_background_source_and_month():
    doc = next(d for d in pp.load_documents() if d["id"] == "uk-mca-seafarer")
    text = pp.describe(doc)
    for part in ("35 x 45 mm", "29 to 34 mm", "cream or light grey", "Maritime and Coastguard Agency",
                 "Seafarer Photo Form", "January 2027"):
        assert part in text
    mpa = next(d for d in pp.load_documents() if d["id"] == "singapore-mpa-coe")
    assert "400 x 514 px" in pp.describe(mpa) and "60 KB" in pp.describe(mpa)


# --- own size ------------------------------------------------------------------

def test_own_size_reads_millimetres_with_comma_or_point():
    spec = pp.own_size("35", "45,5", "29", "34")
    assert (spec.width_mm, spec.height_mm, spec.head_mm) == (35.0, 45.5, (29.0, 34.0))
    assert pp.own_size("40", "50").head_mm is None


@pytest.mark.parametrize("args", [("0", "45"), ("-35", "45"), ("abc", "45"), ("35", ""), ("35", "900"),
                                  ("3", "4"), ("35", "45", "34", "29"), ("35", "45", "30", "50"),
                                  ("35", "45", "30", ""), ("35", "45", "0", "20")])
def test_own_size_refuses_wrong_numbers_in_a_whole_sentence(args):
    with pytest.raises(pp.PassportPhotoError) as e:
        pp.own_size(*args)
    assert str(e.value).endswith(".") and len(str(e.value)) > 20


# --- millimetres to pixels, the cut -----------------------------------------

def test_millimetres_to_pixels():
    assert pp.mm_to_px(25.4, 600) == 600
    assert (pp.mm_to_px(35, 600), pp.mm_to_px(45, 600)) == (827, 1063)
    assert (pp.mm_to_px(35, 300), pp.mm_to_px(45, 300)) == (413, 531)


def test_the_frame_is_always_filled():
    aspect = 35 / 45
    left, top, right, bottom = pp.crop_box((4000, 3000), aspect, 2000, 1500, 1)
    assert (top, bottom) == (0, 3000) and right - left == pytest.approx(3000 * aspect)
    # zoom out beyond the picture is not possible: no empty corners
    assert pp.crop_box((4000, 3000), aspect, 2000, 1500, 0.2) == (left, top, right, bottom)
    # moved far out: the frame stops at the edge
    box = pp.crop_box((4000, 3000), aspect, -500, 99999, 2)
    assert box[0] == 0 and box[3] == 3000 and box[3] - box[1] == pytest.approx(1500)
    for cx, cy, zoom in [(0, 0, 1), (4000, 3000, 3.7), (123, 2900, 50), (5000, -1, 1.01)]:
        l, t, r, b = pp.crop_box((4000, 3000), aspect, cx, cy, zoom)
        assert 0 <= l < r <= 4000 and 0 <= t < b <= 3000
        assert (r - l) / (b - t) == pytest.approx(aspect)
    # a tall photo: the width fills the frame
    l, t, r, b = pp.crop_box((3000, 4000), 1.0, 1500, 2000, 1)
    assert (l, r) == (0, 3000) and b - t == pytest.approx(3000)


def test_guide_lines_show_the_allowed_head_height():
    spec = pp.own_size("35", "45", "29", "34")
    crown, chin_small, chin_large = pp.guide_lines(spec)
    assert (chin_small - crown) * 45 == pytest.approx(29)
    assert (chin_large - crown) * 45 == pytest.approx(34)
    assert 0 < crown < chin_small < chin_large < 1
    assert pp.guide_lines(pp.own_size("45", "45")) is None


def test_print_size_is_600_dpi_when_the_photo_has_the_pixels():
    spec = pp.own_size("35", "45")
    whole = (3000, 4000)
    assert pp.print_plan((0, 0, 2000, 2571), spec, whole) == (827, 1063, 600)
    # fewer pixels: no silent enlarging, the file says its real dpi
    w, h, dpi = pp.print_plan((0, 0, 620, 797), spec, whole)
    assert 300 <= dpi < 600 and w <= 620 and w == pp.mm_to_px(35, dpi)
    with pytest.raises(pp.PassportPhotoError) as e:
        pp.print_plan((0, 0, 200, 257), spec, whole)
    assert "too small" in str(e.value) and str(e.value).endswith("Zoom out, or use a larger photo.")
    with pytest.raises(pp.PassportPhotoError) as e:    # the whole photo is too small: zooming out does not help
        pp.print_plan((0, 0, 200, 257), spec, (200, 257))
    assert str(e.value).endswith(" px. Use a larger photo.") and "Zoom out" not in str(e.value)


def test_a_512_px_photo_is_told_to_be_too_small_without_zoom_out(tmp_path):
    two = pp.own_size("50.8", "50.8")
    with pytest.raises(pp.PassportPhotoError) as e:
        pp.save_results(str(tmp_path / "a.jpg"), Image.new("RGB", (512, 512)), (0, 0, 512, 512), two, "A4")
    assert str(e.value).endswith("needs at least 600 px. Use a larger photo.")
    upload = pp.Spec("file", None, None, upload={"max_kb": 240, "width_px": [600, 1200], "height_px": [600, 1200]})
    with pytest.raises(pp.PassportPhotoError) as e:
        pp.fit_upload(Image.new("RGB", (512, 512)), (100, 100, 400, 400), upload)
    assert str(e.value).endswith(" px. Use a larger photo.")
    with pytest.raises(pp.PassportPhotoError) as e:
        pp.fit_upload(Image.new("RGB", (900, 900)), (100, 100, 400, 400), upload)
    assert str(e.value).endswith("Zoom out, or use a larger photo.")


def test_a_print_between_300_and_600_dpi_is_good_and_gives_no_warning(tmp_path):
    img = Image.linear_gradient("L").resize((1110, 1110)).convert("RGB")
    done = pp.save_results(str(tmp_path / "a.jpg"), img, (0, 0, 1110, 1110), pp.own_size("50.8", "50.8"), "A4")
    assert done["notes"] == [] and "555 dpi" in done["files"][0]["text"]


# --- the file for upload -----------------------------------------------------

def test_upload_file_fits_pixels_and_kilobytes(tmp_path):
    img = load_image(_photo(tmp_path))
    spec = pp.Spec("MPA", None, None, None, {"width_px": [400, 400], "height_px": [514, 514], "max_kb": 60})
    box = pp.crop_box(img.size, spec.aspect, 1500, 2000, 1)
    made = pp.fit_upload(img, box, spec)
    assert (made["width"], made["height"]) == (400, 514) and len(made["data"]) <= 60 * 1024
    out = Image.open(BytesIO(made["data"]))
    assert out.format == "JPEG" and out.size == (400, 514)


def test_upload_file_steps_quality_down_then_size(tmp_path):
    img = load_image(_photo(tmp_path, size=(1500, 2000), noise=True))
    spec = pp.Spec("V", 33, 48, None, {"width_px": [354, 420], "height_px": [472, 560], "max_kb": 120, "min_kb": 40})
    box = pp.crop_box(img.size, spec.aspect, 750, 1000, 1)
    made = pp.fit_upload(img, box, spec)
    assert 354 <= made["width"] <= 420 and 472 <= made["height"] <= 560
    assert 40 * 1024 <= len(made["data"]) <= 120 * 1024
    assert made["quality"] < 95  # noise does not fit at the best quality


def test_upload_file_that_cannot_fit_says_so(tmp_path):
    img = load_image(_photo(tmp_path, size=(1500, 2000), noise=True))
    spec = pp.Spec("V", None, None, None, {"width_px": [400, 400], "height_px": [514, 514], "max_kb": 3})
    with pytest.raises(pp.PassportPhotoError) as e:
        pp.fit_upload(img, pp.crop_box(img.size, spec.aspect, 750, 1000, 1), spec)
    assert "3 KB" in str(e.value)
    small = load_image(_photo(tmp_path, size=(300, 380), name="small.jpg"))
    with pytest.raises(pp.PassportPhotoError) as e:
        pp.fit_upload(small, pp.crop_box(small.size, spec.aspect, 150, 190, 1), spec)
    assert "400 x 514 px" in str(e.value)


# --- the print sheet ---------------------------------------------------------

def test_sheet_counts_and_positions():
    lay = pp.sheet_layout("10 x 15 cm (4 x 6 in)", 35, 45)
    assert lay["size"] == (1800, 1200) and lay["photo"] == (413, 531)
    assert (lay["cols"], lay["rows"]) == (4, 2) and len(lay["positions"]) == 8
    a4 = pp.sheet_layout("A4", 35, 45)
    assert a4["size"] == (2480, 3508) and len(a4["positions"]) == 30
    assert len(pp.sheet_layout("10 x 15 cm (4 x 6 in)", 51, 51)["positions"]) == 2
    for lay in (lay, a4):
        w, h = lay["photo"]
        boxes = [(x, y, x + w, y + h) for x, y in lay["positions"]]
        for i, a in enumerate(boxes):
            assert a[0] >= lay["margin"] and a[1] >= lay["margin"]
            assert a[2] <= lay["size"][0] - lay["margin"] and a[3] <= lay["size"][1] - lay["margin"]
            for b in boxes[i + 1:]:  # a gap between any two photos
                apart_x = b[0] - a[2] >= lay["gap"] or a[0] - b[2] >= lay["gap"]
                apart_y = b[1] - a[3] >= lay["gap"] or a[1] - b[3] >= lay["gap"]
                assert apart_x or apart_y
        # the block of photos sits in the middle
        assert abs(boxes[0][0] - (lay["size"][0] - boxes[-1][2])) <= 1
    with pytest.raises(pp.PassportPhotoError):
        pp.sheet_layout("10 x 15 cm (4 x 6 in)", 160, 200)


def test_sheet_picture_has_the_copies_and_cut_marks():
    lay = pp.sheet_layout("10 x 15 cm (4 x 6 in)", 35, 45)
    sheet = pp.make_sheet(Image.new("RGB", (827, 1063), (200, 30, 30)), lay)
    assert sheet.size == lay["size"]
    x, y = lay["positions"][-1]
    assert sheet.getpixel((x + 5, y + 5)) == (200, 30, 30)
    assert sheet.getpixel((2, 2)) == (255, 255, 255)
    # a thin mark just outside the corner of the first photo
    x, y = lay["positions"][0]
    assert sheet.getpixel((x, y - lay["gap"] // 2)) != (255, 255, 255)


# --- the files ---------------------------------------------------------------

def test_results_are_saved_beside_the_original_without_place_and_never_over_it(tmp_path):
    path = _photo(tmp_path, gps=True)
    before = Path(path).read_bytes()
    img = load_image(path)
    doc = next(d for d in pp.load_documents() if d["id"] == "india-visa")
    spec = pp.spec_of(doc)
    box = pp.crop_box(img.size, spec.aspect, 1500, 2000, 1)
    first = pp.save_results(path, img, box, spec, "A4")
    again = pp.save_results(path, img, box, spec, "A4")
    assert Path(path).read_bytes() == before
    assert first["folder"] == tmp_path / pp.OUTPUT_SUBFOLDER
    kinds = [f["kind"] for f in first["files"]]
    assert kinds == ["print", "upload", "sheet"]
    paths = [f["path"] for f in first["files"]] + [f["path"] for f in again["files"]]
    assert len(set(paths)) == 6 and all(p.parent == first["folder"] and p.suffix == ".jpg" for p in paths)
    for p in paths:
        data = p.read_bytes()
        assert b"Exif" not in data and b"GPS" not in data and b"xmp" not in data.lower()
        assert not Image.open(p).getexif()
    printed = Image.open(paths[0])
    assert printed.size == (1205, 1205) and printed.info["dpi"] == (600, 600)
    upload = paths[1]
    assert 10 * 1024 <= upload.stat().st_size <= 300 * 1024
    assert Image.open(paths[2]).size == (2480, 3508) and Image.open(paths[2]).info["dpi"] == (300, 300)
    from app import output_paths
    assert all(output_paths.is_own_file(p) for p in paths)


def test_a_document_with_a_file_only_makes_no_print_and_no_sheet(tmp_path):
    path = _photo(tmp_path)
    img = load_image(path)
    spec = pp.spec_of(next(d for d in pp.load_documents() if d["id"] == "singapore-mpa-coe"))
    done = pp.save_results(path, img, pp.crop_box(img.size, spec.aspect, 1500, 2000, 1), spec, "A4")
    assert [f["kind"] for f in done["files"]] == ["upload"]
    assert Image.open(done["files"][0]["path"]).size == (400, 514)


def test_upload_that_cannot_be_made_is_told_and_the_print_is_still_saved(tmp_path):
    path = _photo(tmp_path, size=(900, 1200), noise=True)
    img = load_image(path)
    spec = pp.Spec("Test", 35, 45, None, {"width_px": [827, 827], "height_px": [1063, 1063], "max_kb": 5})
    done = pp.save_results(path, img, pp.crop_box(img.size, spec.aspect, 450, 600, 1), spec, "A4")
    assert [f["kind"] for f in done["files"]] == ["print", "sheet"]
    assert any("5 KB" in n for n in done["notes"])
    assert not [p for p in done["folder"].iterdir() if p.stat().st_size == 0]  # no empty file left


def test_a_tiny_photo_is_refused_and_leaves_no_file(tmp_path):
    path = _photo(tmp_path, size=(200, 260))
    img = load_image(path)
    spec = pp.own_size("35", "45")
    with pytest.raises(pp.PassportPhotoError):
        pp.save_results(path, img, pp.crop_box(img.size, spec.aspect, 100, 130, 1), spec, "A4")
    folder = tmp_path / pp.OUTPUT_SUBFOLDER
    assert not folder.exists() or not list(folder.iterdir())


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="folder rights are tested on Linux as a plain user")
def test_a_folder_that_cannot_be_written_gives_a_plain_message(tmp_path):
    locked = tmp_path / "cd"
    locked.mkdir()
    path = _photo(locked)
    img = load_image(path)
    locked.chmod(0o555)
    try:
        spec = pp.own_size("35", "45")
        with pytest.raises(pp.PassportPhotoError) as e:
            pp.save_results(path, img, pp.crop_box(img.size, spec.aspect, 1500, 2000, 1), spec, "A4")
        assert "cannot be written" in str(e.value)
    finally:
        locked.chmod(0o755)


def test_a_sideways_phone_photo_is_turned_upright(tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6
    p = tmp_path / "side.jpg"
    Image.new("RGB", (400, 300), "white").save(p, exif=exif.tobytes())
    assert load_image(str(p)).size == (300, 400)


# --- ID photo sizes ------------------------------------------------------------

def test_id_photo_sizes_are_a_group_of_their_own_without_a_source():
    docs = pp.load_documents()
    ids = [d for d in docs if d.get("group") == "id"]
    assert [(d["name"], d["width_mm"], d["height_mm"]) for d in ids] == [
        ("1 x 1 inch ID photo", 25.4, 25.4), ("2 x 2 inch ID photo", 50.8, 50.8),
        ("Passport size 35 x 45 mm (general)", 35, 45)]
    assert docs[-3:] == ids   # after the documents of the authorities
    for d in ids:
        assert "source" not in d and not d.get("head_mm") and not d.get("upload")
        assert pp.guide_lines(pp.spec_of(d)) is None
        text = pp.describe(d)
        assert pp.ID_SIZE_LINE in text and "Source" not in text and "Checked" not in text
    assert pp.ID_SIZE_LINE == "A common size. Ask the office that wants the photo for its own rules."
    assert all("source" in d for d in docs if d.get("group") != "id")


def test_an_id_size_with_a_source_or_a_document_without_one_is_named():
    ok = {"id": "a", "name": "A", "group": "id", "width_mm": 25.4, "height_mm": 25.4}
    assert pp.check_documents({"documents": [ok]}) == []
    bad = dict(ok, source={"authority": "A", "page": "P", "url": "https://a.example"})
    assert "source" in pp.check_documents({"documents": [bad]})[0]
    assert "head_mm" in pp.check_documents({"documents": [dict(ok, head_mm=[10, 12])]})[0]
    assert "group" in pp.check_documents({"documents": [dict(ok, group="other")]})[0]
    assert "width_mm" in pp.check_documents({"documents": [dict(ok, width_mm=None)]})[0]


def test_id_photos_print_at_600_dpi_and_fill_the_sheets(tmp_path):
    one = pp.spec_of(next(d for d in pp.load_documents() if d["name"] == "1 x 1 inch ID photo"))
    two = pp.spec_of(next(d for d in pp.load_documents() if d["name"] == "2 x 2 inch ID photo"))
    assert pp.print_plan((0, 0, 3000, 3000), one, (3000, 3000)) == (600, 600, 600)
    assert pp.print_plan((0, 0, 3000, 3000), two, (3000, 3000)) == (1200, 1200, 600)
    count = lambda sheet, s: len(pp.sheet_layout(sheet, s.width_mm, s.height_mm)["positions"])
    assert (count("10 x 15 cm (4 x 6 in)", one), count("A4", one)) == (15, 70)
    assert (count("10 x 15 cm (4 x 6 in)", two), count("A4", two)) == (2, 15)
    path = _photo(tmp_path)
    img = load_image(path)
    done = pp.save_results(path, img, pp.crop_box(img.size, 1.0, 1500, 2000, 1), one, "A4")
    assert [f["kind"] for f in done["files"]] == ["print", "sheet"]
    assert Image.open(done["files"][0]["path"]).size == (600, 600)


# --- United States and Australia (HQ, 1 January 2027) ---------------------------

def _doc(doc_id):
    return next(d for d in pp.load_documents() if d["id"] == doc_id)


def test_united_states_and_australia_are_in_the_list_and_japan_is_not():
    ids = {d["id"] for d in pp.load_documents()}
    assert {"us-visa", "us-passport", "us-passport-file", "australia-passport"} <= ids
    assert not any("japan" in i for i in ids)
    assert _doc("china-visa")["upload"] is None


def test_us_visa_is_measured_from_the_hair_and_has_an_eye_band_and_no_upload_limits():
    doc = _doc("us-visa")
    spec = pp.spec_of(doc)
    assert (spec.width_mm, spec.height_mm) == (50.8, 50.8) and spec.upload is None
    assert 25.4 <= spec.head_mm[0] < spec.head_mm[1] <= 34.925     # 1 to 1 3/8 inch
    assert 28.575 <= spec.eyes_mm[0] < spec.eyes_mm[1] <= 34.925   # 1 1/8 to 1 3/8 inch from the bottom
    text = pp.describe(doc)
    assert "top of the hair to the chin" in text and "from the bottom" in text
    assert "For the upload, go by the limits on the form itself." in text
    assert "File for upload" not in text and "9 FAM 303.6-2(A)(1)" in text
    assert pp.top_line_name(spec) == "Top of hair"
    high, low = pp.eye_lines(spec)
    crown, chin_small, _ = pp.guide_lines(spec)
    assert (1 - high) * 50.8 == pytest.approx(spec.eyes_mm[1]) and (1 - low) * 50.8 == pytest.approx(spec.eyes_mm[0])
    assert crown < high < low < chin_small      # the band lies clear of the other lines


def test_us_passport_is_measured_from_the_head_not_the_hair():
    doc = _doc("us-passport")
    spec = pp.spec_of(doc)
    assert (spec.width_mm, spec.height_mm) == (50.8, 50.8) and spec.eyes_mm is None
    assert 25.4 <= spec.head_mm[0] < spec.head_mm[1] <= 34.925
    text = pp.describe(doc)
    assert "top of the head, not the hair, to the chin" in text
    assert "8 FAM 402.1-2" in text and "be.usembassy.gov/photos" in text
    assert pp.top_line_name(spec) == "Top of head" and pp.eye_lines(spec) is None


def test_us_passport_file_is_square_600_to_1200_px_and_240_kb():
    doc = _doc("us-passport-file")
    spec = pp.spec_of(doc)
    assert not spec.has_print and spec.aspect == 1
    assert spec.upload["width_px"] == spec.upload["height_px"] == [600, 1200] and spec.upload["max_kb"] == 240
    assert spec.upload["max_compression"] == 20
    text = pp.describe(doc)
    assert "600 to 1200 px" in text and "240 KB" in text and "20:1" in text


def test_australia_has_one_size_inside_the_range_and_the_inkjet_rule():
    doc = _doc("australia-passport")
    spec = pp.spec_of(doc)
    assert 35 <= spec.width_mm <= 40 and 45 <= spec.height_mm <= 50 and spec.head_mm == (32.0, 36.0)
    assert "35 to 40 mm" in doc["note"] and "45 to 50 mm" in doc["note"]
    rule = pp.print_rule(doc)
    assert "inkjet" in rule and "dye sublimation" in rule and "200 gsm" in rule
    assert pp.print_rule(_doc("uk-passport")) == ""
    assert "passports.gov.au/help/passport-photos" in doc["source"]["url"]


@pytest.mark.parametrize("change, word", [
    (lambda d: d.update(head_top="ear"), "head_top"),
    (lambda d: d.update(eyes_mm=[30, 60]), "eyes_mm"),
    (lambda d: d.update(print_rule=5), "print_rule"),
    (lambda d: d.update(upload={"max_kb": 240, "max_compression": 0.5}), "max_compression"),
    (lambda d: d.update(also_source={"authority": "A"}), "also_source"),
])
def test_a_wrong_new_field_is_named(change, word):
    doc = {"id": "x", "name": "X", "width_mm": 35, "height_mm": 45, "head_mm": [29, 34], "background": "white",
           "source": {"authority": "A", "page": "P", "url": "https://example.org/p"}, "checked": "January 2027"}
    change(doc)
    problems = pp.check_documents({"documents": [doc]})
    assert problems and word in problems[0]


def test_the_us_passport_file_is_never_compressed_more_than_20_to_1(tmp_path):
    spec = pp.spec_of(_doc("us-passport-file"))
    rnd = random.Random(7)
    # a busy picture: much detail, so 1200 px does not go under 240 KB
    busy = Image.frombytes("RGB", (300, 300), rnd.randbytes(300 * 300 * 3)).resize((2400, 2400), Image.BICUBIC)
    made = pp.fit_upload(busy, (0, 0, 2400, 2400), spec)
    assert made["width"] == made["height"] and 600 <= made["width"] <= 1200
    assert made["width"] * made["height"] * 3 / 20 <= len(made["data"]) <= 240 * 1024
    out = Image.open(BytesIO(made["data"]))
    assert out.format == "JPEG" and out.mode == "RGB" and out.size == (made["width"], made["height"])
    # a flat picture cannot be stored that large: refused in words, no file
    flat = Image.new("RGB", (2400, 2400), (240, 240, 240))
    with pytest.raises(pp.PassportPhotoError, match="20:1"):
        pp.fit_upload(flat, (0, 0, 2400, 2400), spec)

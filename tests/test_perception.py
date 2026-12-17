import numpy as np

from conftest import add_dialog, make_scene, teach_scenes
from hmai.perception.detectors import ChangeDetector, DialogDetector, TemplateMatcher
from hmai.perception.ocr import parse_clock, parse_date, parse_money
from hmai.perception.perceiver import Perceiver
from hmai.perception.signature import SignatureLibrary, safe_label, signature

ROI = [0.03, 0.62, 0.97, 0.98]


def test_signature_is_unit_and_self_similar():
    img = make_scene("farm", 1)
    s = signature(img)
    assert abs(np.linalg.norm(s) - 1) < 1e-4
    assert float(s @ signature(img)) > 0.999


def test_library_classifies_known_scenes(tmp_path):
    teach_scenes(tmp_path)
    lib = SignatureLibrary(tmp_path)
    for kind in ("farm", "barn", "house"):
        label, conf, ranked = lib.classify(make_scene(kind, seed=7), threshold=0.8, margin=0.015)
        assert label == kind, ranked
        assert conf > 0.8


def test_library_rejects_unfamiliar_image(tmp_path):
    teach_scenes(tmp_path)
    lib = SignatureLibrary(tmp_path)
    label, conf, _ = lib.classify(make_scene("noise", seed=3), threshold=0.8, margin=0.015)
    assert label == "unknown"


def test_library_add_persists(tmp_path):
    lib = SignatureLibrary(tmp_path)
    assert lib.empty
    lib.add("Farm Field!", make_scene("farm", 1))
    assert SignatureLibrary(tmp_path).label_names() == ["farm_field_"]
    assert safe_label(" Barn ") == "barn"


def test_dialog_heuristic_detects_box_with_text():
    det = DialogDetector(ROI, None, True)
    present, conf = det.detect(add_dialog(make_scene("farm", 2)))
    assert present and 0 < conf <= DialogDetector.HEURISTIC_MAX_CONF
    absent, _ = det.detect(make_scene("farm", 2))
    assert not absent


def test_dialog_learned_overrides_heuristic(tmp_path):
    from hmai.perception.detectors import crop_norm

    lib = SignatureLibrary(tmp_path)
    for i in range(3):
        lib.add("dialog", crop_norm(add_dialog(make_scene("farm", i)), ROI)[0])
        lib.add("no_dialog", crop_norm(make_scene("farm", i), ROI)[0])
    det = DialogDetector(ROI, lib, True, learned_threshold=0.8)
    present, conf = det.detect(add_dialog(make_scene("farm", 9)))
    assert present and conf > 0.6


def test_template_matcher_finds_patch(tmp_path):
    import cv2

    img = make_scene("house", 4)
    patch = img[60:200, 60:200].copy()
    cv2.imwrite(str(tmp_path / "window__1.png"), patch)
    found = TemplateMatcher(tmp_path, threshold=0.8).match(img)
    assert found and found[0].label == "window" and found[0].confidence > 0.9


def test_crop_removes_pillarbox_and_pcsx2_bars():
    import cv2

    from hmai.capture.screen import crop_black_borders

    frame = np.zeros((1009, 2560, 3), np.uint8)  # layout real observado: 2560x1009
    frame[:21] = (51, 51, 51)                    # barra de menu do Qt
    cv2.putText(frame, "Sistema  Configuracoes", (10, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (230, 230, 230), 1)
    frame[987:] = (51, 51, 51)                   # barra de status
    frame[21:987, 636:1924] = (220, 120, 60)     # jogo 4:3 (céu azul)
    assert crop_black_borders(frame) == (636, 21, 1924, 987)
    assert crop_black_borders(np.zeros((480, 640, 3), np.uint8)) is None  # cena escura: mantém recorte anterior


def test_change_detector():
    cd = ChangeDetector()
    a, b = make_scene("farm", 1), make_scene("barn", 1)
    assert cd.update(a) == 1.0
    assert cd.update(a) < 0.01
    assert cd.update(b) > 0.1


def test_ocr_parsers():
    assert parse_clock("6:30 AM") == 390
    assert parse_clock("12:05 am") == 5
    assert parse_clock("7:15 PM") == 19 * 60 + 15
    assert parse_clock("18.40") == 18 * 60 + 40
    assert parse_clock("99:99") is None
    assert parse_money("1,250 G") == 1250
    assert parse_money("no digits") is None
    assert parse_date("Spring 3") == ("spring", 3)
    assert parse_date("Fall 10") == ("autumn", 10)
    assert parse_date("hello") == (None, None)


def test_perceiver_end_to_end(cfg, project):
    teach_scenes(project / "data" / "templates" / "scenes")
    p = Perceiver(cfg)
    obs = p.perceive(make_scene("barn", 11))
    assert obs.scene == "barn" and not obs.is_black
    black = p.perceive(np.zeros((480, 640, 3), np.uint8))
    assert black.is_black
    dlg = p.perceive(add_dialog(make_scene("farm", 12)))
    assert dlg.dialog

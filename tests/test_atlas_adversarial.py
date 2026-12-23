"""PiAtlas13 adversarial battery — independent challenge of the Cypher/OpenCinema integration.

Assigned challenges: A1/A4 relabel, coherent metadata remap, valid wrong-actor PNG,
hotswaps, missing source images, actual frame PTS, gen2 round-trips.
Plus: strict/lenient compiler agreement, boundary ownership, container attacks,
pixel-level verification independence.

Everything runs in isolated temp dirs. No network, no uploads, no original edits.
"""
import base64
import copy
import json
import subprocess
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from backend.opencinema.cypher_contract import (
    IDS, LABELS, OPS, PI_REFERENCE_SHA256, validate_source, verify_binding,
)
from backend.opencinema.cypher_evidence import verify_container, verify_reference_render, expected_cell_at
from backend.opencinema.cypher_import import append_cypher_scene
from backend.opencinema.expression import compile_cypher, cell_at
from backend.opencinema.schema import normalize_scene_language, MovieProject

ROOT = Path(__file__).resolve().parents[1]


def make_bundle(cues_spec=None, mutate=None):
    cells = {}
    for i, cell in enumerate(IDS):
        y, x = divmod(i, 4)
        cells[cell] = dict(id=cell, row=y, col=x, x=x * 256, y=y * 256, w=256, h=256,
                           label=LABELS[i], op=OPS[i], hotswapped=False)
    if cues_spec is None:
        cues_spec = [("A1", 120), ("A2", 40), ("A3", 60), ("A2", 40), ("A1", 160),
                     ("B2", 160), ("B3", 120), ("C1", 120), ("D2", 120), ("D3", 100),
                     ("D1", 100), ("A1", 200)]
    cues, clock = [], 0
    for cell, duration in cues_spec:
        c = cells[cell]
        cues.append(dict(cellId=cell, startMs=clock, durationMs=duration,
                         cropRect=[c[k] for k in ("x", "y", "w", "h")], label=c["label"]))
        clock += duration
    code = " ".join(f"{c['cellId']}:{c['durationMs']}" for c in cues)
    bundle = dict(schema_version="1.0-flipbook-cypher-project-bundle", tts_script="Adversarial fixture.",
                  filter_config={"paddingRatio": 0.1}, zero_vision_blueprint=None,
                  cypher_sequence=dict(cypher=code, total_duration_ms=clock, step_count=len(cues), timeline=cues),
                  sprite_manifest=dict(schema_version="1.0-flipbook-sprite-cypher",
                                       grid=dict(rows=4, cols=4, cell_size_px=256, atlas_width_px=1024,
                                                 atlas_height_px=1024),
                                       active_cypher=code, cells=cells))
    if mutate:
        mutate(bundle)
    return bundle


def wrong_actor_png(tmp_path):
    """A perfectly valid 4x4 RGBA atlas that is NOT the pinned Pi reference."""
    image = Image.new("RGBA", (1024, 1024), (200, 30, 30, 255))
    buf = tmp_path / "wrong-actor.png"
    image.save(buf)
    return buf.read_bytes()


@pytest.fixture
def movie():
    atlas = (ROOT / "pilot/assets/pi-256.png").read_bytes()
    return dict(schema_version="opencinema/v1", project_id="adv-native", fps=25, title="Adversarial production",
                characters=[dict(id="pi", name="Pi", base_position=[0, 0, 0],
                                 expression_atlas=dict(png="data:image/png;base64," + base64.b64encode(atlas).decode()))],
                objects=[], scenes=[dict(id="S01", duration=1.0, world=dict(environment="gray_asset_stage"),
                                         camera=dict(target="pi", move_id="static_shot"))])


def import_json(movie, bundle):
    return append_cypher_scene(movie, json.dumps(bundle), "pi")


# ---------- contract semantics ----------

def test_a1_a4_relabel_rejected(movie):
    """Assigned: A1/A4 relabel — even with timeline kept consistent."""
    def mutate(b):
        b["sprite_manifest"]["cells"]["A1"]["label"] = LABELS[3]
        b["sprite_manifest"]["cells"]["A4"]["label"] = LABELS[0]
        for cue in b["cypher_sequence"]["timeline"]:
            cue["label"] = b["sprite_manifest"]["cells"][cue["cellId"]]["label"]
    with pytest.raises(ValueError, match="Unapproved semantic"):
        import_json(movie, make_bundle(mutate=mutate))


def test_coherent_metadata_remap_rejected(movie):
    """Assigned: coherent remap — ops, labels AND geometry rotated consistently."""
    def mutate(b):
        ops = [b["sprite_manifest"]["cells"][c]["op"] for c in IDS]
        labels = [b["sprite_manifest"]["cells"][c]["label"] for c in IDS]
        for i, c in enumerate(IDS):
            b["sprite_manifest"]["cells"][c]["op"] = ops[(i + 1) % 16]
            b["sprite_manifest"]["cells"][c]["label"] = labels[(i + 1) % 16]
        for cue in b["cypher_sequence"]["timeline"]:
            cue["label"] = b["sprite_manifest"]["cells"][cue["cellId"]]["label"]
    with pytest.raises(ValueError, match="Unapproved semantic"):
        import_json(movie, make_bundle(mutate=mutate))


def test_valid_wrong_actor_png_rejected(movie, tmp_path):
    """Assigned: a valid 4x4 atlas of the wrong actor must not bind."""
    bad = wrong_actor_png(tmp_path)
    movie["characters"][0]["expression_atlas"]["png"] = (
        "data:image/png;base64," + base64.b64encode(bad).decode())
    with pytest.raises(ValueError, match="approved Pi reference atlas"):
        import_json(movie, make_bundle())


def test_hotswap_flag_rejected_even_coherent(movie):
    """Assigned: hotswaps — hotswapped=true rejected even when everything else consistent."""
    def mutate(b):
        b["sprite_manifest"]["cells"]["B2"]["hotswapped"] = True
    with pytest.raises(ValueError, match="hot-swapped"):
        import_json(movie, make_bundle(mutate=mutate))


def test_missing_source_images_honest_not_carried(movie):
    """Assigned: missing source images — absence must be declared, never silently invented."""
    project, report = import_json(movie, make_bundle())
    binding = project.scenes[-1].expressions["pi"].reference_binding
    assert binding.source_atlas == "not-carried"
    assert binding.source_audio == "not-carried"
    assert binding.speech_alignment == "unverified"
    assert report["zero_vision"] == "missing"
    assert report["source_atlas"] == "not-carried"
    # and no base64 PNG of the source is anywhere in the binding
    assert "data:image" not in binding.source_json or "iVBOR" not in binding.source_json


def test_strict_lenient_compiler_agreement(movie):
    """The lenient native compiler and the strict contract must sample identically
    at every millisecond of a canonical take — or render semantics diverge silently."""
    project, _ = import_json(movie, make_bundle())
    take = project.scenes[-1].expressions["pi"]
    parsed = validate_source(take.reference_binding.source_json)
    cues, total = parsed["cues"], parsed["duration_ms"]
    code = take.cypher
    disagreements = []
    for ms in range(total):
        strict = expected_cell_at(cues, ms)
        lenient = cell_at(code, ms)
        if strict != lenient:
            disagreements.append(ms)
    assert not disagreements, f"compiler disagreement at ms {disagreements[:10]}"


def test_boundary_owned_by_next_cue():
    """At exact boundary ms the next cue owns the frame — matches [start, end) semantics."""
    cues = [dict(cellId="A1", startMs=0, durationMs=120), dict(cellId="B2", startMs=120, durationMs=80)]
    assert expected_cell_at(cues, 119) == "A1"
    assert expected_cell_at(cues, 120) == "B2"
    assert expected_cell_at(cues, 200) is None


# ---------- gen2: round-trips and post-import edits ----------

def test_gen2_roundtrip_binding_survives_revalidation(movie):
    """Assigned gen2: serialize→deserialize→revalidate leaves binding intact and enforcing."""
    project, _ = import_json(movie, make_bundle())
    data = project.model_dump()
    clone = MovieProject.model_validate(json.loads(json.dumps(data)))
    take = clone.scenes[-1].expressions["pi"]
    assert take.reference_binding is not None
    # post-import edit: shortening the scene must be caught at revalidation
    edited = copy.deepcopy(data)
    edited["scenes"][-1]["duration"] = 0.5
    with pytest.raises(ValueError, match="preserve its source duration"):
        MovieProject.model_validate(edited)


def test_gen2_source_json_substitution_caught(movie):
    """gen2 tamper: swapping source_json inside the binding without updating its sha."""
    project, _ = import_json(movie, make_bundle())
    edited = project.model_dump()
    other = make_bundle(cues_spec=[("A1", 1400)])
    edited["scenes"][-1]["expressions"]["pi"]["reference_binding"]["source_json"] = json.dumps(other)
    with pytest.raises(ValueError, match="integrity mismatch"):
        MovieProject.model_validate(edited)


def test_gen2_track_substitution_caught(movie):
    """gen2 tamper: replacing the rendered cypher while keeping the binding."""
    project, _ = import_json(movie, make_bundle())
    edited = project.model_dump()
    edited["scenes"][-1]["expressions"]["pi"]["cypher"] = "B3:1400"
    with pytest.raises(ValueError):
        MovieProject.model_validate(edited)


# ---------- container gate ----------

def test_container_gate_rejects_rate_substitution(tmp_path):
    """Assigned actual frame PTS: the 30fps substitution class is dead here too."""
    # synthesize a 25fps then a 30fps video of identical content
    src = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=64x64:d=1:r=25",
                          "-c:v", "libx264", "-pix_fmt", "yuv420p", str(tmp_path / "ok25.mp4")], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(tmp_path / "ok25.mp4"),
                    "-r", "30", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(tmp_path / "evil30.mp4")], check=True)
    verify_container(tmp_path / "ok25.mp4", 25, 25)
    with pytest.raises(ValueError, match="cadence|count|duration"):
        verify_container(tmp_path / "evil30.mp4", 25, 25)


def test_container_gate_rejects_frame_drop(tmp_path):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=64x64:d=1:r=25",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(tmp_path / "full.mp4")], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(tmp_path / "full.mp4"), "-frames:v", "24",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(tmp_path / "short.mp4")], check=True)
    with pytest.raises(ValueError):
        verify_container(tmp_path / "short.mp4", 25, 25)


# ---------- full render evidence (the pixel layer) ----------

@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    """Render one small reference project once; share across evidence tests."""
    out = tmp_path_factory.mktemp("render")
    from backend.opencinema.render.compositor import render_project_mp4
    atlas = (ROOT / "pilot/assets/pi-256.png").read_bytes()
    movie = dict(schema_version="opencinema/v1", project_id="adv-render", fps=25, title="Evidence render",
                 characters=[dict(id="pi", name="Pi", base_position=[0, 0, 0],
                                  expression_atlas=dict(png="data:image/png;base64," + base64.b64encode(atlas).decode()))],
                 objects=[], scenes=[dict(id="S01", duration=0.5, world=dict(environment="gray_asset_stage"),
                                          camera=dict(target="pi", move_id="static_shot"))])
    project, timing = import_json(movie, make_bundle())
    data = project.model_dump()
    result = render_project_mp4(data, width=320, height=180, exports_dir=out, renders_dir=out / "renders", ground_truth=True)
    mp4 = Path(result["output_path"])
    truth = out / (mp4.stem + ".truth.jsonl")
    assert mp4.exists() and truth.exists(), (mp4, truth)
    assert result["reference_evidence"]["status"] == "complete-reference-pixel-coverage"
    return {"project": data, "mp4": mp4, "truth": truth, "timing": timing, "out": out}


def test_evidence_adapter_verifies_clean_render(rendered):
    receipt = verify_reference_render(rendered["project"], rendered["mp4"], rendered["truth"])
    assert receipt["reference_sample_checks"] > 0
    assert receipt["reference_visible"] == receipt["reference_sample_checks"]
    assert receipt["pixel_verified_frames"] > 0
    assert receipt["container"]["pts"] == "exact"


def test_evidence_adapter_rejects_rate_swapped_video(rendered):
    evil = rendered["out"] / "evil-rate.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(rendered["mp4"]),
                    "-r", "30", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(evil)], check=True)
    with pytest.raises(ValueError, match="cadence|count|PTS|duration"):
        verify_reference_render(rendered["project"], evil, rendered["truth"])


def test_pixel_layer_catches_content_swap_invisible_to_container(rendered):
    """Swap two decoded frames then re-encode: PTS, count, cadence, duration all
    still exact and the truth file is untouched — only the pixel layer can see it."""
    import numpy as np
    truth_records = [json.loads(l) for l in rendered["truth"].read_text().splitlines()
                     if "entities" in l]
    # pick two reference frames whose expected cells differ
    scene_start_ms = rendered["timing"]["scene_start_ms"]
    cells = {}
    fps = 25
    for i, rec in enumerate(truth_records):
        pi = next((e for e in rec["entities"] if e["id"] == "pi"), None)
        t = Fraction(i * 1000, fps) - scene_start_ms
        if pi and pi.get("bbox_px") and 0 <= t < 1400:
            cells.setdefault(pi["expression"], []).append(i)
    kinds = sorted(cells)
    assert len(kinds) >= 2, cells
    i_a, i_b = cells[kinds[0]][0], cells[kinds[-1]][0]
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-y", "-i", str(rendered["mp4"]),
                                   "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    W, H = 320, 180
    stride = W * H * 3
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, H, W, 3).copy()
    frames[[i_a, i_b]] = frames[[i_b, i_a]]
    evil = rendered["out"] / "evil-swap.mp4"
    proc = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{W}x{H}", "-r", "25", "-i", "-", "-c:v", "libx264",
                           "-pix_fmt", "yuv420p", str(evil)], input=frames.tobytes())
    assert proc.returncode == 0, proc.stderr
    # container still passes — this is the important part
    verify_container(evil, 25, len(truth_records))
    # but full verification must refuse: the swapped frames disagree with their expected draws
    with pytest.raises(ValueError, match="pixel verification failed"):
        verify_reference_render(rendered["project"], evil, rendered["truth"])


def test_evidence_adapter_rejects_tampered_project(rendered):
    """The project itself is revalidated at evidence time — post-render edits die."""
    edited = copy.deepcopy(rendered["project"])
    edited["scenes"][-1]["expressions"]["pi"]["cypher"] = "B3:1400"
    with pytest.raises(ValueError):
        verify_reference_render(edited, rendered["mp4"], rendered["truth"])


# Coordinator negative controls: completeness must be derived from the project,
# not a user-editable truth file. A truth file cannot choose which frames to inspect.
def test_truncated_movie_and_truth_refused(rendered):
    out = rendered['out']; movie=out/'short-pair.mp4'; truth=out/'short-pair.jsonl'
    subprocess.run(['ffmpeg','-v','error','-y','-i',str(rendered['mp4']),'-frames:v','25','-an','-c:v','libx264','-pix_fmt','yuv420p',str(movie)],check=True)
    lines=rendered['truth'].read_text().splitlines(); header=json.loads(lines[0]); header['frames']=25
    truth.write_text('\n'.join([json.dumps(header),*lines[1:26]])+'\n')
    with pytest.raises(ValueError,match='coverage'):
        verify_reference_render(rendered['project'],movie,truth)


def test_falsified_tiny_visibility_refused(rendered):
    records=[json.loads(l) for l in rendered['truth'].read_text().splitlines()]
    for record in records[1:]:
        if record['frame'] >= 13:
            for entity in record['entities']:
                if entity['id']=='pi': entity['visible_pixels']=1
    truth=rendered['out']/'fake-visibility.jsonl';truth.write_text('\n'.join(json.dumps(r) for r in records)+'\n')
    with pytest.raises(ValueError,match='visible_pixels differs'):
        verify_reference_render(rendered['project'],rendered['mp4'],truth)


def test_stride_and_relaxed_thresholds_do_not_certify_partial_evidence(rendered):
    for kw in ({'pixel_stride':2},{'max_expected_error':80.0},{'min_separation':1.0}):
        with pytest.raises(ValueError):
            verify_reference_render(rendered['project'],rendered['mp4'],rendered['truth'],**kw)


def test_multiple_bound_scenes_refused_instead_of_only_last_scene(movie,rendered):
    first,_=import_json(movie,make_bundle()); second,_=import_json(first.model_dump(),make_bundle())
    with pytest.raises(ValueError,match='exactly one'):
        verify_reference_render(second.model_dump(),rendered['mp4'],rendered['truth'])


def test_unsampled_cue_cannot_receive_full_render_receipt(movie,rendered):
    project,_=import_json(movie,make_bundle([('A1',25),('A2',25),('A3',25),('A1',80)]))
    with pytest.raises(ValueError,match='unsampled cues'):
        verify_reference_render(project.model_dump(),rendered['mp4'],rendered['truth'])


# ---------- canonical recipe provenance ----------
CANONICAL_BUNDLE = ROOT.parent / "flow" / "original" / "flipbook_project_bundle.json"
CANONICAL_ID = "fraymus-pi-cypher12-reference/1"
CANONICAL_HASH = "7d46c58d9245297d1346ecdc40df50512bfbad47d80435154a4e45dd76840d2d"


def canonical_recipe():
    from hashlib import sha256
    raw = CANONICAL_BUNDLE.read_bytes()
    assert sha256(raw).hexdigest() == CANONICAL_HASH, "Reviewed exact source fixture changed"
    return raw.decode("utf-8")


def replace_recipe(project, source):
    """An honest re-sign changes all content-derived fields but never the reference name."""
    from hashlib import sha256
    data = copy.deepcopy(project)
    parsed = validate_source(source)
    take = data["scenes"][-1]["expressions"]["pi"]
    take["reference_binding"]["source_json"] = source
    take["reference_binding"]["source_sha256"] = sha256(source.encode("utf-8")).hexdigest()
    take["cypher"] = parsed["cypher"]
    return data


def test_general_import_resign_carries_no_canonical_claim(movie):
    proj, _ = import_json(movie, make_bundle(cues_spec=[("A1", 1000), ("D1", 400)]))
    source = json.dumps(make_bundle(cues_spec=[("B3", 500), ("D2", 500), ("A3", 400)]))
    data = replace_recipe(proj.model_dump(), source)
    checked = MovieProject.model_validate(data)
    assert checked.scenes[-1].expressions["pi"].reference_binding.trusted_reference is None
    assert validate_source(source)["trusted_reference"] is None


def test_exact_canonical_bundle_auto_derives_reference(movie):
    raw = canonical_recipe()
    project, timing = append_cypher_scene(movie, raw, "pi")
    binding = project.scenes[-1].expressions["pi"].reference_binding
    assert binding.trusted_reference == CANONICAL_ID
    assert timing["trusted_reference"] == CANONICAL_ID
    assert timing["recipe_provenance"] == "exact-reviewed-recipe"
    assert timing["cue_count"] == 17 and timing["duration_ms"] == 3660
    MovieProject.model_validate(project.model_dump())


def test_coherent_false_claim_reaches_trust_root(movie):
    canonical, _ = append_cypher_scene(movie, canonical_recipe(), "pi")
    source = json.dumps(make_bundle(cues_spec=[("B3", 1000), ("D2", 1000), ("A3", 1660)]))
    edited = replace_recipe(canonical.model_dump(), source)
    binding = edited["scenes"][-1]["expressions"]["pi"]["reference_binding"]
    assert binding["trusted_reference"] == CANONICAL_ID
    # Prove structural and semantic validity reaches the trust-root check by
    # clearing only the false claim in an otherwise identical candidate.
    general = copy.deepcopy(edited)
    general["scenes"][-1]["expressions"]["pi"]["reference_binding"]["trusted_reference"] = None
    MovieProject.model_validate(general)
    with pytest.raises(ValueError, match="Trusted cypher reference content mismatch"):
        MovieProject.model_validate(edited)


def test_unknown_reference_rejected_at_structure(movie):
    from backend.opencinema.cypher_contract import ReferenceBinding
    project, _ = import_json(movie, make_bundle())
    binding = project.scenes[-1].expressions["pi"].reference_binding.model_dump()
    binding["trusted_reference"] = "fraymus-pi-cypher99-forged/1"
    with pytest.raises(ValueError, match="trusted_reference"):
        ReferenceBinding.model_validate(binding)


def test_single_byte_whitespace_edit_invalidates_canonical_claim(movie):
    raw = canonical_recipe()
    canonical, _ = append_cypher_scene(movie, raw, "pi")
    # Format-only one-byte change: parses identically, no invalid timing/cue excuse.
    mutated = raw + " "
    assert len(mutated.encode()) == len(raw.encode()) + 1
    assert json.loads(mutated) == json.loads(raw)
    edited = replace_recipe(canonical.model_dump(), mutated)
    assert validate_source(mutated)["trusted_reference"] is None
    with pytest.raises(ValueError, match="Trusted cypher reference content mismatch"):
        MovieProject.model_validate(edited)
    general, timing = append_cypher_scene(movie, mutated, "pi")
    assert general.scenes[-1].expressions["pi"].reference_binding.trusted_reference is None
    assert timing["recipe_provenance"] == "general-unpinned-recipe"


def test_provenance_is_content_derived_for_preexisting_binding(movie):
    raw = canonical_recipe()
    canonical, _ = append_cypher_scene(movie, raw, "pi")
    old = canonical.model_dump()
    old["scenes"][-1]["expressions"]["pi"]["reference_binding"].pop("trusted_reference")
    project = MovieProject.model_validate(old)
    binding = project.scenes[-1].expressions["pi"].reference_binding
    parsed = validate_source(binding.source_json)
    assert parsed["trusted_reference"] == CANONICAL_ID
    assert parsed["duration_ms"] == 3660

# ---------- localized-tamper spatial gate (r5 return) ----------


def _pi_bbox(rendered):
    records = [json.loads(l) for l in rendered["truth"].read_text().splitlines() if "entities" in l]
    for rec in records:
        pi = next((e for e in rec["entities"] if e["id"] == "pi"), None)
        if pi and pi.get("bbox_px"):
            return pi["bbox_px"]
    raise AssertionError("no bbox found in truth")


def _repaint(rendered, paint, name):
    """Decode every frame, apply paint(frame, bbox) to each, re-encode lossily.
    This is the realistic forgery path: the tamper itself survives compression."""
    import numpy as np
    W, H = 320, 180
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-y", "-i", str(rendered["mp4"]),
                                   "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, H, W, 3).copy()
    bbox = _pi_bbox(rendered)
    for i in range(len(frames)):
        paint(frames[i], bbox)
    evil = rendered["out"] / name
    proc = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{W}x{H}", "-r", "25", "-i", "-", "-c:v", "libx264",
                           "-pix_fmt", "yuv420p", str(evil)], input=frames.tobytes())
    assert proc.returncode == 0, proc.stderr
    return evil


def _patch(x0, y0, size, color):
    def paint(frame, bbox):
        bx0, by0, bx1, by1 = bbox
        px = max(0, min(bx1 - size, x0(bx0, by0, bx1, by1)))
        py = max(0, min(by1 - size, y0(bx0, by0, bx1, by1)))
        frame[py:py + size, px:px + size] = color
    return paint


CENTER = (lambda x0, y0, x1, y1: (x0 + x1) // 2 - 4, lambda x0, y0, x1, y1: (y0 + y1) // 2 - 4)
CORNER = (lambda x0, y0, x1, y1: x0 + 2, lambda x0, y0, x1, y1: y0 + 2)


def test_localized_tamper_8x8_center_refused(rendered):
    """The r3 hole, closed: an 8x8 solid patch dead center of the sprite — invisible
    to the crop mean — must now die at the localized layer."""
    evil = _repaint(rendered, _patch(*CENTER, 8, (255, 0, 255)), "evil-8x8-center.mp4")
    n_records = sum(1 for l in rendered["truth"].read_text().splitlines() if "entities" in l)
    verify_container(evil, 25, n_records)
    with pytest.raises(ValueError, match="localized pixel alteration"):
        verify_reference_render(rendered["project"], evil, rendered["truth"])


def test_localized_tamper_12x12_corner_refused(rendered):
    evil = _repaint(rendered, _patch(*CORNER, 12, (255, 0, 255)), "evil-12x12-corner.mp4")
    with pytest.raises(ValueError, match="localized pixel alteration|pixel verification failed"):
        verify_reference_render(rendered["project"], evil, rendered["truth"])


def test_localized_tamper_subtle_amplitude_refused(rendered):
    """40% magenta blend — divergence amplitude well below full repaint — still
    carries ~60+ mean error per tampered pixel and must be caught."""
    def paint(frame, bbox):
        bx0, by0, bx1, by1 = bbox
        px, py = (bx0 + bx1) // 2 - 4, (by0 + by1) // 2 - 4
        region = frame[py:py + 8, px:px + 8].astype(np.int16)
        blended = (region * 0.6 + np.array([255, 0, 255]) * 0.4).astype(np.uint8)
        frame[py:py + 8, px:px + 8] = blended
    import numpy as np  # noqa — paint closure uses it at call time
    evil = _repaint(rendered, paint, "evil-subtle.mp4")
    with pytest.raises(ValueError, match="localized pixel alteration"):
        verify_reference_render(rendered["project"], evil, rendered["truth"])


def test_clean_reencode_false_reject_control(rendered):
    """Decode and re-encode WITHOUT any tamper: the gate must tolerate generation-loss
    re-encoding noise. This is the false-reject measurement for the pinned budget."""
    import numpy as np
    W, H = 320, 180
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-y", "-i", str(rendered["mp4"]),
                                   "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    frames = np.frombuffer(raw, dtype=np.uint8).copy()
    clean = rendered["out"] / "clean-reencode.mp4"
    proc = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{W}x{H}", "-r", "25", "-i", "-", "-c:v", "libx264",
                           "-pix_fmt", "yuv420p", str(clean)], input=frames.tobytes())
    assert proc.returncode == 0, proc.stderr
    receipt = verify_reference_render(rendered["project"], clean, rendered["truth"])
    assert receipt["status"] == "complete-reference-pixel-coverage"
    assert receipt["pixel_localized_max_count"] < receipt["pixel_localized_budget"]


def test_subthreshold_tamper_boundary_is_documented(rendered):
    """Honesty boundary, test-enforced: a 4x4 patch at 20% blend diverges below the
    pinned 45 threshold and currently passes. The receipt scope must say so — if a
    future hardening catches this class, this test flips deliberately."""
    def paint(frame, bbox):
        bx0, by0, bx1, by1 = bbox
        px, py = (bx0 + bx1) // 2 - 2, (by0 + by1) // 2 - 2
        region = frame[py:py + 4, px:px + 4].astype(np.int16)
        blended = (region * 0.8 + np.array([255, 0, 255]) * 0.2).astype(np.uint8)
        frame[py:py + 4, px:px + 4] = blended
    import numpy as np
    evil = _repaint(rendered, paint, "evil-subthreshold.mp4")
    receipt = verify_reference_render(rendered["project"], evil, rendered["truth"])
    assert "sub-threshold alteration exclusion" in receipt["scope"]

"""Public, self-contained root-motion tests; no measured-world assets required."""
import json
import pytest
from backend.opencinema.gait import keys_sha256,validate_payload,position_at,clearance_report,GaitReferenceBinding,verify_gait_binding
from backend.opencinema.schema import normalize_scene_language
from backend.opencinema.render.software_3d import render_frame_pil
from backend.opencinema.render.compositor import start_frame_session,render_project_mp4
from backend.opencinema.adapters.blender_adapter import generate_blender_script


def fixture():
    keys=[{"t":0,"pos":[0,0,-0.5],"bbox":[-.2,0,-.7,.2,1.8,-.3]}, {"t":1,"pos":[0,0,.5],"bbox":[-.2,0,.3,.2,1.8,.7]}]
    payload={"schema_version":"opencinema/gait-reference/1","source_take_sha256":"0"*64,"keys_sha256":keys_sha256(keys),"keys":keys,"duration_s":1,"units":"meters","world_transform":"y-up-z-forward-right-handed/identity","envelope_convention":"interval-union-conservative: synthetic test, not a proof","skeletal_playback":"unsupported-software-3d","doorway_guard":{"width_m":.88,"height_m":2.1,"exposure_z_m":.067,"guard_mm":17},"reference_clearance":{"min_side_mm":10,"side_at_s":.5,"min_headroom_mm":20,"headroom_at_s":.5}}
    return json.dumps(payload)


def test_synthetic_unverified_motion_and_native_proxy():
    payload=fixture(); assert position_at(validate_payload(payload),.5)==[0,0,0]
    assert clearance_report(payload)['status']=='unverified'
    with pytest.raises(ValueError): verify_gait_binding(GaitReferenceBinding(actor_id='pi',scene_id='S01'),payload,'pi','S01')
    project=normalize_scene_language({'schema_version':'opencinema/v1','project_id':'public-gait-fixture','characters':[{'id':'pi','name':'Pi','base_position':[0,0,-.5]}],'scenes':[{'id':'S01','duration':1,'world':{'environment':'gray_asset_stage'},'camera':{'target':'pi','move_id':'static_shot'},'movements':{'pi':{'payload':payload}}}]}).model_dump()
    gt={};render_frame_pil(project,.5,320,180,ground_truth=gt)
    assert next(e for e in gt['entities'] if e['id']=='pi')['position_m']==[0,0,0]
    with pytest.raises(ValueError,match='native'): start_frame_session(project)
    with pytest.raises(ValueError,match='native'): generate_blender_script(project)
    with pytest.raises(ValueError,match='native'): render_project_mp4(project,engine='blender')


def test_cached_parse_cannot_be_rewritten_by_caller():
    payload=fixture(); parsed=validate_payload(payload);parsed['keys'][0]['pos'][2]=999
    assert validate_payload(payload)['keys'][0]['pos'][2]==-.5

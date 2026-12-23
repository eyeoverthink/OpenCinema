import copy
import json
import hashlib
from pathlib import Path
import sys
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pilot' / 'tools'))
import run_commercial as rc
from apex_handoff import prepare_commercial, COMMERCIAL_CHECKS


def test_brief_gate():
    brief = rc.read(rc.ROOT/'pilot/brief.json')
    rc.validate_brief(brief)
    for change in ({'simulation':False}, {'product':'unrelated product'}, {'budget_credits':27}, {'script':brief['script'][:2]}):
        with pytest.raises(ValueError):
            rc.validate_brief({**brief,**change})


@pytest.fixture
def streams():
    return {'streams':[
        {'codec_type':'video','codec_name':'h264','avg_frame_rate':'25/1','time_base':'1/1000','start_time':'0.000','duration':'0.080'},
        {'codec_type':'audio','codec_name':'aac','start_time':'0.000','duration':'0.080'}],
        'frames':[{'media_type':'video','best_effort_timestamp':t} for t in [0,40]]}


def test_container_timing(monkeypatch,streams):
    monkeypatch.setattr(rc.subprocess,'check_output',lambda *a,**k:json.dumps(streams).encode())
    project={'fps':25,'total_duration_s':0.08}
    assert rc.verify_container('fake.mp4',project)['frames']==2
    streams['frames'][1]['best_effort_timestamp']=43
    with pytest.raises(ValueError,match='timing'):
        rc.verify_container('fake.mp4',project)
    streams['frames'][1]['best_effort_timestamp']=40
    streams['streams'][0]['avg_frame_rate']='30/1'
    with pytest.raises(ValueError):
        rc.verify_container('fake.mp4',project)
    streams['streams'][0]['avg_frame_rate']='25/1'
    streams['streams'][1]['start_time']='0.003'
    with pytest.raises(ValueError):
        rc.verify_container('fake.mp4',project)


@pytest.fixture
def package(tmp_path,monkeypatch):
    files=['commercial-r3.mp4','commercial-r3.json','commercial-r3.srt','commercial-r3.truth.jsonl','recipe.json','tool-recipe.json','component.json']
    for n in files:
        (tmp_path/n).write_bytes(b'{}')
    manifest={n:rc.sha(tmp_path/n) for n in files}
    exam={'verdict':'pass','checks':{k:True for k in COMMERCIAL_CHECKS},'movie_sha256':manifest['commercial-r3.mp4'],'project_sha256':manifest['commercial-r3.json'],'truth_sha256':manifest['commercial-r3.truth.jsonl']}
    (tmp_path/'exam-r3.json').write_text(json.dumps(exam),encoding='utf8')
    manifest['exam-r3.json']=rc.sha(tmp_path/'exam-r3.json')
    timing={'frame_pts_exact':True,'both_start_at_zero':True}
    receipt={'schema':'pi-commercial-production/1','status':'local-technical-pass-review-pending','simulation':True,'asset_manifest':manifest,'exam_total':8,'exam_passes':8,'timing':timing}
    path=tmp_path/'receipt.json'; path.write_text(json.dumps(receipt),encoding='utf8')
    monkeypatch.setattr(rc,'verify_container',lambda *a:timing)
    return path,receipt,exam


def test_handoff_binds_movie(package):
    path,receipt,_=package
    payload,digest=prepare_commercial(path)
    assert digest==receipt['asset_manifest']['commercial-r3.mp4']
    assert 'independent acceptance pending' in payload['provenance']
    (path.parent/'commercial-r3.mp4').write_bytes(b'altered')
    with pytest.raises(ValueError,match='hash mismatch'):
        prepare_commercial(path)


def test_handoff_rejects_missing_exam_check_even_if_rehashed(package):
    path,receipt,exam=package
    exam['checks'].pop('audible_track')
    (path.parent/'exam-r3.json').write_text(json.dumps(exam),encoding='utf8')
    receipt['asset_manifest']['exam-r3.json']=rc.sha(path.parent/'exam-r3.json')
    path.write_text(json.dumps(receipt),encoding='utf8')
    with pytest.raises(ValueError,match='examination'):
        prepare_commercial(path)


def test_handoff_rejects_stale_timing(package,monkeypatch):
    path,_,_=package
    monkeypatch.setattr(rc,'verify_container',lambda *a:{'frame_pts_exact':False})
    with pytest.raises(ValueError,match='actual media'):
        prepare_commercial(path)

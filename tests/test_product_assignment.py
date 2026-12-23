import copy
import base64
import io
import hashlib
import os
import shutil
import wave
import zipfile
import json
from pathlib import Path
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'pilot/tools'))
from product_plan import validate, stage, product_objects
from produce import asset
from run_commercial import validate_brief
from product_exam import examine_product

@pytest.fixture
def recipe():
    return json.loads((ROOT/'pilot/brief-002.json').read_bytes())

def test_new_brief_geometry_and_name(recipe):
    validate_brief(recipe)
    objects=product_objects(recipe)
    assert [o['id'] for o in objects]==[p['id'] for p in recipe['product_plan']['parts']]
    assert all(o['geometry']=='box' for o in objects)
    assert not any('coffee' in o['name'].lower() for o in objects)

@pytest.mark.parametrize('attack',[
    lambda r:r.update(simulation=False),
    lambda r:r.update(credit_card='not permitted'),
    lambda r:r.update(budget_credits=15),
    lambda r:r.update(id='../escape'),
    lambda r:r['product_plan']['parts'][0].update(size=[1e20,1,1]),
    lambda r:r['product_plan']['parts'][0].update(position=[-1,1,1]),
    lambda r:r['product_plan']['parts'][0].update(glow=float('nan')),
    lambda r:r['product_plan']['parts'][0].update(id=r['product_plan']['parts'][1]['id']),
    lambda r:r['product_plan'].update(critical_parts=['not-carried']),
    lambda r:r['script'][1].update(headline='Coffee tasting box'),
])
def test_product_plan_refuses_invalid_inputs(recipe,attack):
    attack(recipe)
    with pytest.raises(ValueError):
        validate(recipe)

def voices(recipe):
    raw=io.BytesIO()
    with wave.open(raw,"wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(8000); f.writeframes(b"\0\0"*36800)
    wav="data:audio/wav;base64,"+base64.b64encode(raw.getvalue()).decode("ascii")
    return {s['id']:{'take':{'duration':4600,'code':'D1:1000 D2:1000 D3:1000 D4:1000 A1:600','speech':{'blinks':[]}},
                     'voice_wav':wav,'source':{'kind':'test','voice':'Test voice'}} for s in recipe['script']}

def test_data_driven_native_stage_and_alternate_geometry(recipe):
    png=asset(ROOT/'pilot/assets/pi-256.png','image/png')
    p=stage(recipe,voices(recipe),png).model_dump(mode='json')
    assert p['total_duration_s']==14.64 and p['fps']==25
    assert p['characters'][0]['voice']=='Test voice'
    assert p['scenes'][1]['screen_title']['headline']==recipe['product']
    assert p['scenes'][2]['screen_title']['action']==recipe['call_to_action']
    assert set(o['id'] for o in p['objects'] if o['id'].startswith('product-'))==set(x['id'] for x in recipe['product_plan']['parts'])
    other=copy.deepcopy(recipe); other['id']='test-radio'; other['product']='Test radio'; other['script'][1]['headline']='Test radio'
    other['product_plan']={'parts':[{'id':'product-radio','name':'Radio mockup','position':[1.05,1.0,.5],
                                     'size':[.7,.55,.35],'color':'#99bbcc','glow':.1}],'critical_parts':['product-radio']}
    p2=stage(other,voices(other),png).model_dump(mode='json')
    assert [o['id'] for o in p2['objects'] if o['id'].startswith('product-')]==['product-radio']

def test_exam_rejects_coherently_modified_product_before_media(recipe,tmp_path):
    p=stage(recipe,voices(recipe),asset(ROOT/'pilot/assets/pi-256.png','image/png')).model_dump(mode='json')
    next(o for o in p['objects'] if o['id']=='product-panel')['material']['color']='#ff00ff'
    (tmp_path/'commercial-r3.json').write_text(json.dumps(p))
    with pytest.raises(ValueError,match='geometry'):
        examine_product(tmp_path,3,recipe)

def test_export_tool_preserves_recipe_and_excludes_runtime_data(tmp_path):
    from export_product_tool import export
    recipe=ROOT/'pilot/brief-002.json'
    a,b=tmp_path/'first.zip',tmp_path/'second.zip'
    assert export(recipe,a)['sha256']==export(recipe,b)['sha256']
    with zipfile.ZipFile(a) as z:
        assert z.read('opencinema/pilot/brief-002.json')==recipe.read_bytes()
        assert 'opencinema/pilot/tools/export_product_tool.py' in z.namelist()
        assert not any(name.endswith(('.mp4','.wav','.db','.sqlite3','.glb')) or '/exports/' in name or '/answers.json' in name for name in z.namelist())

@pytest.fixture
def native_package(tmp_path):
    folder=os.environ.get('PI_PRODUCT_PACKAGE')
    if not folder:
        pytest.skip('Set PI_PRODUCT_PACKAGE to a freshly rendered version-2 product package.')
    src=Path(folder)
    for name in ('production-receipt.json','commercial-r3.mp4','commercial-r3.json','commercial-r3.srt',
                 'commercial-r3.truth.jsonl','recipe.json','exam-r3.json','tool-recipe.json','component.json'):
        shutil.copyfile(src/name,tmp_path/name)
    return tmp_path

@pytest.mark.parametrize('attack',[None,'forged_visibility','changed_product','downgraded_recipe'])
def test_real_handoff_replay_and_coherent_attacks(native_package,attack):
    from apex_handoff import prepare_commercial
    p=native_package; receipt=p/'production-receipt.json'; r=json.loads(receipt.read_bytes()); exam=json.loads((p/'exam-r3.json').read_bytes())
    if attack is None:
        assert prepare_commercial(receipt)[1]==r['asset_manifest']['commercial-r3.mp4']
        return
    if attack=='forged_visibility':
        name='commercial-r3.truth.jsonl'; rows=[json.loads(line) for line in (p/name).read_text(encoding='utf8').splitlines()]
        i=exam['observed']['native_replay_samples'][3]['frame']
        next(e for e in rows[i+1]['entities'] if e['id']=='product-panel')['visible_pixels']-=1
        (p/name).write_text('\n'.join(json.dumps(row) for row in rows)+'\n',encoding='utf8')
        exam['truth_sha256']=hashlib.sha256((p/name).read_bytes()).hexdigest()
    elif attack=='changed_product':
        name='commercial-r3.json'; obj=json.loads((p/name).read_bytes())
        next(o for o in obj['objects'] if o['id']=='product-panel')['material']['color']='#ff00ff'
        (p/name).write_text(json.dumps(obj),encoding='utf8'); exam['project_sha256']=hashlib.sha256((p/name).read_bytes()).hexdigest()
    else:
        name='recipe.json'; obj=json.loads((p/name).read_bytes()); obj.pop('schema')
        (p/name).write_text(json.dumps(obj),encoding='utf8')
    (p/'exam-r3.json').write_text(json.dumps(exam),encoding='utf8')
    for n in (name,'exam-r3.json'):
        r['asset_manifest'][n]=hashlib.sha256((p/n).read_bytes()).hexdigest()
    receipt.write_text(json.dumps(r),encoding='utf8')
    with pytest.raises(ValueError):
        prepare_commercial(receipt)

"""Run the existing Pi coffee-commercial preset from a brief to an examined product.

Use only authorized voices. No live customer actions, promotion, or spending. The
recorded-project path is explicit and its dialogue must match the current brief.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from fractions import Fraction

ROOT = Path(__file__).resolve().parents[2]
WORKSPACE = ROOT.parent
from produce import commercial, asset, put, render_project_mp4
from examine import examine
from academy import build as build_academy
from register import register, snapshot, storefront


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def validate_brief(brief):
    if brief.get("schema") == "pi-commercial-brief/2":
        from product_plan import validate
        return validate(brief)
    # This is the historical three-shot tasting-box preset, not a general advertiser.
    if brief.get('simulation') is not True:
        raise ValueError('This preset is a simulated commercial only.')
    for key in ('id','client','product','offer','call_to_action'):
        if not isinstance(brief.get(key),str) or not brief[key].strip() or len(brief[key])>250:
            raise ValueError(f'Invalid brief field: {key}')
    if brief['product'].casefold() != 'a three-roast tasting box':
        raise ValueError('Only the supplied coffee-tasting-box set is supported.')
    script=brief.get('script')
    if not isinstance(script,list) or len(script)!=3 or [s.get('id') for s in script]!=['S01','S02','S03']:
        raise ValueError('Expected the three canonical shot IDs S01-S03.')
    for scene in script:
        for key in ('headline','detail','line'):
            if not isinstance(scene.get(key),str) or not scene[key].strip() or len(scene[key])>650:
                raise ValueError(f'Invalid scene field: {key}')
    if 'tasting box' not in script[1]['headline'].casefold():
        raise ValueError('The preset pack shot requires tasting-box copy.')
    if type(brief.get('budget_credits')) is not int or brief['budget_credits']<28:
        raise ValueError('The simulated preset requires at least 28 studio credits.')


def verify_container(movie, project):
    # Inspect each decoded presentation timestamp, not just declared average FPS.
    data=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_frames',
        '-show_entries','stream=index,codec_type,codec_name,avg_frame_rate,time_base,start_time,duration:frame=media_type,best_effort_timestamp',
        '-of','json',str(movie)]))
    streams=data['streams']
    video=next(s for s in streams if s['codec_type']=='video')
    audio=next(s for s in streams if s['codec_type']=='audio')
    frames=[f for f in data['frames'] if f.get('media_type')=='video']
    fps=project['fps']
    expected=round(project['total_duration_s']*fps)
    exact=(Fraction(video['avg_frame_rate'])==fps and len(frames)==expected and
           all(Fraction(f['best_effort_timestamp'])*Fraction(video['time_base'])==Fraction(i,fps) for i,f in enumerate(frames)))
    synchronized=(Fraction(video['start_time'])==Fraction(audio['start_time'])==0 and
                  abs(Fraction(video['duration'])-Fraction(audio['duration']))<=Fraction(1,fps))
    if not exact or not synchronized or video['codec_name']!='h264' or audio['codec_name']!='aac':
        raise ValueError('Native encoded media failed exact presentation timing or A/V alignment.')
    return {'frames':len(frames),'frame_pts_exact':exact,'fps':fps,'video_seconds':video['duration'],
            'audio_seconds':audio['duration'],'both_start_at_zero':synchronized}


def run(brief_path,out,recorded_project=None,history=None,relay_db=None,alternate_voice=False,continuity_history=None):
    brief_path=Path(brief_path).resolve(); out=Path(out).resolve()
    brief=read(brief_path); validate_brief(brief)
    new=brief.get("schema")=="pi-commercial-brief/2"
    if alternate_voice and (not new or recorded_project):
        raise ValueError("Alternate synthetic voice requires the new recipe and no recorded project.")
    if continuity_history and (not new or history):
        raise ValueError("Continuity history is only for a new version 2 job.")
    if history and sha(brief_path)!=sha(ROOT/'pilot/brief.json'):
        raise ValueError('Historical revisions only apply to the exact original coffee brief.')
    if out.exists():
        raise FileExistsError('Use a new output directory. Existing evidence is never overwritten.')
    out.mkdir(parents=True)
    recipe=out/'recipe.json'; shutil.copyfile(brief_path,recipe)
    voices_path=out/'voice-takes.json'
    command=['node',str(ROOT/'pilot/tools/voice.mjs'),str(WORKSPACE/'character-studio/engine'),str(recipe),str(voices_path)]
    if recorded_project:
        recorded_project=Path(recorded_project).resolve()
        command+=['--recorded-project',str(recorded_project)]
    elif alternate_voice:
        command+=['--flite']
    subprocess.run(command,check=True,timeout=180)
    voices=read(voices_path)
    atlas=ROOT/'pilot/assets/pi-256.png'
    from opencinema.cypher_contract import PI_REFERENCE_SHA256
    if sha(atlas)!=PI_REFERENCE_SHA256:
        raise ValueError('Pi reference atlas identity mismatch.')
    if new:
        from product_plan import stage
        project=stage(brief,voices,asset(atlas,'image/png'),3).model_dump(mode='json')
    else:
        project=commercial(brief,voices,asset(atlas,'image/png'),3).model_dump(mode='json')
    if not project['validation']['valid']:
        raise ValueError(project['validation']['errors'])
    project_path=out/'commercial-r3.json'; put(project_path,project)
    # Render through the real native compositor, not through a demo or pre-rendered source.
    render_project_mp4(project,width=1280,height=720,out_filename='commercial-r3.mp4',exports_dir=out,
       renders_dir=out/'render-work',ground_truth=True,enable_tts=False)
    movie=out/'commercial-r3.mp4'
    timing=verify_container(movie,project)
    report=examine(out,3,brief); put(out/'exam-r3.json',report)
    if report['verdict']!='pass' or not all(report['checks'].values()):
        raise ValueError('Automated examiner requested revision; candidate retained, no registration.')
    build_academy(out, product_name=brief['product'] if new else 'each visible carton')
    # Use old cuts only as labelled historical evidence; never pretend they were newly rendered.
    registration={'status':'not-requested','mode':'simulation','sales':0}
    if history:
        history=Path(history).resolve()
        for i in (1,2):
            for ext in ('json','mp4','truth.jsonl'):
                name=f'commercial-r{i}.{ext}'; shutil.copyfile(history/name,out/name)
            name=f'exam-r{i}.json'; shutil.copyfile(history/name,out/name)
        with sqlite3.connect(out/'pi-business.sqlite3') as db:
            register(db,out,brief); state=snapshot(db)
        put(out/'pi-business.json',state)
        (out/'storefront.html').write_text(storefront(state,out),encoding='utf8')
        registration={'status':'isolated-simulated-replay','historical_revisions':[1,2],'newly_rendered_revision':3,
                      'balance_credits':state['balance_credits'],'sales':0,'promotion':'human review pending'}
    if new:
        from register import register_product
        with sqlite3.connect(out/'pi-business.sqlite3') as db:
            if continuity_history:
                register(db,Path(continuity_history).resolve(),read(ROOT/'pilot/brief.json'))
            register_product(db,out,brief,next(iter(voices.values()))['source'])
            state=snapshot(db)
        put(out/'pi-business.json',state)
        (out/'storefront.html').write_text(storefront(state,out),encoding='utf8')
        registration={'status':'isolated-simulated-continuity' if continuity_history else 'isolated-simulated-new',
                      'newly_rendered_revision':3,'balance_credits':state['balance_credits'],
                      'sales':0,'promotion':'human review pending'}
    tool={'schema':'pi-commercial-tool/1','entrypoint':'opencinema/pilot/tools/run_commercial.py',
        'recipe':'recipe.json','preset':'bounded-product-plan' if new else 'coffee-tasting-box','voice_mode':'recorded-project' if recorded_project else 'local-flite-alternate' if alternate_voice else 'local-tts',
        'reference_project_sha256':sha(recorded_project) if recorded_project else None,
        'usage':'From the consolidated repository, invoke this entrypoint with --brief <recipe.json> --out <new folder> and an approved --recorded-project or --tts (version 2 also supports explicit --flite). Requires installed Python/Node/FFmpeg and the repository Character Studio/atlas.',
        'portable_scope':'Configuration + reusable source entrypoint; not a standalone copy of the entire runtime.'}
    put(out/'tool-recipe.json',tool)
    # Preserve executable component identity without copying the raw assets to a release.
    component_files=['pilot/tools/run_commercial.py','pilot/tools/voice.mjs','pilot/tools/produce.py','pilot/tools/examine.py','pilot/tools/academy.py','pilot/tools/register.py','backend/opencinema/render/compositor.py','backend/opencinema/expression.py']
    if new: component_files += ['pilot/tools/product_plan.py','pilot/tools/product_exam.py']
    put(out/'component.json',{'schema':'pi-commercial-component/1','repo':'eyeoverthink/kwant-workspace-backup',
         'files':{f:sha(ROOT/f) for f in component_files},'atlas_sha256':sha(atlas)})
    gate={'verdict':'hold','reason':'independent lane acceptance pending'}
    if relay_db:
        gate=json.loads(subprocess.check_output(['node','--no-warnings',str(ROOT/'pilot/tools/convergence_gate.cjs'),'snapshot',str(relay_db)]))
        # Never promote based on a snapshot. Raw event text/nonces are not carried.
    put(out/'convergence.json',gate)
    artifacts=['commercial-r3.mp4','commercial-r3.json','commercial-r3.srt','commercial-r3.truth.jsonl','recipe.json','exam-r3.json','tool-recipe.json','component.json','convergence.json','academy/learner/questions.json','academy/examiner/answers.json']
    artifacts += sorted(str(f.relative_to(out)).replace('\\','/') for f in (out/'academy/learner').glob('*.png'))
    if history or new:
        artifacts += ['pi-business.json','storefront.html']
    if new:
        subprocess.run(['ffmpeg','-v','error','-ss','1','-i',str(movie),'-frames:v','1','-q:v','2',str(out/'commercial-poster.jpg')],check=True)
        artifacts += ['commercial-poster.jpg']
    if any(not (out/f).is_file() for f in artifacts):
        raise ValueError('Required product or evidence artifact missing.')
    result={'schema':'pi-commercial-production/2' if new else 'pi-commercial-production/1','status':'local-technical-pass-review-pending','simulation':True,'customer_sales':0,
        'source_kind':'approved-recorded-project' if recorded_project else 'local-flite-alternate' if alternate_voice else 'local-tts',
        'voice_sources':{k:v['source'] for k,v in voices.items()},'timing':timing,'exam_passes':sum(report['checks'].values()),
        'exam_total':len(report['checks']),'registration':registration,'gate':gate['verdict'],'apex':'not sent; requires explicit local handoff/readback',
        'asset_manifest':{f:sha(out/f) for f in artifacts},
        'limits':('Bounded box-part concept and sampled pixel replay; alternate voice if selected; no physical or sales claims; review pending.' if new else 'Template-specific synthetic product; acoustic viseme estimator; independent review and live service intake pending.')}
    put(out/'production-receipt.json',result)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--brief',type=Path,default=ROOT/'pilot/brief.json'); p.add_argument('--out',type=Path,required=True)
    voice=p.add_mutually_exclusive_group(required=True); voice.add_argument('--recorded-project',type=Path); voice.add_argument('--tts',action='store_true'); voice.add_argument('--flite',action='store_true',help='Explicit alternate offline synthetic voice for version 2 only')
    p.add_argument('--history',type=Path); p.add_argument('--continuity-history',type=Path); p.add_argument('--relay-db',type=Path)
    a=p.parse_args()
    print(json.dumps(run(a.brief,a.out,a.recorded_project,a.history,a.relay_db,a.flite,a.continuity_history),indent=2))


if __name__=='__main__': main()

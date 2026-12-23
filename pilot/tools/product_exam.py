"""Read-only exam of a version-2 brief; native raster replay at 9 fixed frames.
The renderer's labels and the authored brief are not independent real-world observations.
"""
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
import hashlib
import json
import subprocess
import numpy as np
from product_plan import validate, product_objects
from opencinema.schema import MovieProject, WorldObjectSpec
from opencinema.render.software_3d import render_frame_pil

def require(cond, msg):
    if not cond:
        raise ValueError(msg)

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def error(a,b):
    return float(np.abs(a.astype(np.int16)-b.astype(np.int16)).mean())

def sampled_pixels(project, movie, frames, parts):
    width,height=1280,720
    stride=width*height*3
    cuts=project["scenes"]
    ids=[]
    for s in cuts:
        indices=[i for i,frame in enumerate(frames) if frame["scene_id"]==s["id"]]
        require(len(indices)>=3,"Shot too short for three replay samples")
        ids.extend(indices[len(indices)*k//4] for k in (1,2,3))
    select="+".join(fr"eq(n\,{i})" for i in ids)
    raw=subprocess.check_output(["ffmpeg","-v","error","-i",str(movie),"-map","0:v:0",
                                 "-vf","select="+select,"-fps_mode","passthrough","-pix_fmt","rgb24","-f","rawvideo","-"])
    require(len(raw)==len(ids)*stride,"Decoded frame selection incomplete")
    without=deepcopy(project)
    without["objects"]=[o for o in without["objects"] if o["id"] not in parts]
    no_cta=deepcopy(project); no_cta["scenes"][-1]["screen_title"]["action"]=""
    result=[]
    for j,i in enumerate(ids):
        actual=np.frombuffer(raw,dtype=np.uint8,count=stride,offset=j*stride).reshape(height,width,3)
        truth={}; t=i/project["fps"]
        flags=dict(width=width,height=height,show_hud=False,show_subtitles=False)
        expected=np.asarray(render_frame_pil(project,t,ground_truth=truth,**flags))
        observed={e["id"]:e for e in truth["entities"]}
        declared={e["id"]:e for e in frames[i]["entities"]}
        require(set(observed)==set(declared),"Self-report entity set mismatch")
        require(all(observed[k].get("bbox_px")==declared[k].get("bbox_px") and
                    observed[k].get("visible_pixels")==declared[k].get("visible_pixels") and
                    observed[k].get("expression")==declared[k].get("expression") for k in observed),
                "Self-report visibility differs from independent renderer replay")
        full=error(actual,expected)
        title=error(actual[:,:550],expected[:,:550])
        require(full<=12 and title<=12,"Decoded frame differs from native replay")
        row={"frame":i,"scene":truth["scene_id"],"full_mae":round(full,3),"title_mae":round(title,3)}
        if truth["scene_id"]==cuts[1]["id"]:
            boxes=[observed[k]["bbox_px"] for k in parts if k in observed and observed[k]["bbox_px"]]
            require(bool(boxes),"No visible product crop")
            x0=min(b[0] for b in boxes); y0=min(b[1] for b in boxes)
            x1=max(b[2] for b in boxes); y1=max(b[3] for b in boxes)
            crop=np.s_[y0:y1,x0:x1]
            rival=np.asarray(render_frame_pil(without,t,**flags))
            product_error=error(actual[crop],expected[crop]); missing=error(actual[crop],rival[crop])
            require(product_error<=14 and missing>=max(3,1.5*product_error),"Product pixels do not distinguish missing product")
            row.update(product_mae=round(product_error,3),missing_product_mae=round(missing,3))
        else:
            gt={}; render_frame_pil(without,t,ground_truth=gt,**flags)
            host=observed.get("pi",{}).get("visible_pixels",0)
            unoccluded=next((e["visible_pixels"] for e in gt["entities"] if e["id"]=="pi"),0)
            require(unoccluded>1500 and host>=.95*unoccluded,"Product occludes presenter")
            row["host_fraction_visible"]=round(host/unoccluded,5)
        if truth["scene_id"]==cuts[-1]["id"]:
            rival=np.asarray(render_frame_pil(no_cta,t,**flags))
            crop=np.s_[540:598,:550]
            cta_error=error(actual[crop],expected[crop]); absent=error(actual[crop],rival[crop])
            require(absent>=max(.5,1.25*cta_error) and cta_error<=14,"CTA pixels do not distinguish missing CTA")
            row.update(cta_mae=round(cta_error,3),missing_cta_mae=round(absent,3))
        result.append(row)
    return result

def examine_product(folder, revision, brief):
    validate(brief)
    folder=Path(folder); stem=f"commercial-r{revision}"
    movie=folder/f"{stem}.mp4"; ppath=folder/f"{stem}.json"; tpath=folder/f"{stem}.truth.jsonl"
    project=MovieProject.model_validate_json(ppath.read_bytes()).model_dump(mode="json")
    cuts=project["scenes"]; parts={o["id"] for o in product_objects(brief)}
    require(len(cuts)==3 and [s["id"] for s in cuts]==["S01","S02","S03"],"Shot order differs from brief")
    expected={o["id"]:WorldObjectSpec.model_validate(o).model_dump(mode="json") for o in product_objects(brief)}
    actual={o["id"]:o for o in project["objects"] if o["id"].startswith("product-")}
    brand_offer=(expected==actual and len(actual)==sum(o["id"].startswith("product-") for o in project["objects"])
                 and project["logline"]==brief["offer"] and
                 all(s["dialogue"]==b["line"] and s["screen_title"]=={"brand":brief["client"].upper(),
                          "headline":b["headline"],"detail":b["detail"],
                          "action":brief["call_to_action"] if i==2 else ""} for i,(s,b) in enumerate(zip(cuts,brief["script"],strict=True))))
    require(brand_offer,"Product geometry, design copy or dialogue differs from brief")
    header,*frames=map(json.loads,tpath.read_text(encoding="utf8").splitlines())
    from run_commercial import verify_container
    timing=verify_container(movie,project); n=timing["frames"]
    require(len(frames)==n==header.get("frames") and header.get("project_id")==project["project_id"] and
            header.get("fps")==25 and header.get("width")==1280 and header.get("height")==720,
            "Incomplete truth timeline or wrong native resolution")
    for i,frame in enumerate(frames):
        ms=Fraction(i,25)
        active=next((s for s in cuts if Fraction(str(s["start_s"]))<=ms<Fraction(str(s["start_s"]))+Fraction(str(s["duration"]))),None)
        require(frame["frame"]==i and active and frame["scene_id"]==active["id"] and abs(frame["time_s"]-float(ms))<1e-6,
                "Missing, reordered or mismatched truth frame")
    measurements={}
    for cut in cuts:
        rows=[r for r in frames if r["scene_id"]==cut["id"]]
        counts={k:sum(any(e["id"]==k and e["visible_pixels"]>=200 for e in row["entities"]) for row in rows)
                for k in sorted(parts)}
        host=[e for row in rows for e in row["entities"] if e["id"]=="pi" and e["visible_pixels"]>=1500]
        measurements[cut["id"]]={"frames":len(rows),"visible_part_frames":counts,"pi_visible_samples":len(host),
                                     "visible_expressions":sorted({e["expression"] for e in host})}
    decoded=sampled_pixels(project,movie,frames,parts)
    wav=subprocess.check_output(["ffmpeg","-v","error","-i",str(movie),"-vn","-ac","1","-ar","8000","-f","s16le","-"])
    pcm=np.frombuffer(wav,dtype="<i2").astype(float)/32768
    rms=float(np.sqrt(np.mean(pcm**2)))
    show=measurements["S01"]; pack=measurements["S02"]; close=measurements["S03"]
    checks={"widescreen_mp4_with_audio":True,"duration_12_to_20_seconds":12<=float(timing["video_seconds"])<=20,
            "frame_and_audio_timing":True,"audible_track":rms>.025,
            "visible_host_and_speech":show["pi_visible_samples"]>=.9*show["frames"] and len(set(show["visible_expressions"])&{"D1","D2","D3","D4"})>=3,
            "visible_product":all(pack["visible_part_frames"][k]==pack["frames"] for k in brief["product_plan"]["critical_parts"]),
            "brand_and_offer":brand_offer,
            "usable_call_to_action":close["frames"]/25>=2.5 and all("cta_mae" in row for row in decoded if row["scene"]=="S03")}
    return {"schema":"creative-academy/commercial-exam-1","reviewer":"Read-only automated version 2 examiner",
            "project":project["project_id"],"movie_sha256":sha(movie),"project_sha256":sha(ppath),"truth_sha256":sha(tpath),
            "verdict":"pass" if all(checks.values()) else "revise","checks":checks,"revision":revision,
            "observed":{"frames":n,"duration_s":float(timing["video_seconds"]),"audio_rms":round(rms,4),"scenes":measurements,
                        "native_replay_samples":decoded,"scope":"9 decoded frames against same software renderer; full truth label coverage, not independent physical or actor evidence"},
            "customer_evaluation":{"status":"simulated","decision":"ready for portfolio review" if all(checks.values()) else "revision requested"}}

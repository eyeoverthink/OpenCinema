"""Complete same-renderer frame replay and conservative phone-size proxy.
Not renderer independence, authentication, OCR or localized tamper detection.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path
import subprocess
import numpy as np

ROOT=Path(__file__).resolve().parents[2]
for path in (ROOT/"pilot/tools",ROOT/"backend"):
    if str(path) not in sys.path: sys.path.insert(0,str(path))

from product_plan import require
from opencinema.render.software_3d import render_frame_pil

def mae(a,b):
    return float(np.abs(a.astype(np.int16)-b.astype(np.int16)).mean())


def visible_phone(entity, width, height, host=False):
    if not entity or not entity.get("bbox_px"):
        return False
    x0,y0,x1,y1=entity["bbox_px"]
    require(0<=x0<x1<=width and 0<=y0<y1<=height,"Invalid bbox")
    scale=360/width
    return (entity["visible_pixels"]>= (1500 if host else 160) and
        (y1-y0)*scale>= (30 if host else 5) and (x1-x0)*scale>=5)


def full_replay(project, movie, truth_path, critical, frame_count, width=1280, height=720):
    header,*rows=map(json.loads,Path(truth_path).read_text(encoding="utf-8").splitlines())
    require(header["schema"]=="opencinema/renderer-truth-1" and header["project_id"]==project["project_id"] and
            header["width"]==width and header["height"]==height and header["fps"]==project["fps"] and
            header["frames"]==frame_count==len(rows),"Incomplete truth or resolution mismatch")
    stride=width*height*3; fps=project["fps"]
    proc=subprocess.Popen(["ffmpeg","-nostdin","-v","error","-i",str(movie),"-map","0:v:0",
        "-pix_fmt","rgb24","-f","rawvideo","-"],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    max_full=max_roi=max_title=0.; counts={k:0 for k in critical}; host_count=0
    co_run=co_max=0; previous=None; verified=0; failed=[]; frames_with_all=0; audible_exp=set()
    cta_frames=0; last_scene=project["scenes"][-1]
    try:
        for i,declared in enumerate(rows):
            raw=proc.stdout.read(stride)
            require(len(raw)==stride,f"Decoded timeline ended at frame {i}")
            actual=np.frombuffer(raw,dtype=np.uint8).reshape(height,width,3)
            truth={}
            expected=np.asarray(render_frame_pil(project,i/fps,width,height,show_hud=False,
                                                 show_subtitles=False,ground_truth=truth))
            require(declared["frame"]==i and declared["scene_id"]==truth["scene_id"] and
                    abs(declared["time_s"]-i/fps)<1e-6,f"Truth timing differs at frame {i}")
            d={e["id"]:e for e in declared["entities"]}; obs={e["id"]:e for e in truth["entities"]}
            require(len(d)==len(declared["entities"]) and set(d)==set(obs) and
                all(all(d[k].get(f)==obs[k].get(f) for f in ("visible_pixels","bbox_px","expression"))
                    for k in obs),f"Truth label differs at frame {i}")
            error=mae(actual,expected); title=mae(actual[:,:round(width*.43)],expected[:,:round(width*.43)])
            roi=0.
            for key in [*critical,"pi"]:
                entity=obs.get(key)
                if entity and entity.get("bbox_px"):
                    x0,y0,x1,y1=entity["bbox_px"]
                    roi=max(roi,mae(actual[y0:y1,x0:x1],expected[y0:y1,x0:x1]))
            max_full=max(max_full,error);max_title=max(max_title,title);max_roi=max(max_roi,roi)
            if error<=12 and title<=12 and roi<=14: verified+=1
            elif len(failed)<20: failed.append({"frame":i,"full":round(error,3),"title":round(title,3),"region":round(roi,3)})
            host=visible_phone(obs.get("pi"),width,height,True)
            visible={k:visible_phone(obs.get(k),width,height) for k in critical}
            for k,v in visible.items(): counts[k]+=int(v)
            host_count+=int(host)
            if host: audible_exp.add(obs["pi"].get("expression",""))
            all_parts=all(visible.values())
            frames_with_all+=int(all_parts)
            if previous!=truth["scene_id"]: co_run=0
            co_run=co_run+1 if host and all_parts else 0
            co_max=max(co_max,co_run);previous=truth["scene_id"]
            if previous==last_scene["id"] and last_scene["screen_title"]["action"]: cta_frames+=1
        require(proc.stdout.read(1)==b"" and proc.wait()==0,"Extra decoded frames or FFmpeg failure")
    finally:
        if proc.poll() is None:
            proc.kill();proc.wait()
        proc.stdout.close()
    return {"decoded_frames":frame_count,"passed_frames":verified,"max_full_mae":round(max_full,3),
            "max_title_mae":round(max_title,3),"max_subject_region_mae":round(max_roi,3),
            "first_failed_frames":failed,"visible_presenter_frames":host_count,
            "visible_expressions":sorted(audible_exp-{None}),"visible_critical_part_frames":counts,
            "all_critical_parts_frames":frames_with_all,"longest_co_visible_frames":co_max,
            "longest_co_visible_seconds":co_max/fps,"final_cta_frames":cta_frames,
            "scope":"all decoded frames and visibility labels replayed against same renderer; bounded mean pixel differences, no local tamper guarantee or independent perception"}


def inspect_pinned_cut(folder, render_checkpoint):
    """Read-only compatibility examiner for an already sealed earlier controller.
    The independent examiner must first validate the original commitment/plan
    using the original pinned runtime. This measures its immutable render only.
    """
    from run_commercial import verify_container
    folder=Path(folder)
    def file_hash(p):
        with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
    record=folder/"render.json"
    require(file_hash(record)==render_checkpoint,"Original external render checkpoint mismatch")
    r=json.loads(record.read_bytes())
    required=("cut.json","cut.mp4","cut.truth.jsonl","recipe.json")
    for name in required:
        require(file_hash(folder/name)==r["files"][name],f"Original artifact changed: {name}")
    project=json.loads((folder/"cut.json").read_bytes())
    recipe=json.loads((folder/"recipe.json").read_bytes())
    timing=verify_container(folder/"cut.mp4",project)
    require(timing==r["timing"],"Original timing differs from pinned render")
    dims=json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0",
        "-show_entries","stream=width,height","-of","json",str(folder/"cut.mp4")]))
    require(dims.get("streams")==[{"width":1280,"height":720}],"Expected native 720p render")
    result=full_replay(project,folder/"cut.mp4",folder/"cut.truth.jsonl",
                       recipe["product_plan"]["critical_parts"],timing["frames"])
    for name in required:
        require(file_hash(folder/name)==r["files"][name],f"Original artifact changed: {name}")
    require(file_hash(record)==render_checkpoint,"Original render changed during inspection")
    result.update(render_checkpoint=render_checkpoint,movie_sha256=r["files"]["cut.mp4"],
                  every_frame_consistent=result["passed_frames"]==timing["frames"],
                  original_direction_validation="must be performed independently on original pinned controller",
                  graduation="not-granted")
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("cut_folder",type=Path)
    p.add_argument("--render-checkpoint",required=True,help="Examiner-held SHA-256 of original render.json")
    a=p.parse_args()
    print(json.dumps(inspect_pinned_cut(a.cut_folder,a.render_checkpoint),indent=2))

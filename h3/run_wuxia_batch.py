#!/usr/bin/env python3
import json, urllib.request, time, os, sys

BASE="http://127.0.0.1:30010"
MODEL="/mnt/sdb1/soft/deploy-models/h3/models/MiniMax-H3"
FR="/mnt/sdb1/soft/deploy-models/qwen-image/out_wuxia/graded"
OUT="/mnt/sdb1/soft/deploy-models/h3/outputs/wuxia"
os.makedirs(OUT, exist_ok=True)

SHOTS = {
 "s01": "Sea of clouds churning slowly between the peaks, mist rolling over the ridgelines, the tiny figure standing motionless on the stone path, a few birds crossing the sky, an extremely slow push-in.",
 "s03": "She stares past the lens, breathing slowly, a bead of sweat running down her temple, the dry leaf drifting past her face, the backlight flickering through the bamboo behind her, one slow blink.",
 "s04": "The three black-clad figures hang in the air and drift slowly downward, robes and sashes trailing, bamboo tops swaying under them, leaves and dust swirling inside the shafts of light.",
 "s05": "She completes the draw in one sweep, the blade flashing across the frame, the straw hat spinning away out of shot, her robe settling, dust kicked up around her bare feet.",
 "s06": "The four fighters exchange a rapid series of blows, blades crossing and sliding, bodies shifting weight, dust and leaves bursting up around their feet, bamboo poles shuddering.",
 "s07": "The blade drives down through the bamboo, splinters exploding outward in slow motion, the cut stalk tumbling away, dust bursting inside the beam of light.",
 "s08": "She slides down the bamboo pole toward the camera, autumn leaves spiralling outward around her, her robe and hair streaming upward along the shaft.",
 "s09": "She holds the stance and lowers the sword slowly, chest rising, dust settling through the shafts of light, the fallen bodies motionless on the leaves.",
 "s10": "She walks away down the bamboo corridor, robe and veil swaying, the mist thickening ahead of her, the light at the far end pulsing softly.",
}
ORDER = ["s01","s03","s04","s05","s06","s07","s08","s09","s10"]

def run(tag, prompt):
    dst = f"{OUT}/{tag}_h3.mp4"
    if os.path.exists(dst) and os.path.getsize(dst) > 50000:
        print(f"[{tag}] exists, skip", flush=True); return True
    body = {"model": MODEL, "prompt": prompt, "seconds": 5, "task": "fl2va",
            "conditions": [{"type":"image","uri":f"file://{FR}/{tag}_graded.png","role":"keyframe","frame_index":0}],
            "target": {"short_edge":480,"aspect_ratio":"21:9","duration_seconds":5.0},
            "num_outputs_per_prompt":1,"num_inference_steps":8,
            "flow_shift":12.0,"audio_flow_shift":3.0,"seed":1101}
    req = urllib.request.Request(BASE+"/v1/videos", data=json.dumps(body).encode(),
                                 headers={"Content-Type":"application/json"})
    t0=time.time()
    try:
        r=json.load(urllib.request.urlopen(req, timeout=120))
    except Exception as e:
        print(f"[{tag}] SUBMIT FAIL {e}", flush=True); return False
    vid=r.get("id"); print(f"[{tag}] job {vid}", flush=True)
    while True:
        try:
            st=json.load(urllib.request.urlopen(BASE+f"/v1/videos/{vid}", timeout=60))
            s=st.get("status")
        except Exception as e:
            print(f"[{tag}] poll err {e}", flush=True); time.sleep(20); continue
        el=time.time()-t0
        if s=="completed":
            try:
                urllib.request.urlretrieve(BASE+f"/v1/videos/{vid}/content", dst)
                print(f"[{tag}] OK {os.path.getsize(dst)}B in {el:.0f}s", flush=True); return True
            except Exception as e:
                print(f"[{tag}] DOWNLOAD FAIL {e}", flush=True); return False
        if s=="failed":
            print(f"[{tag}] FAILED {json.dumps(st)[:400]}", flush=True); return False
        if el > 1800:
            print(f"[{tag}] LOCAL TIMEOUT", flush=True); return False
        time.sleep(20)

ok=0
for tag in ORDER:
    print(f"=== {tag} start {time.strftime('%H:%M:%S')}", flush=True)
    if run(tag, SHOTS[tag]): ok+=1
    print(f"=== {tag} done, {ok}/{len(ORDER)} ok", flush=True)
print(f"ALL DONE {ok}/{len(ORDER)} at {time.strftime('%H:%M:%S')}", flush=True)

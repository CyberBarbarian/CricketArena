"""Render the four-seat showcase as an offline broadcast from trace.jsonl."""
import json
import os
import subprocess
import tempfile
import wave
from functools import lru_cache
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / ".arena/showcase/round-1/r1-g1/trace.jsonl"
OUT = ROOT / ".arena/solo-r1-g1/r1-g1.mp4"
FPS, RATE = 24, 44100
WHITE, GRAY, BG = "#f4f6fe", "#a0aec5", "#0b101e"
COL = ["#64c6ff", "#ff8069", "#ffd682", "#63e2ad"]
TEAM = ["龙兽", "鬼怪", "士兵", "精灵"]
FONTS = Path(os.environ["WINDIR"]) / "Fonts"


def turns(rows):
    names = {i * 100: d["commanders"][0] for i, d in enumerate(rows[0]["decks"])}
    life, out = [40]*4, []
    for r in rows[1:]:
        for e in r["events"]:
            if e["type"] == "zoneChanged":
                names[e["to"]] = e["card"]
    for t in range(1, rows[-1]["turn"]+1):
        batch = [r for r in rows[1:] if r["turn"] == t]
        events = [e for r in batch for e in r["events"]]
        active, = [e["active"] for e in events if e["type"]=="stepBegan" and e["step"]=="untap"]
        spells = [names[r["action"]["card"]] for r in batch if r.get("action",{}).get("kind")=="cast"]
        assert [active]*len(spells) == [e["player"] for e in events if e["type"]=="spellCast"]
        lands = [names[e["card"]] for e in events if e["type"]=="landPlayed"]
        attack = sum(len(e["attackers"]) for e in events if e["type"]=="attackersDeclared")
        block = sum(len(e["blocks"]) for e in events if e["type"]=="blockersDeclared")
        lost = [e["player"] for e in events if e["type"]=="playerLost"]
        old = life.copy()
        for e in events:
            if e["type"]=="lifeChanged":
                life[e["player"]] = e["life"]
        out.extend(lost)
        delta = [v-u for v,u in zip(life,old)]
        yield dict(t=t, active=active, spells=spells, lands=lands, attack=attack, block=block,
                   lost=lost, out=out.copy(), life=life.copy(), delta=delta)


@lru_cache(None)
def font(size, bold):
    return ImageFont.truetype(str(FONTS / ("msyhbd.ttc" if bold else "msyh.ttc")),size)


def label(d,x,y,text,size,color=WHITE,width=1200,anchor="lm",bold=True):
    while d.textlength(text,font=font(size,bold)) > width:
        size -= 1
    d.text((x,y),text,font=font(size,bold),fill=color,anchor=anchor)


def scene(history, commanders, final=False):
    s = history[-1]
    n = s["t"]
    a = s["active"]
    accent = COL[a]
    im = Image.new("RGB",(1280,720),BG)
    d = ImageDraw.Draw(im)
    for k in range(3):
        x = 42 + 12*k
        d.polygon([(x,53),(x+10,30),(x+18,30),(x+8,53)],accent)
    label(d,99,41,"CRICKET  /  ARENA",21)
    label(d,342,41,"四人指挥官    /    对局速览",18,GRAY)
    label(d,1236,41,"ROUND   01     /     GAME   01",18,GRAY,anchor="rm")
    d.line((42,78,1238,78),"#28344a",2)
    for i,c in enumerate(COL):
        y=102+106*i
        gone=i in s["out"]
        tone=GRAY if gone else c
        d.rounded_rectangle((42,y,503,y+94),14,"#151e30" if not gone else "#111725",
                            outline=c if i==a else "#232d40",width=2)
        d.rounded_rectangle((57,y+16,63,y+76),3,tone)
        label(d,81,y+29,TEAM[i],27,tone)
        label(d,159,y+30,"P"+str(i+1),16,GRAY)
        label(d,81,y+66,commanders[i],16,GRAY,274,bold=False)
        delta=s["delta"][i]
        if delta and not final:
            label(d,377,y+39,f"{delta:+}",21,COL[3] if delta>0 else COL[1],anchor="rm")
        label(d,477,y+38,"出局" if gone else str(s["life"][i]),27 if gone else 42,
              GRAY if gone else WHITE,anchor="rm")
        d.rounded_rectangle((375,y+73,477,y+78),2,"#30394d")
        if not gone:
            d.rounded_rectangle((375,y+73,375+int(102*s["life"][i]/60),y+78),2,c)
    label(d,550,119,("FINAL   /   终局" if final else f"TURN    {n:02d}    /    29"),20,accent)
    label(d,1235,119,f'{4-len(s["out"])} 席在场',18,GRAY,anchor="rm")
    title = TEAM[a]+"的回合"
    if s["attack"]:
        title = f'{TEAM[a]}派出 {s["attack"]} 个进攻生物'
    if s["lost"]:
        title = TEAM[a]+"淘汰"+TEAM[s["lost"][0]]
    if final:
        title = TEAM[a]+"获胜"
    label(d,547,181,title,47,WHITE,685)
    d.line((550,230,1236,230),"#29354b",2)
    entries = [("下地",v) for v in s["lands"]] + [("施法",v) for v in s["spells"]]
    if s["attack"]:
        entries.append(("战斗",f'{s["attack"]} 个进攻生物    /    {s["block"]} 组阻挡'))
    if any(s["delta"]):
        entries.append(("生命","     ".join(f"{TEAM[i]}  {v:+}" for i,v in enumerate(s["delta"]) if v)))
    if final:
        entries=[("主将",commanders[a]),("生命",str(s["life"][a]))]
        entries += [("淘汰",f'T{x["t"]}     {TEAM[x["lost"][0]]} 出局') for x in history if x["lost"]]
    if not entries:
        entries=[("回合","无施法或进攻")]
    gap=min(54,256/max(1,len(entries)-1))
    for j,(k,v) in enumerate(entries):
        y=265+gap*j
        label(d,550,y,k,17,accent)
        label(d,633,y,v,min(28,int(gap*.64)),WHITE,600)
    label(d,43,568,"生命走势",18)
    label(d,43,602,"LIFE",15,GRAY)
    for v in (0,20,40,60):
        y=660-1.7*v
        d.line((190,y,1235,y),"#222e43")
        label(d,171,y,str(v),13,GRAY,anchor="rm")
    for i,c in enumerate(COL):
        pts=[(190,592)]
        for h in history:
            pts.append((190+1045*h["t"]/29,660-1.7*max(0,h["life"][i])))
            if i in h["lost"]:
                break
        d.line(pts,c,width=4)
        x,y=pts[-1]
        d.ellipse((x-5,y-5,x+5,y+5),c)
    for v in (1,5,10,15,20,25,29):
        label(d,190+1045*v/29,683,f"T{v}",14,GRAY,anchor="mm")
    return im


def soundtrack(path, scenes):
    audio=np.zeros(round(sum(n for _,n,_ in scenes)*RATE/FPS))
    frame=0
    def note(start,freq,vol,length):
        idx=int(start*RATE)
        t=np.arange(min(int(length*RATE),len(audio)-idx))/RATE
        audio[idx:idx+len(t)] += vol*np.sin(2*np.pi*freq*t)*np.minimum(1,t*100)*np.exp(-5*t/length)
    for _,count,s in scenes:
        now=frame/FPS
        f=[293.66,220,329.63,392][s["active"]]
        note(now,f,.13,1.3)
        note(now+.12,f*1.5,.07,1.2)
        if s["attack"]:
            note(now+.33,73.42,.23,.85)
        if s["lost"]:
            note(now+.55,110,.15,1.8)
        frame+=count
    for j,f in enumerate([196,293.66,392,493.88,587.33]):
        note(now+.7+.18*j,f,.1,2.5)
    with wave.open(str(path),"wb") as w:
        w.setparams((1,2,RATE,0,"NONE","NONE"))
        w.writeframes((np.clip(audio,-1,1)*32767).astype("<i2").tobytes())


def main():
    rows=[json.loads(line) for line in SRC.read_bytes().splitlines()]
    history=list(turns(rows))
    assert rows[-1]["winners"] == [history[-1]["active"]]
    commanders=[d["commanders"][0] for d in rows[0]["decks"]]
    scenes=[]
    for i,s in enumerate(history):
        count=48+12*len(s["spells"])+24*bool(s["attack"])+24*bool(s["lost"])
        scenes.append((scene(history[:i+1],commanders),count,s))
    scenes.append((scene(history,commanders,True),120,history[-1]))
    OUT.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=OUT.parent) as tmp:
        audio=Path(tmp)/"sound.wav"
        movie=Path(tmp)/"game.mp4"
        soundtrack(audio,scenes)
        cmd=[imageio_ffmpeg.get_ffmpeg_exe(),"-loglevel","error","-f","rawvideo","-pix_fmt","rgb24",
             "-s","1280x720","-r",str(FPS),"-i","pipe:0","-i",str(audio),"-c:v","libx264",
             "-threads","4","-preset","veryfast","-crf","17","-pix_fmt","yuv420p",
             "-c:a","aac","-b:a","128k","-movflags","+faststart",str(movie)]
        with subprocess.Popen(cmd,stdin=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW) as p:
            last=None
            for im,count,s in scenes:
                for j in range(count):
                    frame=im.copy()
                    if last and j<9:
                        x=int(1280*(1-j/9)**3)
                        frame.paste(last.crop((0,0,x,720)),(0,0))
                    ImageDraw.Draw(frame).rectangle((0,714,1280*(j+1)/count,719),COL[s["active"]])
                    p.stdin.write(frame.tobytes())
                last=im
            p.stdin.close()
            if p.wait():
                raise RuntimeError("encoding failed")
        movie.replace(OUT)
    print(OUT, sum(n for _,n,_ in scenes)/FPS, OUT.stat().st_size)


if __name__=="__main__":
    main()

"""Play engine states through the local Windows client's preview API, offline."""
import gzip
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unicodedata
import imageio_ffmpeg
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
D=ROOT/".cache/solo"
OUT=ROOT/".arena/solo-r1-g1"
sys.path.insert(0,str(D/"py"))
import brotli

DRIVER=b"""
const send=s=>chrome.webview.postMessage(s);
window.onerror=(msg,file,line,col)=>send('error '+msg+' '+line+':'+col);
window.onunhandledrejection=e=>send('reject '+e.reason);
async function play(){
  const states=await (await fetch('/input')).json();
  const wait=ms=>new Promise(r=>setTimeout(r,ms));
  for(let i=0;i<120&&!window.__arcanePreview;i++)await wait(50);
  if(!window.__arcanePreview) {send('renderer unavailable');send('end');return}
  for(let i=0;i<states.length;i++){
    const [state,samples]=states[i];
    state.stack.reverse();
    window.__arcanePreview.patch(()=>state);
    if(i===0) await wait(1550);
    for(let j=0;j<samples;j++){
      const start=performance.now();
      await wait(samples===1?540:12);
      await new Promise(resolve=>{
       const receive=e=>{if(e.data==='rendered'){chrome.webview.removeEventListener('message',receive);resolve()}};
       chrome.webview.addEventListener('message',receive);
       send('frame');
      });
      await wait(Math.max(0,80-(performance.now()-start)));
    }
  }
  send('end');
}
addEventListener('load',play);
"""


def image_key(text):
    return "".join(ch for ch in unicodedata.normalize("NFKD",text) if ch.isalnum()).lower()


def installed_art(frames):
    """Resolve only cards visible in this replay, never faces of hidden cards."""
    requested=set()
    tokens={}
    def visit(obj):
        if isinstance(obj,list):
            for child in obj:
                visit(child)
        elif isinstance(obj,dict):
            if obj.get("hidden") or obj.get("faceDown"):
                return
            if obj.get("name") and ("zone" in obj or "mana" in obj):
                requested.add(obj["name"])
                if obj.get("tokenImageKey"):
                    tokens[obj["name"]]=obj["tokenImageKey"].lower()
            for child in obj.values():
                visit(child)
    for frame,_ in frames:
        visit(frame)
    root=Path(os.environ["APPDATA"])/"dev.arcanetable.desktop/card-images"
    needed={image_key(n) for n in requested}
    paths={}
    for lang in ("zh-CN","en"):
        for folder in (root/"packs"/lang,root/"downloaded"/lang/"default"):
            if not folder.is_dir():
                continue
            for file in sorted(folder.rglob("*")):
                if file.suffix.lower() not in {".webp",".jpg",".png"}:
                    continue
                stem=file.stem.removesuffix(".full")
                if file.parent.name=="tokens":
                    match=next((name for name,token in tokens.items()
                                if stem==token or re.fullmatch(re.escape(token)+r"_[a-z0-9]+",stem)),None)
                    if not match:
                        continue
                    key=image_key(match)
                else:
                    key=image_key(stem)
                if key in needed and key not in paths and file.is_file():
                    paths[key]=file
    assets={}
    mapping={}
    for name in sorted(requested):
        file=paths.get(image_key(name))
        if file:
            url=f"/art/{len(assets)}{file.suffix}"
            mapping[name]=url
            assets[url.encode()]=file
    print("Card images",len(mapping),"of",len(requested),"unmatched",sorted(requested-set(mapping)),flush=True)
    return mapping,assets


def client_resources(frames):
    mapping,assets=installed_art(frames)
    binary=(Path(os.environ["LOCALAPPDATA"])/"Solo Arcanum/desktop.exe").read_bytes()
    def read(key):
        pos=binary.find(key)
        if pos<0:
            return b""
        i=pos+len(key)
        stream=brotli.Decompressor()
        out=bytearray()
        try:
            while not stream.is_finished() and i<len(binary):
                out.extend(stream.process(binary[i:i+1]))
                i+=1
        except brotli.error:
            return b""
        return out
    home=read(b"/index.html")
    js=re.search(rb'src="(/assets/index-[\w-]+\.js)"',home)[1]
    css=re.search(rb'href="(/assets/index-[\w-]+\.css)"',home)[1]
    def respond(path):
        if path in assets:
            return assets[path].read_bytes()
        if path==js and mapping:
            # Preview mode disables the desktop image loader. Supply the local
            # URLs in its preview image table, in memory only, for 0.4.6.
            module=read(js)
            anchor=b"cardImages:b.useMemo(()=>({...th,...a})"
            if module.count(anchor)!=1:
                raise RuntimeError("unexpected Solo preview image table")
            return module.replace(anchor,anchor[:-2]+b",..."+json.dumps(mapping).encode()+b"})")
        if path.startswith(b"/?"):
            return (b'<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><link rel="stylesheet" href="'+css+
                    b'"><script type="module" src="'+js+b'"></script></head><body><div id="root"></div><script>'+
                    DRIVER+b'</script></body></html>')
        if path==b"/input":
            return json.dumps(frames,ensure_ascii=False).encode()
        if re.fullmatch(rb"/fonts/[\w.-]+\.woff2",path):
            font=Path(os.environ["LOCALAPPDATA"])/"Solo Arcanum/frontend-assets"/path.decode()[1:]
            return font.read_bytes() if font.is_file() else b""
        if path==b"/app-icon.svg" or re.fullmatch(rb"/assets/[\w.-]+\.(?:css|js|woff2|jpg|png|webp)",path):
            return read(path)
        return b""
    return respond


def preview(frames):
    respond=client_resources(frames)
    with subprocess.Popen([D/"surface.exe"],cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          creationflags=subprocess.CREATE_NO_WINDOW) as p:
        try:
            while line:=p.stdout.readline():
                kind,n=line.split()
                data=p.stdout.read(int(n))
                if kind==b"get":
                    body=respond(data)
                    p.stdin.write(str(len(body)).encode()+b"\n")
                    p.stdin.write(body)
                    p.stdin.flush()
                elif kind==b"jpg":
                    yield data
                else:
                    print(data.decode(errors="replace")[:220],flush=True)
        finally:
            p.stdin.close()
            if p.poll() is None and sys.exc_info()[0]:
                p.kill()
        if p.wait():
            raise RuntimeError(f"surface error {p.returncode}")


def verify_video(path,expected):
    # The native UI can replace the table with a dark error panel even while
    # the encoder continues. Check the table area independently of the HUD.
    data=subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(),"-v","error","-xerror",
        "-i",str(path),"-vf","scale=96:54,format=gray","-f","rawvideo","-"],
        creationflags=subprocess.CREATE_NO_WINDOW)
    pixels=np.frombuffer(data,dtype="uint8").reshape((-1,54,96))
    if len(pixels)!=expected:
        raise RuntimeError(f"expected {expected} frames, got {len(pixels)}")
    contrast=pixels[:,5:-1,2:94].std(axis=(1,2))
    if contrast.min()<14:
        raise RuntimeError(f"check blank/error panel near frame {contrast.argmin()}")


def render(frames,names):
    captions=["""[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: HUD,Microsoft YaHei,29,&H00F7F5EE,&H00FFFFFF,&H0011100B,&H0011100B,-1,0,0,0,100,100,0,0,1,1,0,8,0,0,8,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"""]
    def stamp(n):
        s=n*8
        return f"{s//360000}:{s//6000%60:02}:{s//100%60:02}.{s%100:02}"
    timeline=[]
    total=0
    last_life=[40]*4
    for i,s in enumerate(frames):
        players=sorted(s["players"],key=lambda x:x["id"])
        life=[p["life"] for p in players]
        n=10
        if s["stack"]: n=18
        if s["combat"]: n=19
        if life!=last_life: n=21
        if i==0:n=25
        if i==len(frames)-1:n=60
        last_life=life
        text=f'T{s["turnNumber"]:02d}      '
        for p in players:
            j=p["id"]
            color=["FFD592","9292FF","99DAFF","BFF780"][j]
            score="出局" if p["hasLost"] else str(p["life"])
            text+="{\\c&H"+color+"&}"+names[j]+"  "+score+"       "
        if i==len(frames)-1:
            win,=[p for p in players if not p["hasLost"]]
            text+=names[win["id"]]+"获胜"
        captions.append(f"Dialogue: 0,{stamp(total)},{stamp(total+n)},HUD,,0,0,0,,{text}")
        total+=n
        timeline.append((s,n))
    (D/"match.ass").write_text("\n".join(captions),encoding="utf-8-sig")
    movie=D/"render-in-progress.mp4"
    cmd=[imageio_ffmpeg.get_ffmpeg_exe(),"-v","error","-y","-f","mjpeg","-framerate","25/2",
         "-i","pipe:0","-vf","ass=match.ass,fps=25,crop=1920:1080:0:0,scale=out_range=tv,format=yuv420p","-pix_fmt","yuv420p","-c:v","libx264",
         "-crf","17","-preset","veryfast","-threads","4","-movflags","+faststart",str(movie)]
    print("frames",total,"seconds",total*.08,flush=True)
    with subprocess.Popen(cmd,cwd=D,stdin=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW) as encoder:
        stream=preview([(s,min(11,n)) for s,n in timeline])
        for i,(s,n) in enumerate(timeline):
            for j in range(n):
                if j<11:
                    data=next(stream)
                encoder.stdin.write(data)
            if i%25==0:
                print("rendered",i,s["turnNumber"],flush=True)
        if next(stream,None) is not None:
            raise RuntimeError("extra frames")
        encoder.stdin.close()
        if encoder.wait():raise RuntimeError("encode failed")
    verify_video(movie,total*2)
    movie.replace(OUT/"r1-g1-solo.mp4")


def main():
    with gzip.open(OUT/"r1-g1-frames.atrec") as f:
        frames=[r["m"] for r in map(json.loads,f) if r.get("m",{}).get("type")=="state"]
    names=["龙兽","鬼怪","士兵","精灵"]
    defenders={s["turnNumber"]:a["defender"]["id"] for s in frames
               for a in (s["combat"] or {}).get("attackers",[]) if a["defender"]["kind"]=="player"}
    for state in frames:
        active=state["activePlayerId"]
        defender=defenders.get(state["turnNumber"])
        seat=0 if active==0 or defender is None else defender
        if defender is None and state["players"][seat]["hasLost"]:
            seat=next(p["id"] for p in state["players"] if not p["hasLost"] and p["id"]!=active)
        target=active if active!=seat else (defender or 1)
        state["players"].sort(key=lambda p:(p["id"]!=seat,p["id"]!=target))
        state["viewingPlayerId"]=seat
        state["activePlayer"]=names[state["activePlayerId"]]
        for p in state["players"]:
            p["name"]=names[p["id"]]
            p["isYou"]=p["id"]==seat
            p["isControlledLocally"]=p["isYou"]
            # The local hand renderer accepts only revealed cards. Preserve
            # public handCount, omit unknown faces when changing viewpoint.
            if p["isYou"]:
                p["hand"]=[c for c in p["hand"] if not c.get("hidden")]
    if "--check" in sys.argv:
        frames=[frames[i] for i in (160,173,204,205)]
        for i,data in enumerate(preview([(s,1) for s in frames])):
            (D/f"preview-{i}.jpg").write_bytes(data)
        return
    render(frames,names)


if __name__=="__main__":
    main()

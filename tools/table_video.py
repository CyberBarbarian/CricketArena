"""Render verified public engine views as a spectator table and an H.264 movie."""
import asyncio
import base64
import io
import json
import math
import random
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageColor
import numpy as np
from match_video import COL, TEAM, WHITE, GRAY, SRC, OUT, label, imageio_ffmpeg
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import judge

W,H=1440,810
FPS=12
DEST=OUT.with_name("r1-g1-table")
LANDS={"Island","Remote Isle","Mountain","Smoldering Crater","Forest","Plains","Castle Ardenvale"}
PHASE=dict(untap="重置",upkeep="维持",draw="抓牌",main1="战斗前主阶段",beginCombat="战斗开始",
           declareAttackers="宣告进攻",declareBlockers="宣告阻挡",firstStrikeDamage="先攻伤害",
           combatDamage="战斗伤害",endCombat="战斗结束",main2="战斗后主阶段",end="结束")
atlas={}
index={}


def sprite(key,make):
    if key not in index:
        i=str(len(index))
        index[key]=i
        atlas[i]=make()
    return index[key]


def art(name,i,creature):
    # Original miniature landscapes. A fixed seed gives each card its own skyline.
    r=random.Random(name)
    c=ImageColor.getrgb(COL[i])
    im=Image.new("RGB",(180,120))
    d=ImageDraw.Draw(im)
    for y in range(120):
        d.line((0,y,180,y),tuple(int(v*(.31+.66*math.sin(y/80))) for v in c))
    for _ in range(23):
        x,y=r.randrange(180),r.randrange(60)
        d.ellipse((x,y,x+1,y+1),"#fff5c7")
    x,y=r.randint(50,130),r.randint(35,64)
    d.ellipse((x-25,y-25,x+25,y+25),"#fff5cf")
    for j in range(3):
        shade=tuple(int(v*(.55-.18*j)) for v in c)
        pts=[(k,r.randint(34,78)+j*19) for k in range(-10,201,24)]
        d.polygon(pts+[(200,120),(-10,120)],shade)
    ink="#101827"
    if i==3:
        for x in [9,27,46,136,162,176]:
            h=r.randint(40,108)
            for k in range(3):
                b=108-h+20*k
                d.polygon([(x,b),(x-10-4*k,b+42),(x+10+4*k,b+42)],ink)
    if i==2:
        for x in [22,37,55,137,155]:
            h=r.randint(29,77)
            d.rectangle((x,h,x+14,107),ink)
            d.polygon([(x-2,h),(x+7,h-19),(x+16,h)],ink)
            d.rectangle((x+6,h+7,x+8,h+17),"#ffd992")
    if i==0:
        for y in range(87,120,4):
            x=r.randint(0,135)
            d.line((x,y,x+r.randint(14,60),y),"#a5eaff",2)
    if i==1:
        for _ in range(28):
            x,y=r.randrange(180),r.randrange(55,117)
            d.line((x,y,x+4,y-6),"#ffd787",2)
    if creature:
        x=90
        d.polygon([(60,118),(77,69),(102,66),(126,118)],ink)
        d.ellipse((77,42,103,75),ink)
        d.line((81,60,98,60),COL[i],3)
        d.line((112,110,126,31),ink,5)
        d.polygon([(126,19),(118,36),(131,36)],ink)
    return im


def face(card,i,command=False):
    name=card["name"]
    power=card["power"]
    c=COL[i]
    im=Image.new("RGBA",(192,250))
    d=ImageDraw.Draw(im)
    d.rounded_rectangle((2,2,189,247),14,"#090f19",c,5)
    d.rounded_rectangle((11,11,180,239),8,"#202b38")
    im.paste(art(name,i,power is not None).resize((168,112)),(12,64))
    if command:
        d.rectangle((12,118,179,175),"#0a101a")
        label(d,96,146,"主将区",32,c,158,"mm")
    words=name.split(",")[0].split()
    split=min(range(1,len(words)+1),key=lambda j:max(len(" ".join(words[:j])),len(" ".join(words[j:]))))
    for j,line in enumerate([" ".join(words[:split])," ".join(words[split:])]):
        label(d,96,24+j*25 if split<len(words) else 37,line,23,WHITE,165,"mm")
    if power is not None:
        label(d,96,206,f"{power}/{card['toughness']}",39,c,165,"mm")
    else:
        label(d,96,205,"LAND" if name in LANDS else "◆",25,c,165,"mm")
    if card["counters"]:
        d.ellipse((130,123,181,174),"#111922",c,3)
        label(d,155,149,"+"+str(card["counters"][0][1]),23,WHITE,48,"mm")
    if card["tapped"]:
        im=im.transpose(Image.Transpose.ROTATE_270)
    return im


def background():
    y,x=np.mgrid[0:H,0:W]
    a=np.zeros((H,W,3))
    for i in range(4):
        cx,cy=360+720*(i%2),190+430*(i//2)
        f=np.exp(-((x-cx)/390)**2-((y-cy)/220)**2)
        a+=f[:,:,None]*np.array(ImageColor.getrgb(COL[i]))*.115
    a+=np.random.default_rng(0).normal(0,1.6,(H,W,1))
    im=Image.fromarray(np.clip(a+[10,16,23],0,255).astype('uint8'))
    d=ImageDraw.Draw(im)
    for x in (360,1080):
        for y in (227,583):
            for rad in (101,105,124):
                d.ellipse((x-rad,y-rad,x+rad,y+rad),None,"#26323b")
            for j in range(12):
                t=j*math.pi/6
                d.line([(x+math.cos(t)*r,y+math.sin(t)*r) for r in (106,123)],"#34404b",2)
    d.line((719,0,719,H),"#4c5360",2)
    d.rectangle((0,361,W,449),"#090f18","#746246",2)
    return im


def banner(i,seat,active,gone,winner,cmd,grave,delta):
    im=Image.new("RGB",(718,86),"#101923")
    d=ImageDraw.Draw(im)
    c=GRAY if gone else COL[i]
    d.rectangle((0,0,5,86),c)
    if active and not gone:
        d.rectangle((1,1,716,84),outline=c,width=2)
    d.ellipse((15,9,83,77),"#080f18",c,2)
    label(d,49,42,"出局" if gone else str(seat["life"]),23 if gone else 33,c,62,"mm")
    label(d,98,26,f"P{i+1}   {TEAM[i]}",21,c)
    label(d,98,59,cmd.split(",")[0],16,WHITE,151)
    if delta:
        label(d,240,26,f"{delta:+}",19,COL[1] if delta<0 else COL[3],anchor="rm")
    if gone or winner:
        label(d,468,44,"已淘汰" if gone else "赢得对局",25,c,anchor="mm")
        return im
    for k in range(seat["hand"]):
        x=264+k*min(19,126//max(1,seat["hand"]-1))
        d.rounded_rectangle((x,12,x+34,57),4,"#152030",c,1)
        d.polygon([(x+17,22),(x+24,34),(x+17,46),(x+10,34)],c)
    label(d,265,69,f'手牌 {seat["hand"]}',13,GRAY)
    label(d,437,25,f'牌库   {seat["library"]}',16,WHITE)
    label(d,437,58,f'墓地   {grave}',16,GRAY)
    label(d,565,25,"主将区" if seat["command"] else "主将已离区",15,c)
    label(d,565,58,f'放逐   {seat["exile"]}',15,GRAY)
    return im


def table_states(states,cmd):
    attacks,blocks={},{}
    for s in states:
        v=s.get("view")
        terminal=s["winners"] is not None
        if v:
            prev=v
        else:
            v=prev
        events=s["events"]
        kinds={e["type"] for e in events}
        if s["phase"] not in ("declareAttackers","declareBlockers","combatDamage","firstStrikeDamage"):
            attacks,blocks={},{}
        for e in events:
            if e["type"]=="attackersDeclared":
                attacks={x:t["player"] for x,t in e["attackers"]}
            if e["type"]=="blockersDeclared":
                blocks.update(e["blocks"])
        if s["steps"] and not terminal and not kinds.intersection({
            "drew","landPlayed","spellCast","resolved","attackersDeclared","blockersDeclared",
            "lifeChanged","playerLost","damage","tokenCreated","died","untapped","triggerPut","zoneChanged"}):
            continue
        a=s["active"]
        items=[]
        delta=[0]*4
        loss=[]
        for e in events:
            if e["type"]=="lifeChanged":
                delta[e["player"]]+=e["delta"]
            if e["type"]=="playerLost":
                loss.append(e["player"])
        pos={}
        for i,seat in enumerate(s["seats"]):
            z=v["seats"][i]
            gone=z["lost"] or i in loss
            winner=terminal and i in s["winners"]
            x=720*(i%2)
            info=dict(seat,command=bool(z["command"]),exile=len(z["exile"]))
            key=(i,tuple(info.values()),a==i,gone,winner,len(z["graveyard"]),delta[i])
            bar=sprite(key,lambda:banner(i,info,a==i,gone,winner,cmd[i],len(z["graveyard"]),delta[i]))
            items.append([bar,x,0 if i<2 else 724,718,86,"",f"seat{i}"])
            if gone or terminal:
                continue
            cards=[c for c in v["battlefield"] if c["controller"]==i]
            rows=[[c for c in cards if c["name"] in LANDS],
                  [c for c in cards if c["name"] not in LANDS]]
            if z["command"]:
                rows[0]=z["command"]+rows[0]
            for row,group in enumerate(rows):
                y=153+135*row if i<2 else 657-135*row
                spacing=min(108,696/max(1,len(group)))
                for j,c in enumerate(group):
                    ox=round(x+360+(j-(len(group)-1)/2)*spacing)
                    w,h=(105,81) if c["tapped"] else (88,115)
                    if c in z["command"]:
                        w,h=69,90
                    ratio=min(1,(spacing-3)/w)
                    w,h=round(w*ratio),round(h*ratio)
                    oid=c["id"]
                    pos[oid]=(ox,y)
                    key=(json.dumps(c,sort_keys=True),c in z["command"])
                    tile=sprite(key,lambda:face(c,i,c in z["command"]))
                    detail=c["name"]+("  ·  主将区" if c in z["command"] else "  ·  战场")
                    if c["tapped"]:
                        detail+="  ·  已横置"
                    if c["power"] is not None:
                        detail+=f'  {c["power"]}/{c["toughness"]}'
                    items.append([tile,ox-w//2,y-h//2,w,h,detail,str(oid)])
        if terminal:
            # Game over has no engine view. Do not display pre-damage permanents.
            win=s["winners"][0]
            fallen=[e["card"] for e in events if e["type"]=="zoneChanged" and e["to_zone"]=="graveyard"]
            def result():
                im=Image.new("RGB",(910,180),"#101923")
                d=ImageDraw.Draw(im)
                d.rectangle((0,0,909,179),outline=COL[win],width=2)
                label(d,455,52,TEAM[win]+"获胜    /    "+cmd[win],33,COL[win],870,"mm")
                label(d,455,118,"战斗后进入墓地    "+ "  ·  ".join(fallen),21,WHITE,870,"mm")
                return im
            items.append([sprite(("end",win),result),265,142,910,180,"","end"])
        stack=v["stack"] if not terminal else []
        lines=[]
        if not terminal:
            for oid,target in attacks.items():
                if oid in pos:
                    if oid not in blocks.values():
                        lines.append([*pos[oid],720*(target%2)+48,79 if target<2 else 731,"#ff8158"])
            for blocker,attacker in blocks.items():
                if blocker in pos and attacker in pos:
                    lines.append([*pos[blocker],*pos[attacker],"#7ddafa"])
        msg=TEAM[a]+"的回合"
        duration=8
        if "drew" in kinds:
            msg="抓牌"
        if "landPlayed" in kinds:
            land=next(e["card"] for e in events if e["type"]=="landPlayed")
            msg="下地    "+next(c["name"] for c in v["battlefield"] if c["id"]==land)
            duration=14
        if "resolved" in kinds:
            msg="结算"
            duration=10
        if stack:
            msg="   /   ".join(("咒语 " if x["isSpell"] else "异能 ")+x["source"]["name"] for x in reversed(stack))
            duration=21 if "spellCast" in kinds else 12
        if "attackersDeclared" in kinds or "blockersDeclared" in kinds:
            msg=f'{TEAM[a]}  →  {TEAM[next(iter(attacks.values()))]}      {len(attacks)} 攻击'
            if "blockersDeclared" in kinds:
                msg+=f"    {len(blocks)} 阻挡"
            duration=24
        if any(delta):
            msg="      ".join(f"{TEAM[i]}  {n:+}" for i,n in enumerate(delta) if n)
            duration=18
        if loss:
            msg+="     /     "+TEAM[loss[0]]+"出局"
            duration=31
        if terminal:
            msg+="     ·     "+TEAM[s["winners"][0]]+"获胜"
            duration=60
        def ribbon():
            im=Image.new("RGB",(1436,82),"#0a101a")
            d=ImageDraw.Draw(im)
            label(d,25,41,f'T{s["turn"]:02d}',32,COL[a])
            label(d,112,25,TEAM[a],18,COL[a])
            label(d,112,56,PHASE[s["phase"]],17,GRAY)
            label(d,720,41,msg,26,WHITE,870,"mm")
            label(d,1405,25,f'堆叠   {len(stack)}',18,WHITE,anchor="rm")
            label(d,1405,56,f'EDH    /    {s["steps"]:04d}',14,GRAY,anchor="rm")
            return im
        strip=sprite(("strip",s["steps"]),ribbon)
        items.append([strip,2,364,1436,82,msg,"strip"])
        yield dict(items=items,lines=lines,turn=s["turn"],step=s["steps"],frames=duration)

def png(im):
    buf=io.BytesIO()
    im.save(buf,"PNG")
    return "data:image/png;base64,"+base64.b64encode(buf.getvalue()).decode()


def page(bg,scenes):
    data=json.dumps([scenes,{k:png(im) for k,im in atlas.items()}],ensure_ascii=False).replace("</","<\\/")
    html="""<!doctype html><meta charset=utf-8><title>四人指挥官 · R1 G1</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#060b12;color:#eee;font:16px Microsoft YaHei,sans-serif}
main{width:min(100vw,calc((100vh - 68px)*16/9));margin:auto}
#mat{position:relative;aspect-ratio:16/9;background:url(BACK) center/cover}
img,svg{position:absolute}img{transition:left .24s,top .24s;user-select:none}
svg{width:100%;height:100%;pointer-events:none}footer{display:flex;align-items:center;gap:10px;height:62px}
input{flex:1;min-width:30px;accent-color:#6eddb7}button,select{background:#192536;color:white;border:1px solid #435766;padding:8px;border-radius:6px}
button{cursor:pointer}#zoom{position:fixed;pointer-events:none;display:none;background:#0b1320;padding:12px;border:1px solid #b8c7da;border-radius:10px;text-align:center}
#zoom img{position:static;display:block;margin:auto}#zoom div{padding-top:8px}
</style><main><div id=mat></div><footer><button id=back>上一步</button><button id=play>播放</button>
<button id=next>下一步</button><select id=turn></select><input type=range id=seek min=0 value=0>
<select id=speed><option>0.5</option><option selected>1</option><option>2</option><option>4</option></select>倍速</footer></main>
<div id=zoom><img><div></div></div><script>
const [frames,tiles]=DATA,$=id=>document.getElementById(id),mat=$('mat'),zoom=$('zoom');
let at=0,run=false,timer,parts=new Map();
$('seek').max=frames.length-1;
for(const t of new Set(frames.map(f=>f.turn)))$('turn').add(new Option('回合 '+t,t));
function show(n){
 clearTimeout(timer);zoom.style.display='none';at=Math.min(frames.length-1,Math.max(0,n));
 const f=frames[at], ids=new Set();
 for(const [key,x,y,w,h,text,id] of f.items){
  let p=parts.get(id);
  if(!p){p=new Image();mat.append(p);parts.set(id,p)}
  if(p.dataset.key!==key){p.src=tiles[key];p.dataset.key=key}
  ids.add(id);Object.assign(p.style,{left:x/14.4+'%',top:y/8.1+'%',width:w/14.4+'%',height:h/8.1+'%'});
  if(text&&id!=='strip'){
   p.onmousemove=e=>{zoom.firstChild.src=p.src;zoom.lastChild.textContent=text;zoom.style.display='block';
    zoom.style.left=(e.clientX>innerWidth/2?12:innerWidth-zoom.offsetWidth-12)+'px';zoom.style.top='12px'};
   p.onmouseleave=()=>zoom.style.display='none'
  }
 }
 for(const [id,p] of parts)if(!ids.has(id)){p.remove();parts.delete(id)}
 mat.querySelector('svg')?.remove();
 mat.insertAdjacentHTML('beforeend','<svg viewBox="0 0 1440 810">'+f.lines.map(([x,y,u,v,c])=>
 '<line x1="'+x+'" y1="'+y+'" x2="'+u+'" y2="'+v+'" stroke="'+c+'" stroke-width="4" opacity=".85"/><circle cx="'+x+'" cy="'+y+'" r="7" fill="'+c+'"/>').join('')+'</svg>');
 $('seek').value=at;$('turn').value=f.turn;
 if(at===frames.length-1)run=false;
 $('play').textContent=run?'暂停':'播放';
 if(run)timer=setTimeout(()=>show(at+1),1000*f.frames/12/Number($('speed').value))
}
function step(n){run=false;show(n)}
$('play').onclick=()=>{run=!run;show(at===frames.length-1?0:at)};
$('seek').oninput=e=>step(+e.target.value);$('back').onclick=()=>step(at-1);$('next').onclick=()=>step(at+1);
$('turn').onchange=e=>step(frames.findIndex(f=>f.turn===Number(e.target.value)));
onkeydown=e=>{if(e.key==='ArrowRight'||e.key==='ArrowLeft'||e.code==='Space'){
 e.preventDefault();if(e.code==='Space')$('play').click();else step(at+(e.key==='ArrowRight'?1:-1))}};
show(0)
</script>"""
    DEST.with_suffix(".html").write_text(html.replace("BACK",png(bg)).replace("DATA",data),encoding="utf8")


def movie(bg,scenes):
    # Reuse rendered bytes during the pause after each movement.
    tiles={}
    cmd=[imageio_ffmpeg.get_ffmpeg_exe(),"-loglevel","error","-y","-f","rawvideo","-pix_fmt","rgb24",
         "-s","1440x810","-r",str(FPS),"-i","pipe:0","-c:v","libx264","-threads","4",
         "-preset","veryfast","-crf","16","-pix_fmt","yuv420p","-movflags","+faststart",str(DEST.with_suffix(".mp4"))]
    last={}
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        for s in scenes:
            for j in (1,2,3):
                im=bg.copy()
                for key,x,y,w,h,desc,oid in s["items"]:
                    if oid.isnumeric() and j<3:
                        u,v=last.get(oid,(x,405))
                        x,y=round(x+(u-x)*(1-j/3)),round(y+(v-y)*(1-j/3))
                    if (key,w,h) not in tiles:
                        tiles[key,w,h]=atlas[key].resize((w,h),Image.Resampling.LANCZOS)
                    tile=tiles[key,w,h]
                    im.paste(tile,(x,y),tile if tile.mode=="RGBA" else None)
                d=ImageDraw.Draw(im,"RGBA")
                for x,y,u,v,c in s["lines"]:
                    d.line((x,y,u,v),c+"bd",4)
                    d.ellipse((x-6,y-6,x+6,y+6),c)
                    t=math.atan2(v-y,u-x)
                    d.polygon([(u,v)]+[(u-19*math.cos(t+k),v-19*math.sin(t+k)) for k in (-.4,.4)],c)
                raw=im.tobytes()
                for _ in range(1 if j<3 else s["frames"]-2):
                    proc.stdin.write(raw)
            last={p[-1]:p[1:3] for p in s["items"]}
            if s["step"] in (1287,837,1289):
                im.save(DEST.with_name(f'table-{s["step"]}.png'))
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("ffmpeg failed")


if __name__=="__main__":
    states=[]
    result=asyncio.run(judge.replay(SRC,on_state=states.append))
    cmd=[deck["commanders"][0] for deck in json.loads(SRC.open("rb").readline())["decks"]]
    scenes=list(table_states(states,cmd))
    print(result,len(scenes),sum(f["frames"] for f in scenes)/FPS,flush=True)
    bg=background()
    DEST.parent.mkdir(parents=True,exist_ok=True)
    page(bg,scenes)
    movie(bg,scenes)

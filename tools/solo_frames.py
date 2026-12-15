"""Recover native Solo Arcanum state messages for the verified showcase game."""
import gzip
import json
import os
from pathlib import Path
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

from solo_replay import CACHE, ENGINE, OUT, TRACE, digest, probe, native


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def resume(request, entries, n):
    # Ask for the first native frame. The engine may process one AI action before
    # pausing. Only keep the result if the entire emitted prefix is identical.
    req = dict(request, resumeJournal=entries[:n])
    commands=[req]
    if n<len(entries):
        commands.extend(dict(type="command",command=k,paused=True) for k in ("pause","resync"))
    proc = subprocess.run(
        [ENGINE, "--standby"], input=b"".join(json.dumps(q,separators=(",",":")).encode()+b"\n" for q in commands),
        cwd=CACHE, capture_output=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW,
        env=dict(os.environ, ARCANE_FORGE_RES_DIR=str(CACHE/"res"), ARCANE_CACHE_DIR=str(CACHE)))
    check(proc.returncode == 0, proc.stderr.decode(errors="replace")[:300])
    rows = [json.loads(x) for x in proc.stdout.splitlines()]
    check(not any(x["type"]=="error" and x.get("code")!="game_paused" for x in rows), f"engine rejected prefix {n}")
    if n<len(entries):
        rows=rows[:next((i+1 for i,x in enumerate(rows) if x["type"]=="state"),len(rows))]
    journal = [x for x in rows if x["type"]=="record_journal" and "entry" in x]
    if not n<=len(journal)<=min(len(entries),n+1):
        return None, -1
    for i, row in enumerate(journal):
        if i>=n and any(row["entry"][k]!=entries[i][k] for k in ("seat","action")):
            return None,-1
        check(row["seq"] == i and all(row["entry"][k] == entries[i][k] for k in ("seat","action")),
              f"journal divergence at {i}")
    states = [x for x in rows if x["type"] == "state"]
    if not states and n<len(entries):
        return None, -1
    state=states[0]
    check(len(state["players"]) == 4, "not a four-seat frame")
    return state, rows if n==len(entries) else len(journal)-1


def main():
    src = OUT/"r1-g1.atrec"
    validation = json.loads((OUT/"validation.json").read_bytes())
    for path,key in [(src,"record_sha256"),(TRACE,"trace_sha256"),(ENGINE,"engine_sha256")]:
        check(digest(path.read_bytes()) == validation[key], f"unverified {path}")
    with gzip.open(src) as file:
        header, start, *journal = map(json.loads,file)
    trace = [json.loads(x) for x in TRACE.read_bytes().splitlines()][1:]
    entries = [x["m"]["entry"] for x in journal]
    check(len(entries) == len(trace), "trace length")
    header.update(localMode="freeForAll")
    request = dict(start["m"]["start"], localMode="freeForAll", command="start_match",
                   format="commander", ffaSeats=4)
    for deck, key in zip(header["decks"],["humanDeck","aiDeck","opponentAiDeck2","opponentAiDeck3"]):
        path = OUT/f"seat-{deck['seat']}.dck"
        path.write_text(deck["list"], encoding="utf8",newline="\n")
        request[key]=str(path)
    life=[40]*4
    points={}
    lives={}
    for i,row in enumerate(trace):
        dirty=i==0
        for ev in row["events"]:
            if ev["type"]=="lifeChanged":
                life[ev["player"]]=ev["life"]
            if ev["type"] not in ("stepBegan","mulliganDone") or ev.get("step")=="untap":
                dirty=True
        lives[i]=life.copy()
        if dirty or row["kind"]=="gameOver":
            points[i]=life.copy()
    end=len(entries)-1
    final,rows=resume(request,entries,len(entries))
    check([p["life"] for p in final["players"]]==points[end],"terminal life mismatch")
    check([p["id"] for p in final["players"] if not p["hasLost"]]==trace[-1]["winners"],"winner mismatch")
    over,=[x for x in rows if x["type"]=="match_over"]
    begun,=[x for x in rows if x["type"]=="match_started"]
    messages=[x for x in rows if x["type"]=="record_journal"]
    check(len(messages)==len(entries)+1,"incomplete journal")
    def frame(i):
        state,i=(final,end) if i==end else resume(request,entries,i+1)
        if state is None:
            return i,None
        check(state["turnNumber"]==trace[i]["turn"],f"turn mismatch {i}")
        check([p["life"] for p in state["players"]]==lives[i],f"life mismatch {i}")
        return i,state
    with ThreadPoolExecutor(max_workers=2) as pool:
        frames={}
        for i,s in pool.map(frame,points):
            if s is not None:
                frames[i]=s
    turns=sorted({x["turnNumber"] for x in frames.values()})
    check(turns==list(range(1,trace[-1]["turn"]+1)), "incomplete turn coverage")
    # A pass immediately after an event can still expose that same stack or combat.
    for i,row in enumerate(trace):
        for e in row["events"]:
            kind=e["type"]
            if kind in {"spellCast","attackersDeclared","blockersDeclared"}:
                field="stack" if kind=="spellCast" else "combat"
                check(any(frames.get(j,{}).get(field) for j in (i,i+1)),f"missed {kind} at {i}")
    output=[header]
    def emit(msg,t):
        output.append({"k":"out","t":t,"m":msg})
    emit(begun,0)
    emit(messages[0],0)
    clock=0
    for step,item in enumerate(messages[1:]):
        emit(item,clock)
        if step in frames:
            clock+=1100
            emit(frames[step],clock)
    emit(over,clock+1500)
    path=OUT/"r1-g1-frames.atrec"
    path.write_bytes(gzip.compress(b"".join(json.dumps(x,ensure_ascii=False,separators=(",",":")).encode()+b"\n"
                                           for x in output),mtime=0))
    result=probe(path,CACHE)
    check(result["exit_code"]==0 and "Some([PlayerId(3)])" in result["output"],result["output"])
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        samples=native(CACHE,"--atrec-samples",path,tmp)
        pairs=[(v["seat"],v["turn"]) for f in Path(tmp).glob("*.jsonl")
               for v in map(json.loads,f.read_bytes().splitlines())]
        check(samples["exit_code"]==0 and pairs==[(x["actor"],x["turn"]) for x in trace[:-1]],
              "native sample mismatch")
    report=dict(sha256=digest(path.read_bytes()),decisions=len(pairs),frame_steps=list(frames),
                turns=turns,winner=over,
                native_probe=result,desktop_playback_verified=False)
    (OUT/"frames.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    print(len(frames),report["turns"],over)


if __name__=="__main__":
    main()

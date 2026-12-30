"use strict";
const $ = id => document.getElementById(id);
const { title, players, rounds } = window.ARENA;
const html = value => String(value).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;");
const sum = values => values.reduce((n,x) => n+x,0);
const online = location.protocol === "http:";
const states = {open:"提交中", frozen:"已冻结", expired:"已截止", review:"已结算", void:"已作废"};
const finished = rounds.filter(r => r.wins);
let round = rounds.at(-1), tab = "replay", timer;
function nameTag(p) {
  return `<b class="name p${players.indexOf(p)}">${html(p)}</b>`;
}

function eventText(line) {
  return line.replace(/^T(\d+) /, "第 $1 回合 · ")
    .replace(" landPlayed"," 下地").replace(" spellCast"," 施放咒语")
    .replace(" abilityActivated"," 起动异能").replace(" playerLost"," 出局")
    .replace(" lifeChanged "," 生命 ").replaceAll(" => "," → ").replaceAll(" -> "," → ")
    .replace(" attacks x"," 进攻 × ").replace(" blocks x"," 阻挡 × ")
    .replace("cmd_dmg=","指挥官伤害=").replace("empty_library","牌库抓空")
    .replace("poison=","中毒=").replace("life=","生命=")
    .replace(" forfeit "," 判负 · ").replace(/^Winner: Draw$/, "平局").replace(/^Winner: /,"获胜 · ");
}

function standings() {
  const games = sum(finished.map(r => r.games.length));
  const wins = p => sum(finished.map(r => r.wins[p] || 0));
  const sorted = [...players].sort((a,b) => wins(b)-wins(a));
  $("ranking").innerHTML = `<div class="row"><h2>赛季排名</h2>
    <span>${players.length} 人 · ${games} 局 · ${sum(finished.map(r => r.draws))} 平局</span></div>
    <div class="scroll"><table>
    <thead><tr><th>#</th><th>选手</th>${finished.map(r=>`<th>R${r.round}</th>`).join("")}<th>总胜</th><th>胜率</th></tr></thead>
    <tbody>${sorted.map(p=>{
      const rank = sorted.findIndex(other=>wins(other)===wins(p))+1;
      return `<tr><td>${games ? rank : "–"}</td><td>${nameTag(p)}</td>
        ${finished.map(r=>`<td>${r.wins[p]||0}</td>`).join("")}
        <td><strong>${wins(p)}</strong></td>
        <td>${games ? +(wins(p)*100/games).toFixed(1)+"%" : "–"}</td></tr>`;
    }).join("")}</tbody></table></div>`;
}

function renderRound() {
  clearInterval(timer);
  if (!round) {
    $("status").textContent = "等待首轮开启";
    $("switch").hidden = true;
    return;
  }
  const open = online && round.state==="open";
  $("status").innerHTML = `<div class="row"><h2>第 ${round.round} 轮提交</h2>
    <em>${states[round.state]||html(round.state)}</em></div>
    <p>${round.seat_deadlines ? "基础截止时间" : "截止时间"}　${round.deadline_unix ? new Date(round.deadline_unix*1000).toLocaleString("zh-CN",{hour12:false}) : "—"}</p>
    ${players.map((p,i)=>{
      const hash = round.entries[p];
      const deadline = round.seat_deadlines?.[p] ?? round.deadline_unix;
      return `<div class="row entry">${nameTag(p)}
        ${round.seat_deadlines ? `<span>补偿 ${(deadline-round.deadline_unix).toFixed(1)} 秒 · ${new Date(deadline*1000).toLocaleTimeString("zh-CN",{hour12:false})} 截止</span>` : ""}
        <span>${hash ? `✓ <code title="${hash}">${hash.slice(0,8)}</code>` : "未提交"}</span>
        ${open && Date.now() < deadline*1000 ? `<button data-seat="${i}">${hash ? "更新" : "提交"}</button>` : ""}</div>`;
    }).join("")}`;
  $("status").querySelectorAll("button").forEach(b => b.onclick=()=>upload(players[b.dataset.seat]));
  $("review").hidden = !round.wins;
  if (!round.wins) return;
  for (const id of ["deck","replay"]) $(id).classList.toggle("selected",tab===id);
  if (tab==="deck") showDecks();
  else showGames();
}

function showDecks() {
  const previous = finished.filter(r=>r.round<round.round).at(-1);
  $("panel").innerHTML = `<p>${previous ? `与第 ${previous.round} 轮对比 · 展开查看完整牌表` : "首份已结算牌表 · 展开查看主牌"}</p>
    <div class="grid">${players.map(p=>{
      const {commanders,main} = round.decks[p], old = previous?.decks[p];
      const changes = [];
      if (old) {
        if (old.commanders.join()!==commanders.join()) changes.push("原主将　"+old.commanders.join(" / "));
        for (const card of new Set([...Object.keys(main),...Object.keys(old.main)])) {
          const count = cards => Object.hasOwn(cards,card) ? cards[card] : 0;
          const diff = count(main)-count(old.main);
          if (diff) changes.push((diff>0 ? "+" : "")+diff+"　"+card);
        }
        if (!changes.length) changes.push("牌表未变");
      }
      return `<article>${nameTag(p)}<h3>${html(commanders.join(" / "))}</h3>
        <div class="list">${changes.map(html).join("<br>")}</div>
        <details><summary>主牌 · ${sum(Object.values(main))} 张</summary>
          ${Object.entries(main).map(([card,n])=>`<div>${n} × ${html(card)}</div>`).join("")}
        </details></article>`;
    }).join("")}</div>`;
}

function showGames() {
  $("panel").innerHTML = `<div class="games">${round.games.map(({id},i)=>{
    const winner = round.results[id].winner;
    return `<button>第 ${i+1} 局　${winner ? "胜 · "+html(winner) : "平局"}</button>`;
  }).join("")}</div><div id="match"></div>`;
  const buttons = document.querySelectorAll(".games button");
  buttons.forEach((b,i)=> b.onclick=()=>{
    clearInterval(timer);
    buttons.forEach(x=>x.classList.toggle("selected",x===b));
    playGame(round.games[i]);
  });
  buttons[0]?.click();
}

function playGame({id,seats}) {
  const frames = round.timelines?.[id];
  if (!frames?.length) {
    $("match").innerHTML = `<p>按座次　${seats.map(html).join(" / ")}</p><p>本局无战场快照</p>
      <div class="log">${round.results[id].public_log.map(html).join("<br>")}</div>`;
    return;
  }
  const last = frames.length-1;
  $("match").innerHTML = `<p>按座次　${seats.map((p, s) => `${s + 1}. ${html(p)}`).join(" / ")}</p><div class="controls">
    <button id="prev">上一步</button><button id="play" class="primary">▶ 播放</button>
    <button id="next">下一步</button><input id="seek" aria-label="播放进度" type="range" min="0" max="${last}" value="0">
    <output id="position"></output></div><div class="theatre">
    <div><h3 id="turn"></h3><div class="grid" id="board"></div></div>
    <aside><h3>公开事件</h3><div class="log" id="events"></div></aside></div>`;
  let index = 0;
  function stop() {
    clearInterval(timer);
    $("play").textContent = "▶ 播放";
  }
  function draw(i) {
    index=i;
    if (i===last) stop();
    const f=frames[i];
    $("seek").value=i;
    $("position").textContent=`${i+1} / ${last+1}`;
    $("prev").disabled=i===0;
    $("next").disabled=i===last;
    $("play").disabled=!last;
    $("turn").textContent=`回合 ${f.turn}　·　${seats[f.active] ?? "—"}　/　第 ${f.step} 步`+
      (i===last ? "　·　终局（战场为上次记录）" : "");
    $("board").innerHTML=seats.map((p,s)=>{
      const cards = new Map();
      for (const c of f.board[s] || []) cards.set(c,1+(cards.get(c)||0));
      return `<article class="${s===f.active?"active":""}"><div class="row">
        ${nameTag(p)}<strong>♥ ${f.life[s] ?? "—"}</strong></div>
        <div class="cards">${Array.from(cards,([c,n])=>`<span>${html(c)}${n>1?" ×"+n:""}</span>`).join("")||"战场为空"}</div></article>`;
    }).join("");
    // Show recent public actions up to the current frame only.
    let lines = [];
    for (let j=i;j>=0 && lines.length<80;j--) {
      lines = frames[j].events.map(e=>`<div class="${j===i?"current":""}">${html(eventText(e))}</div>`).concat(lines);
    }
    $("events").innerHTML=lines.join("")||"暂无事件";
    $("events").scrollTop=$("events").scrollHeight;
  }
  $("seek").oninput=e=>{ stop(); draw(+e.target.value); };
  $("prev").onclick=()=>{ stop(); draw(index-1); };
  $("next").onclick=()=>{ stop(); draw(index+1); };
  $("play").onclick=()=>{
    if ($("play").textContent==="暂停") return stop();
    if (index===last) draw(0);
    $("play").textContent="暂停";
    timer=setInterval(()=>draw(index+1),900);
  };
  draw(0);
}

async function base64(file) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let raw = "";
  for (let i=0;i<bytes.length;i+=16384) raw+=String.fromCharCode(...bytes.subarray(i,i+16384));
  return btoa(raw);
}

function upload(player) {
  const dialog=$("upload");
  $("recipient").textContent=`第 ${round.round} 轮 · ${player}`;
  $("feedback").textContent=round.entries[player] ? "确认提交会替换本轮已有版本。" : "";
  $("folder").value="";
  $("cancel").onclick=()=>dialog.close();
  dialog.oncancel=e=>{ if ($("send").disabled) e.preventDefault(); };
  $("send").onclick=async()=>{
    $("send").disabled=$("cancel").disabled=true;
    $("feedback").textContent="正在提交…";
    try {
      const files=Object.create(null);
      let deck, size=0;
      for (const file of Array.from($("folder").files)) {
        const [,top,...rest]=file.webkitRelativePath.split("/");
        if (top==="deck.json" && !rest.length) deck=JSON.parse(await file.text());
        if (top!=="bot" || rest.includes("__pycache__")) continue;
        size+=file.size;
        if (size>8*1024*1024) throw Error("bot/ 超出 8 MiB");
        files[rest.join("/")]=await base64(file);
      }
      if (!deck || !files["main.py"]) throw Error("请检查目录中的 deck.json 和 bot/main.py");
      const response=await fetch("/submit",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({round:round.round,player,deck,files})});
      const result=await response.json();
      if (!response.ok || !result.ok) throw Error(result.error||"提交失败");
      location.reload();
    } catch(e) {
      $("feedback").textContent=e.message;
      $("send").disabled=$("cancel").disabled=false;
    }
  };
  dialog.showModal();
}

$("title").textContent=title;
$("refresh").onclick=()=>location.reload();
rounds.forEach((r,i)=>$("round").add(new Option(`第 ${r.round} 轮`,i,false,r===round)));
$("round").onchange=e=>{ round=rounds[e.target.value]; renderRound(); };
for (const id of ["deck","replay"]) $(id).onclick=()=>{ tab=id; renderRound(); };
standings();
renderRound();

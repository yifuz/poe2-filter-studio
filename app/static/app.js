"use strict";
const $ = id => document.getElementById(id);
const all = q => [...document.querySelectorAll(q)];
const esc = s => String(s ?? "").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmt = n => n == null ? "—" : Number(n.toPrecision(4)).toLocaleString("en-US",{maximumFractionDigits:7});
const stamp = t => t ? new Date(t).toLocaleString("zh-CN",{hour12:false}) : tr("未查价");
const icons = {
  refresh:"M20 10A8 8 0 0 0 6 6l-3 4m0-6v6h6m-5 4a8 8 0 0 0 14 4l3-4m0 6v-6h-6",
  layers:"M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5",
  gem:"M2 8l5-5h10l5 5-10 13zM2 8h20M9 3 7 8l5 13 5-13-2-5",
  volume:"M3 9h4l6-5v16l-6-5H3zM16 8q4 4 0 8M19 5q7 7 0 14",
  search:"M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0M15 15l6 6",
  download:"M12 2v13m-5-5 5 5 5-5M3 15v6h18v-6",
  folder:"M2 5h8l2 3h10v12H2z",
  sliders:"M3 6h6m4 0h8M3 17h11m4 0h3M9 3v6h4V3zM14 14v6h4v-6z"
};
const icon = name => `<i aria-hidden="true"><svg viewBox="0 0 24 24"><path d="${icons[name]}"/></svg></i>`;
all("[data-icon]").forEach(e=>e.outerHTML=icon(e.dataset.icon));
let p, state, compiled, rows=[], page=0, pool=null, timer, toastTimer, pending, revision=0, saving=Promise.resolve();
const size=30;
const labels={currency:"基础通货",fragments:"碎片与门票",runes:"符文",essences:"精华",ultimatum:"灵核",expedition:"先祖密藏",ritual:"预兆",vaultkeys:"宝库钥匙",breach:"裂隙",abyss:"深渊",uncutgems:"未切割宝石",lineagesupportgems:"血脉辅助",delirium:"液化情感",incursion:"神庙",idol:"雕像",verisium:"维金",vaal:"瓦尔",uniques:"传奇",pins:"个人规则"};
function toast(msg){
  $("toast").textContent=msg; $("toast").hidden=false;
  clearTimeout(toastTimer); toastTimer=setTimeout(()=>$("toast").hidden=true,5500);
}
async function api(path,body){
  try{
    const method=["policy","settings"].includes(path)?"PUT":"POST";
    const res=await fetch("/api/"+path,body===undefined?{}:{method,headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    const data=await res.json();
    if(res.ok)return data;
    const key=res.status===422?"策略格式无效，请检查字段和分档":errorLabels[data.error]||authLabels.error;
    throw Error(tr(key));
  }catch(e){
    if(e instanceof TypeError||e instanceof SyntaxError)throw Error(tr(authLabels.error));
    throw e;
  }
}
function action(id,fn){
  const el=$(id);
  el.onclick=async()=>{
    el.disabled=true;
    try {await fn()} catch(e){toast(e.message)} finally{el.disabled=false}
  };
}
function getField(key){
  const parts=key.split("."), name=parts.pop();
  return [parts.reduce((v,k)=>v[k],p),name];
}
function controls(){
  all("[data-field]").forEach(el=>{
    const [obj,key]=getField(el.dataset.field);
    if(el.type==="checkbox") el.checked=obj[key]; else el.value=obj[key];
    el.onchange=()=>{
      if(el.type==="number"&&(!el.value||!el.reportValidity())){el.value=obj[key];return}
      obj[key]=el.type==="checkbox"?el.checked:+el.value;
      if(el.dataset.field==="static_sections.jewels")drawPickup();
      if(el.dataset.field==="bases.min_chaos") delete p.category_overrides.bases;
      if(el.dataset.field==="auto_scale_tiers"&&!el.checked) p.tiers=autoTiers();
      drawTiers(); drawPool(); renderBases(); queue();
    };
  });
  if(p.category_overrides.bases) document.querySelector('[data-field="bases.min_chaos"]').value=p.category_overrides.bases;
  $("amount").value=p.min_chaos;
  drawTiers(); drawSound(); drawPool();
}
const autoTiers=()=>Object.fromEntries([...("SABC")].map((k,i)=>[k,+([100,20,4,1][i]*p.min_chaos).toPrecision(12)]));
function drawTiers(){
  $("amount").style.width=Math.max(4.4,String($("amount").value).length*1.1+1.8)+"ch";
  $("slider").value=p.min_chaos;
  $("slider").style.setProperty("--pos",(($("slider").value-.1)/9.9*100)+"%");
  all("[data-min]").forEach(b=>b.classList.toggle("active",+b.dataset.min===p.min_chaos));
  const t=p.auto_scale_tiers?autoTiers():p.tiers;
  $("tiers").innerHTML=[..."SABC"].map(k=>`<label><b>${k}</b>${p.auto_scale_tiers?"≥ "+fmt(t[k])+" C":`<input aria-label="${k} ${tr("档")}" data-tier="${k}" type="number" step="any" min=".001" value="${t[k]}">`}</label>`).join("");
  all("[data-tier]").forEach(el=>el.onchange=()=>{p.tiers[el.dataset.tier]=+el.value;queue()});
}
function minChange(n){
  if(n>0){p.min_chaos=n;$("amount").value=n;drawTiers();queue()}
}
$("chips").innerHTML=[.1,.5,1,2,5].map(n=>`<button data-min="${n}">${n}C</button>`).join("");
all("[data-min]").forEach(b=>b.onclick=()=>minChange(+b.dataset.min));
$("amount").onchange=e=>{if(+e.target.value>0)minChange(+e.target.value);else e.target.value=p.min_chaos};
$("slider").oninput=e=>minChange(+e.target.value);
function drawSound(){
  all("[data-mode]").forEach(b=>{
    b.classList.toggle("active",b.dataset.mode===p.sound_mode);
    b.onclick=()=>{p.sound_mode=b.dataset.mode;drawSound();queue()};
  });
  const n=state.sounds.length;
  $("audioStatus").textContent=(n?tr("本地音频 {0} 个",n):tr("未检测到语音包"))+(!n&&p.sound_mode==="custom_mp3"?" · "+tr("建议切换内置"):"");
  $("audioStatus").title=state.game_dir;
}
const jewelryKeys=["rings","amulets"];
const jewelryPresets=[
  {
    id:"balanced",
    label:"常规打宝",
    tip:"ilvl ≥ 81 · 蓝 T3 / 黄 T4 · 4 戒 4 链（对标 Uber Strict）",
    min_ilvl:81,magic_min_tier:3,rare_min_tier:4,
    rings:["Breach Ring","Gold Ring","Amethyst Ring","Prismatic Ring"],
    amulets:["Solar Amulet","Gold Amulet","Stellar Amulet","Amber Amulet"],
  },
  {
    id:"magic",
    label:"蓝底赌高词",
    tip:"ilvl ≥ 81 · 蓝 T2 / 黄 T4 · 4 戒 3 链（专赌高点伤/稀有度顶级蓝底）",
    min_ilvl:81,magic_min_tier:2,rare_min_tier:4,
    rings:["Breach Ring","Gold Ring","Amethyst Ring","Prismatic Ring"],
    amulets:["Solar Amulet","Gold Amulet","Stellar Amulet"],
  },
  {
    id:"strict",
    label:"极严少弯腰",
    tip:"ilvl ≥ 81 · 蓝 T3 / 黄 T5 · 2 戒 3 链（对标 Uber Plus）",
    min_ilvl:81,magic_min_tier:3,rare_min_tier:5,
    rings:["Breach Ring","Gold Ring"],
    amulets:["Solar Amulet","Gold Amulet","Stellar Amulet"],
  },
];
const sameSet=(a,b)=>a.length===b.length&&a.every(x=>b.includes(x));
function drawPool(){
  const j=p.jewelry_gamble;
  jewelryKeys.forEach((k,i)=>{
    $(k).textContent=tr(["戒指","项链"][i])+" · "+j[k].length;
    $(k).classList.toggle("active",pool===k);
    $(k).onclick=()=>{pool=pool===k?null:k;drawPool()};
  });
  $("jewelryPresets").innerHTML=jewelryPresets.map(pr=>{
    const on=j.min_ilvl===pr.min_ilvl&&j.magic_min_tier===pr.magic_min_tier&&j.rare_min_tier===pr.rare_min_tier&&sameSet(j.rings,pr.rings)&&sameSet(j.amulets,pr.amulets);
    return `<button data-jpreset="${pr.id}" title="${esc(pr.tip)}" class="${on?"active":""}">${pr.label}</button>`;
  }).join("");
  all("[data-jpreset]").forEach(btn=>btn.onclick=()=>{
    const pr=jewelryPresets.find(x=>x.id===btn.dataset.jpreset);
    if(!pr)return;
    j.enabled=true;
    j.min_ilvl=pr.min_ilvl;
    j.magic_min_tier=pr.magic_min_tier;
    j.rare_min_tier=pr.rare_min_tier;
    j.rings=[...pr.rings];
    j.amulets=[...pr.amulets];
    controls();queue();toast(`已切换饰品预设：${pr.label}（${pr.tip}）`);
  });
  $("poolBox").hidden=!pool;
  if(!pool)return;
  const names=[...new Set([...state.jewelry[pool],...j[pool]])];
  $("poolBox").innerHTML=names.map((name,i)=>`<button data-j="${i}" class="${j[pool].includes(name)?"active":""}">${baseIcon(name)}${itemName(name)}</button>`).join("");
  all("[data-j]").forEach(b=>b.onclick=()=>{
    const name=names[b.dataset.j];
    j[pool]=j[pool].includes(name)?j[pool].filter(n=>n!==name):[...j[pool],name];
    drawPool();queue();
  });
}
function metadata(){
  const r=state.rates;
  $("updated").textContent=r?"行情更新于 "+stamp(state.updated):"当前赛季尚无行情，请先刷新市价";
  $("rates").textContent=r?`1C = ${fmt(1/r.exalted)}E · 1D = ${fmt(r.divine)}C`:"汇率待刷新";
  $("dir").value=state.custom_dir;
  $("dir").placeholder=state.game_dir;
  $("export").classList.toggle("primary",state.installed);
  $("download").classList.toggle("primary",!state.installed);
  $("filename").value=state.filter_filename;
  $("autoDir").checked=state.auto_write_filter;
  drawSettings();
  $("sessionState").textContent=state.has_session?"已设置":"未设置";
  syncStatus();renderHealth();
  $("sections").innerHTML=Object.entries(state.sections).map(([k,v])=>`<label><input type="checkbox" data-field="static_sections.${k}">${esc(v)}</label>`).join("");
  p.static_sections={...Object.fromEntries(Object.keys(state.sections).map(k=>[k,true])),...p.static_sections};
  controls();renderBases();
}
async function loadCompiled(id){
  const result=await api("compile");
  if(id!==revision)return;
  renderCompiled(result);
  $("saved").textContent="已保存";
}
function renderCompiled(result){
  compiled=result;
  const s=result.stats;
  $("summary").innerHTML=[["显示",s.shown],["含堆叠",s.stacks],["隐藏",s.hidden],["同底",s.multi]].map(([k,v])=>`<span>${tr(k)}<b>${v}</b></span>`).join("");
  rows=result.items_preview.sort((a,b)=>(b.price_chaos||0)-(a.price_chaos||0));
  const last=$("category").value;
  $("category").innerHTML=`<option value="">${tr("全部类别")}</option>`+[...new Set(rows.map(x=>x.category))].sort().map(k=>`<option value="${esc(k)}">${esc(tr(labels[k]||k))}</option>`).join("");
  $("category").value=last;
  renderTable();renderDiff();renderBases();drawPickup();
}
function queue(reload=false){
  revision++;
  $("saved").textContent=tr("等待保存…");
  $("json").value=JSON.stringify(p,null,2);
  pending={id:revision,body:structuredClone(p),reload:reload||pending?.reload};
  clearTimeout(timer);timer=setTimeout(()=>flush().catch(e=>toast(e.message)),260);
}
function flush(){
  clearTimeout(timer);
  if(pending){
    const {id,body,reload}=pending;
    pending=null;
    saving=saving.catch(()=>{}).then(async()=>{
      try{
        const data=await api("policy",body);
        if(data.write){state.last_write=data.write;syncStatus()}
        if(reload||!data.tiers) state=await api("state");
        if(id!==revision)return;
        if(reload){p=state.policy;metadata();leagueOptions();$("json").value=JSON.stringify(p,null,2)}
        await loadCompiled(id);
      }catch(e){$("saved").textContent=tr("保存或编译失败");throw e}
    });
  }
  return saving;
}
function loot(row){
  if(!row.style)return `<small>${tr("已隐藏")}</small>`;
  const a=Object.fromEntries(row.style.actions.map(l=>[l.split(" ")[0],l.split(" ").slice(1).map(Number)]));
  function color(key,def){
    const [r,g,b,alpha=255]=a[key]||def;
    return `rgba(${r},${g},${b},${alpha/255})`;
  }
  const style=`color:${color("SetTextColor",[255,255,255])};border-color:${color("SetBorderColor",[0,0,0,0])};background:${color("SetBackgroundColor",[0,0,0])};font-size:${(a.SetFontSize?.[0]||38)*.46}px`;
  return `<span class="loot" style="${style}">${row.stack?row.stack+"× ":""}${esc(itemLang==="zh-TW"?state.i18n_items[row.base_type]||row.base_type:row.base_type)}</span>`;
}
function renderTable(){
  const term=$("query").value.toLowerCase().trim(), cat=$("category").value, v=$("visibility").value;
  const filtered=rows.filter(x=>(!cat||x.category===cat)&&
    (!v||({show:x.visible,hide:!x.visible,multi:x.is_multi_base,stack:x.stack,pin:["show","hide"].includes(x.mode)})[v])&&
    [x.base_type,x.name,...(x.uniques||[]).map(u=>u.name)].some(n=>n.toLowerCase().includes(term)||state.i18n_items[n]?.toLowerCase().includes(term)));
  const pages=Math.max(1,Math.ceil(filtered.length/size));
  page=Math.min(page,pages-1);
  $("count").textContent=tr("{0} 条结果",filtered.length);
  $("page").textContent=`${page+1} / ${pages}`;
  $("prev").disabled=!page;$("next").disabled=page===pages-1;
  const list=filtered.slice(page*size,(page+1)*size);
  $("rows").innerHTML=list.map((x,i)=>{
    const d=x.change_24h, name=x.name;
    const list=x.is_multi_base?`<details><summary>${tr("同底 {0} 件 · 按最高价",x.uniques.length)}</summary>${x.uniques.map(u=>`<div>${itemName(u.name)}　${fmt(u.price_chaos)} C</div>`).join("")}</details>`:"";
    const src=x.icon?.startsWith("https://web.poecdn.com/")?`<img loading="lazy" referrerpolicy="no-referrer" src="${esc(x.icon)}" alt="">`:'<div class="placeholder"></div>';
    return `<tr><td><div class="item">${src}<div><strong>${itemName(name)}</strong><small>${x.uniques?itemName(x.base_type):esc(tr(labels[x.category]||x.category))} · ${x.value_override?(x.stack?"达标显示 ≥ "+x.stack:"达标显示"):x.stack?tr("堆叠 ≥")+x.stack:x.tier==="?"?tr("未定价保护"):x.tier||tr("隐藏")}</small>${list}</div></div></td>
    <td><span class="price">${fmt(x.price_chaos)} C</span><small>${fmt(x.price_exalted)} E / ${fmt(x.price_divine)} D</small></td>
    <td class="${d>0?"up":d<0?"down":""}">${d==null?"—":(d>0?"+":"")+d+"%"}</td>
    <td>${loot(x)}</td><td><button data-play="${i}" aria-label="${tr("试听")} ${esc(name)}" title="${tr("试听")}" ${x.visible?"":"disabled"}>${icon("volume")}</button></td>
    <td><select class="pin" data-pin="${i}" aria-label="${esc(x.base_type)} ${tr("个人规则")}">${["auto","show","hide"].map((k,n)=>`<option value="${k}" ${k===x.mode?"selected":""}>${tr(["自动","必显","未达标时隐藏"][n])}</option>`).join("")}</select></td></tr>`;
  }).join("")||`<tr><td colspan="6">${tr("没有匹配的条目，请检查筛选条件或刷新市价。")}</td></tr>`;
  all("[data-play]").forEach(b=>b.onclick=()=>play(list[b.dataset.play]));
  all("[data-pin]").forEach(sel=>sel.onchange=()=>{
    const x=list[sel.dataset.pin];
    if(x.is_multi_base&&sel.value==="hide"&&!confirm(tr("未达价值门槛时隐藏 {0} 的所有传奇，包括 {1}？",x.base_type,x.name))){renderTable();return}
    const aliases=[x.base_type,...(x.uniques||[]).map(u=>u.name)];
    for(const n of aliases)delete p.pins.show[n];
    p.pins.hide=p.pins.hide.filter(n=>!aliases.includes(n));
    if(sel.value==="hide")p.pins.hide.push(x.base_type);
    if(sel.value==="show")p.pins.show[x.base_type]=x.tier&&x.tier!=="?"?x.tier:"A";
    queue();
  });
}
let ctx, audio;
async function play(x){
  audio?.pause();
  const file=x.style.sound?.split("\\").pop();
  if(p.sound_mode==="custom_mp3"&&state.sounds.includes(file)){
    audio=new Audio("/api/audio/"+encodeURIComponent(file));
    audio.volume=p.sound_volume/300;
    try{await audio.play();return}catch{toast(tr("音频无法播放，使用模拟音"))}
  }
  ctx??=new AudioContext();await ctx.resume();
  const note=ctx.createOscillator(),gain=ctx.createGain(),t=ctx.currentTime;
  note.frequency.value=({S:880,A:740,B:590,C:494})[x.tier]||660;
  gain.gain.setValueAtTime(.09*p.sound_volume/300,t);
  gain.gain.linearRampToValueAtTime(0,t+.28);
  note.connect(gain).connect(ctx.destination);note.start();note.stop(t+.3);
}
let hideMarket=localStorage.getItem("hide_market_table")!=="0";
function applyMarketFold(){
  $("marketBody").hidden=hideMarket;
  $("toggleMarket").textContent=hideMarket?"展开列表":"收起列表";
}
$("toggleMarket").onclick=()=>{hideMarket=!hideMarket;localStorage.setItem("hide_market_table",hideMarket?"1":"0");applyMarketFold()};
applyMarketFold();
for(const id of ["query","category","visibility"])$(id).oninput=()=>{
  page=0;
  if(hideMarket&&($("query").value.trim()||$("category").value||$("visibility").value)){
    hideMarket=false;localStorage.setItem("hide_market_table","0");applyMarketFold();
  }
  renderTable();
};
$("prev").onclick=()=>{page--;renderTable()};
$("next").onclick=()=>{page++;renderTable()};

let baseFilter="all", expanded=false, baseLimit=72;
function bandLabel(x){
  if(x.source==="pin")return "全部";
  const lo=x.min_ilvl,hi=x.max_ilvl;
  return !hi||hi===100?"≥ "+lo:hi===lo?String(lo):lo+"–"+hi;
}
$("baseSearch").oninput=()=>{baseLimit=72;renderBases()};
$("moreBases").onclick=()=>{baseLimit+=72;renderBases()};
let hideSelected=localStorage.getItem("hide_selected_bases")!=="0";
let hideLinked=localStorage.getItem("hide_linked_bases")!=="0";
function applyListFold(){
  $("selectedWrap").hidden=hideSelected;
  $("toggleSelected").textContent=hideSelected?"展开列表":"收起列表";
  $("linked").hidden=hideLinked;
  $("toggleLinked").textContent=hideLinked?"展开列表":"收起列表";
}
$("toggleSelected").onclick=()=>{hideSelected=!hideSelected;localStorage.setItem("hide_selected_bases",hideSelected?"1":"0");applyListFold()};
$("toggleLinked").onclick=()=>{hideLinked=!hideLinked;localStorage.setItem("hide_linked_bases",hideLinked?"1":"0");applyListFold()};
applyListFold();
const baseKey=x=>x.base_type+"|"+x.min_ilvl;
const authLabels={ok_logged_in:"连接正常（已带 POESESSID），可单件查价",ok_anonymous:"连接正常（免登录直连可用），可单件查价",auth_invalid:"登录请求被拒，请检查会话或站点限制",blocked:"访问被拦截",rate_limited:"请求受限，请稍后重试",error:"请求失败，请检查网络和设置"};
const errorLabels={...authLabels,invalid_filter:"未找到有效的 DropSense 策略，请选择新版过滤器或原来的 policy.json。",trade_busy:"查询中或冷却中，请稍后再试",invalid_dir:"请输入有效的本机目录",invalid_filename:"文件名无效，请使用单个 .filter 文件名",invalid_cookie:"会话格式无效"};
function baseIcon(name, fallbackUrl){
  const url = fallbackUrl || state?.base_icons?.[name];
  if (url && (url.startsWith("https://cdn.poe2db.tw/") || url.startsWith("https://web.poecdn.com/"))) {
    return `<img class="bicon" loading="lazy" referrerpolicy="no-referrer" src="${esc(url)}" alt="">`;
  }
  return "";
}
function itemName(name){
  const local=state.i18n_items[name];
  if(!local||itemLang==="en")return esc(name);
  return `<span title="${esc(name)}">${esc(local)}</span>`;
}
function syncStatus(){
  const w=state.last_write;
  $("sync").textContent=state.foreign_filter?"目标不是 DropSense 文件，已暂停自动覆盖":!state.installed?tr("未设置导出目录 · 指定目录后可自动覆盖"):
    !state.auto_write_filter?tr("自动覆盖已关闭"):
    !w||w.filename!==state.filter_filename?tr("等待首次写入"):
    `✓ ${tr(!w.changed?"内容未变":w.mode==="auto"?"已自动覆盖":"已手动写入")} ${w.filename} · ${new Date(w.written_at).toLocaleTimeString("zh-CN",{hour12:false})}`;
}
function renderHealth(){
  const h=state.base_pricing_health,check=h.auth_check;
  const bulk=h.mode==="way";
  $("health").textContent=bulk?`POE2WAY · ${h.equipment_count} 种装备 · ${h.missing_rate?"缺少汇率":h.state==="stale"?"缓存已过期":h.priced_count+" 档有效报价"}`:"待获取 POE2WAY 行情 · 点击刷新市价";
  $("health").closest(".health").dataset.status=bulk?h.state:"unfetched";
  $("baseHealth").textContent=check?tr(authLabels[check.status]):"单件查询尚未测试";
  all("[data-percentile]").forEach(btn=>{
    const active=p.bases.percentile===btn.dataset.percentile;
    btn.classList.toggle("active",active);
    btn.setAttribute("aria-pressed",String(active));
    btn.onclick=()=>{
      p.bases.percentile=btn.dataset.percentile;
      renderHealth();queue(true);
    };
  });
  if(!$("testSession").disabled)
    $("authResult").textContent=check?[tr(authLabels[check.status]),check.http_status,stamp(check.checked_at)].filter(Boolean).join(" · "):"";
}
function renderPills(){
  const selected=compiled.selected_bases,linked=compiled.hot_linked_bases;
  const pins=selected.filter(x=>x.source==="pin").length;
  $("breakdown").textContent=tr("已入选 {0} 个（按价达标 {1} · 手动必显 {2}）",selected.length,selected.length-pins,pins);
  $("hotTitle").textContent=tr("当前联动底材 · {0} 个",linked.length);
  const cache=new Map(state.base_prices.map(x=>[baseKey(x),x]));
  function chips(list,canRemove){
    return list.map(x=>{
      const iconUrl=cache.get(baseKey(x))?.icon;
      return `<span class="pill" title="${esc(x.note)}">${baseIcon(x.base_type,iconUrl)}${itemName(x.base_type)}<small>ilvl ${bandLabel(x)}</small><b>${x.source==="pin"?tr("必显"):fmt(x.price_chaos)+" C"}</b>${canRemove?`<button data-exclude="${esc(x.base_type)}" aria-label="${tr("必藏")} ${esc(x.base_type)}">×</button>`:""}</span>`;
    }).join("");
  }
  $("selected").innerHTML=chips(expanded?selected:selected.slice(0,20),true)||tr(state.base_pricing_health.priced_count?"暂无符合条件的底材":"尚未拉取白底市价，当前无按价入选的白底");
  $("linked").innerHTML=chips(linked,false)||tr("暂无符合条件的底材");
  $("expand").hidden=selected.length<=20;
  $("expand").textContent=tr(expanded?"收起":"展开全部");
  all("[data-exclude]").forEach(btn=>btn.onclick=()=>{
    const name=btn.dataset.exclude;
    p.bases.pin_show=p.bases.pin_show.filter(x=>x!==name);
    if(!p.bases.pin_hide.includes(name))p.bases.pin_hide.push(name);
    queue();
  });
}
function goBases(filter){
  baseFilter=filter;baseLimit=72;$("baseSearch").value="";document.querySelector("[data-tab=bases]").click();
  renderBases();$("baseFilters").scrollIntoView({block:"center"});
}
$("expand").onclick=()=>{expanded=!expanded;renderPills()};
$("jump").onclick=()=>goBases("selected");
function renderBases(){
  if(!compiled)return;
  renderPills();

  const units=new Map(rows.filter(x=>x.api_id).map(x=>[x.api_id,x.base_type]));
  const cache=new Map(state.base_prices.map(x=>[baseKey(x),x]));
  const selected=new Map(compiled.selected_bases.map(x=>[baseKey(x),x]));
  const hot=new Set(compiled.hot_linked_bases.map(baseKey));
  const b=p.bases;
  const candidates=new Map(state.candidates.map(c=>[baseKey(c),c]));
  for(const [key,c] of selected)if(!candidates.has(key))candidates.set(key,c);
  const sets={all:[...candidates.values()],selected:[...selected.values()],linked:[],
              priced:[],unchecked:[]};
  for(const c of state.candidates){
    if(hot.has(baseKey(c)))sets.linked.push(c);
    const row=cache.get(baseKey(c));
    if(!row?.pruned_from&&row?.price_chaos>0)sets.priced.push(c);
    if(!row?.price_chaos)sets.unchecked.push(c);
  }
  $("checked").textContent=tr("缓存 24 小时 · 最近更新 {0} · {1} 个物等档",stamp(state.bases_updated),state.candidates.length);
  $("baseFilters").innerHTML=Object.keys(sets).map((k,i)=>`<button class="${k===baseFilter?"active":""}" data-filter="${k}">${tr(["全部","已入选白底","触发蓝黄联动","有效报价","暂无有效报价"][i])} · ${sets[k].length}</button>`).join("");
  all("[data-filter]").forEach(btn=>btn.onclick=()=>{baseFilter=btn.dataset.filter;baseLimit=72;renderBases()});
  const term=$("baseSearch").value.trim().toLowerCase();
  const matching=sets[baseFilter].filter(c=>!term||[c.base_type,state.i18n_items[c.base_type]].some(n=>n?.toLowerCase().includes(term)));
  matching.sort((a,b)=>(cache.get(baseKey(b))?.price_chaos||0)-(cache.get(baseKey(a))?.price_chaos||0));
  $("moreBases").hidden=matching.length<=baseLimit;
  $("moreBases").textContent="显示更多 · "+Math.min(baseLimit,matching.length)+" / "+matching.length;
  const filtered=matching.slice(0,baseLimit);
  $("groups").innerHTML=[...new Set(filtered.map(x=>x.min_ilvl))].sort((a,b)=>a-b).map(level=>{
    const list=filtered.filter(c=>c.min_ilvl===level);
    return `<details class="panel" data-level="${level}" open><summary>ilvl ${bandLabel(cache.get(baseKey(list[0]))||list[0])} · ${list.length}</summary><div class="group">${list.map(c=>{
      const name=c.base_type, key=baseKey(c), data=cache.get(key), v=data?.price_chaos;
      const idx=b.custom_candidates.findIndex(x=>x.base_type===name&&x.min_ilvl===level);
      const price=data?.expired?"待更新":data?.pruned_from?tr("依物等 {0} 跳过",data.pruned_from):v?fmt(v)+" C":tr(data?"无报价":"未查价");
      const official=data?.comparison||(data?.method!=="way"?data:null);
      const samples=official?.samples||[];
      const quality={high:"高",medium:"中",low:"低",very_low:"极低",invalid:"无效"};
      const basis=v&&data?.method==="way"?data.percentile.toUpperCase()+(data.multiplier<1?" × "+Math.round(100*data.multiplier)+"%":""):"";
      const quote=data?.method==="way"?`<div class="way-prices">${["p10","p25","p50"].map(k=>`<span class="${v&&data.percentile===k?"gold":""}">${k.toUpperCase()} <b>${fmt(data[k])}E</b></span>`).join("")}</div>
        <small class="way-info" title="统计起始日 ${esc(data.price_from)} · 最近挂牌日 ${esc(data.latest)}（UTC）">可信度${quality[data.confidence]} · ${data.count} 条 · 最近 ${esc(data.latest)||"—"}${basis?" · "+basis:""}</small>`:"";
      const url=official?.query_id?"https://www.pathofexile.com/trade2/search/poe2/"+encodeURIComponent(p.league)+"/"+encodeURIComponent(official.query_id):"";
      const evidence=samples.map((s,i)=>`<span class="${i<3?"gold":""}">${fmt(s.amount)} ${itemName(units.get(s.currency)||s.currency)} · ${fmt(s.chaos)} C</span>`).join("");
      return `<article><span class="bname">${baseIcon(name,data?.icon)}<span>${itemName(name)}<small>${esc(c.note)} ${selected.has(key)?tr("已入选白底"):""} ${hot.has(key)?tr("热门联动"):""}</small></span></span><span class="gold" title="${stamp(data?.checked_at)}">${price}</span>
      <select class="pin" data-base="${esc(name)}" aria-label="${tr("白底筛选")} ${esc(name)}"><option>${tr("自动")}</option><option ${b.pin_show.includes(name)?"selected":""}>${tr("必显")}</option><option ${b.pin_hide.includes(name)?"selected":""}>${tr("必藏")}</option></select>
      ${idx>=0?`<button data-remove="${idx}">${tr("移除")}</button>`:""}
      ${quote}<div class="quote-actions row">
        <button data-requote="${esc(key)}" ${baseRun?"disabled":""}>官方单件查价</button>
        ${url?`<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">官方交易 ↗</a>`:""}
        ${official&&!official.expired&&!official.pruned_from?`<details><summary>即时购买 · ${fmt(official.price_chaos)} C · ${samples.length} 家</summary>
        <div class="samples"><small>${stamp(official.checked_at)} · 最低 ${Math.min(3,samples.length)} 家取中位数，换算失败 ${official.excluded||0} 条</small>${evidence||"暂无有效样本"}</div></details>`:""}
      </div></article>`;
    }).join("")}</div></details>`;
  }).join("")||tr("暂无符合条件的底材");
  all("[data-requote]").forEach(btn=>btn.onclick=()=>{
    const item=candidates.get(btn.dataset.requote);
    if(item)startBaseRefresh({mode:"single",base_type:item.base_type,min_ilvl:item.min_ilvl});
  });
  all("[data-base]").forEach(el=>el.onchange=()=>{
    const name=el.dataset.base;
    ["pin_show","pin_hide"].forEach((k,i)=>{
      b[k]=b[k].filter(n=>n!==name);
      if(el.selectedIndex===i+1)b[k].push(name);
    });
    renderBases();queue();
  });
  all("[data-remove]").forEach(el=>el.onclick=()=>{b.custom_candidates.splice(+el.dataset.remove,1);queue(true)});
}
$("addBase").onsubmit=async e=>{
  e.preventDefault();
  const item={base_type:$("baseName").value.trim(),min_ilvl:+$("ilvl").value,note:$("note").value};
  if(p.bases.custom_candidates.some(c=>c.base_type===item.base_type&&c.min_ilvl===item.min_ilvl))return toast(tr("此底材与物等已存在"));
  p.bases.custom_candidates.push(item);queue(true);
  try{await flush();e.target.reset();toast(tr("已添加候选"))}catch(e){p.bases.custom_candidates.pop();toast(e.message)}
};
function renderDiff(){
  const d=compiled.diff_summary;
  $("diffTitle").textContent=d.has_previous?"与上一份行情对比":"首次行情 · 尚无历史对照";
  const defs=[["newly_shown","新增显示"],["upgraded","升档"],["newly_hidden","新增隐藏"],["downgraded","降档"],["protected","无价 / 同底保护"]];
  const nonEmpty=defs.filter(([k])=>d[k].length>0);
  const zeroLabels=defs.filter(([k])=>d[k].length===0).map(([,v])=>v);
  $("diffSummary").textContent=zeroLabels.length?`${zeroLabels.join(" / ")} 均无变动`:"";
  $("diff").innerHTML=nonEmpty.map(([k,v])=>
    `<details><summary>${v} · ${d[k].length}</summary>${d[k].map(n=>`<p>${itemName(n)}</p>`).join("")}</details>`).join("")
    ||`<p class="hint">当前策略下暂无条目变动。</p>`;
}
all("[data-tab]").forEach(b=>b.onclick=()=>all("[data-tab]").forEach(t=>{
  $(t.dataset.tab).hidden=t!==b;t.classList.toggle("active",t===b);
}));
let leagues=[];
function leagueOptions(){
  $("league").innerHTML=[...new Set([p.league,...leagues])].map(n=>`<option>${esc(n)}</option>`).join("");
}
$("league").onchange=()=>{p.league=$("league").value;queue(true)};
let bulkBusy=false;
async function bulkRefresh(onlyBases){
  if(bulkBusy)return;
  bulkBusy=true;
  $("refresh").disabled=$("refreshBases").disabled=true;
  try{
    await flush();
    $("updated").textContent=onlyBases?"正在更新 POE2WAY…":"正在刷新市价与白底行情…";
    const result=await api(onlyBases?"way":"market/refresh",{force:onlyBases});
    await init();
    const msg={updated:"白底行情已更新",cached:"正在使用有效的白底缓存",unavailable:"POE2WAY 暂不可用，保留原缓存，仅有效报价参与筛选"};
    toast((onlyBases?"":result.market_failed?"通货刷新失败，沿用已有汇率 · ":"市价已刷新 · ")+msg[result.way]);
  }finally{
    bulkBusy=false;
    $("refresh").disabled=false;
    $("refreshBases").disabled=!!baseRun;
    metadata();
  }
}
action("refresh",()=>bulkRefresh(false));
action("refreshBases",()=>bulkRefresh(true));
let baseRun=null;
const scanLabels={weapon:"武器",armour:"防具","accessory.ring":"戒指","accessory.amulet":"项链","accessory.belt":"腰带"};
function baseProgressText(run){
  if(run.starting)return tr("正在启动白底查询…");
  const {done,total,current,phase,eta_seconds,rate_wait_seconds,skipped}=run.job;
  const percent=total?Math.round(100*done/total):0;
  const stage={quick:"快速查价",fetching:"即时购买查价",radar_scan:"阶段 1/2：高价热门扫雷",verify:"阶段 1/2：热门底价验证",backfill:"阶段 2/2：自动补齐缺漏/过期底材"};
  const parts=[tr(stage[phase]||"刷新白底"),tr("更新中 {0} / {1} ({2}%)",done,total,percent)];
  if(current){
    const match=current.match(/^(.*) · i(\d+)$/);
    const name=match?.[1]??current;
    const localized=phase==="radar_scan"?tr(scanLabels[name]||name):itemLang==="en"?name:state.i18n_items[name]||name;
    parts.push(tr("当前：{0}",localized+(match?` (ilvl≥${match[2]})`:"")));
  }
  if(skipped)parts.push(tr("已跳过 {0} 个",skipped));
  if(phase==="backfill"&&run.job.phase1_done)parts.unshift("热门报价已就绪");
  if(eta_seconds>0)parts.push(eta_seconds>=60?tr("预计剩余约 {0} 分钟",Math.ceil(eta_seconds/60)):tr("预计剩余 {0} 秒",eta_seconds));
  if(rate_wait_seconds)parts.push(tr("限流等待 {0} 秒",rate_wait_seconds));
  return parts.join(" · ");
}
function renderBaseProgress(){
  const run=baseRun;
  if(!bulkBusy)$("refreshBases").disabled=!!run;
  all("[data-requote]").forEach(el=>el.disabled=!!run);
  const message=run?baseProgressText(run):"";
  for(const [panel,bar,progress,cancel] of [
    ["job","bar","progress","cancel"],["baseJob","baseBar","baseProgress","baseCancel"]
  ]){
    $(panel).hidden=!run;
    if(!run)continue;
    if($(progress).textContent!==message)$(progress).textContent=message;
    $(bar).max=run.job?.total||1;
    if(run.starting)$(bar).removeAttribute("value");
    else $(bar).value=run.job.done;
    $(cancel).disabled=run.starting||run.cancelling;
  }
}
async function syncBaseResults(run,done){
  const id=revision;
  if(pending)return;
  await saving;
  if(baseRun!==run||id!==revision)return;
  const [data,result]=await Promise.all([api("state"),api("compile")]);
  if(baseRun!==run||id!==revision||data.policy.league!==p.league||pending)return;
  const {scrollX,scrollY}=window;
  state=data;
  syncStatus();renderHealth();renderCompiled(result);
  if(window.scrollX!==scrollX||window.scrollY!==scrollY)window.scrollTo(scrollX,scrollY);
  if(run)run.lastSyncedDone=done;
}
async function monitor(run){
  if(baseRun!==run)return;
  const starting=run.starting;
  try{
    const j=await api("jobs/bases");
    if(baseRun!==run)return;
    run.pollFailed=false;
    // Before the start request is acknowledged, status may still describe the previous job.
    if(!starting){
      if(j.status!=="running"){
        baseRun=null;
        renderBaseProgress();
        const error=j.error==="long_quota"?"Trade2 长周期配额已用完，请稍后再试。":authLabels[j.error]||authLabels.error;
        const stopped=j.phase1_done||j.verified?"已停止查询，已刷新的报价已保留":"查询已取消";
        const complete="官方查价完成";
        toast(j.error?tr(error):tr(j.status==="done"?complete:stopped));
        await flush();
        await syncBaseResults(null,0);
        return;
      }
      if(j.phase1_done&&!run.job.phase1_done){
        toast(tr("热门底价已更新，正在自动补齐"));
        run.phaseSync=true;
      }
      run.job=j;
      renderBaseProgress();
      const verified=j.verified??j.done;
      if(!run.syncing&&verified>0&&(run.phaseSync||run.lastSyncedDone===0||verified-run.lastSyncedDone>=3)){
        run.phaseSync=false;
        run.syncing=true;
        syncBaseResults(run,verified).catch(()=>{}).finally(()=>{run.syncing=false});
      }
    }
  }catch(e){
    if(!run.pollFailed)toast(e.message);
    run.pollFailed=true;
  }
  if(baseRun===run)setTimeout(()=>monitor(run),1000);
}
async function startBaseRefresh(options={}){
  if(baseRun)return toast(baseProgressText(baseRun));
  if(!state?.rates)return toast(tr("请先刷新本赛季市价"));
  const run={starting:true,cancelling:false,lastSyncedDone:0};
  baseRun=run;
  renderBaseProgress();
  monitor(run);
  try{
    await flush();
    if(!state.rates)return toast(tr("请先刷新本赛季市价"));
    run.job=await api("fetch-bases",options);
    run.starting=false;
    renderBaseProgress();
  }catch(e){toast(e.message)}
  finally{
    if(run.starting){baseRun=null;renderBaseProgress()}
  }
}
async function cancelBaseRefresh(){
  const run=baseRun;
  if(!run||run.starting||run.cancelling)return;
  run.cancelling=true;
  renderBaseProgress();
  try{await api("jobs/bases/cancel",{})}
  catch(e){run.cancelling=false;renderBaseProgress();toast(e.message)}
}
$("cancel").onclick=$("baseCancel").onclick=cancelBaseRefresh;
const header=document.querySelector("header");
new ResizeObserver(()=>{
  document.documentElement.style.setProperty("--header-height",header.offsetHeight+"px");
}).observe(header);
$("path").onclick=()=>$("pathBox").hidden=!$("pathBox").hidden;
action("saveDir",async()=>{
  await flush();
  await api("settings",{custom_game_dir:$("dir").value,filter_filename:$("filename").value,auto_write_filter:$("autoDir").checked,check_updates:$("checkUpdates").checked});
  $("pathBox").hidden=true;
  await init();toast("设置已保存");
});
all("#itemLang button").forEach(btn=>btn.onclick=async()=>{
  const next=btn.dataset.itemLang;
  if(next===itemLang)return;
  try{
    await flush();
    await api("settings",{item_language:next});
    itemLang=next;localStorage.setItem("item_language",itemLang);applyItemLang();
    renderTable();renderBases();drawPool();renderDiff();renderBaseProgress();drawPickup();
  }catch(e){toast(e.message)}
});
async function checkAuth(save){
  $("authResult").textContent=tr("正在测试连接…");
  $("saveSession").disabled=$("testSession").disabled=true;
  try{
    const result=await api("bases/test-auth",save?{poesessid:$("session").value.trim(),save:true}:{});
    if(save)$("session").value="";
    $("authResult").textContent=tr(authLabels[result.status]);
    await init();$("login").open=true;
    $("authResult").textContent=[tr(authLabels[result.status]),result.http_status,stamp(result.checked_at)].filter(Boolean).join(" · ");
  }catch(e){$("authResult").textContent=e.message}
  finally{$("saveSession").disabled=$("testSession").disabled=false}
}
action("saveSession",()=>checkAuth(true));
action("testSession",()=>checkAuth(false));
async function write(manual){
  await flush();
  if(manual&&!state.installed){
    $("pathBox").hidden=false;
    $("dir").focus();
    toast("未检测到游戏目录，请先指定导出目录路径后再覆盖写入");
    return;
  }
  if(!state.rates&&!confirm(tr("该赛季没有市价缓存，仅导出固定规则与静态规则？")))return;
  if(manual){
    if(state.foreign_filter&&!confirm("目标文件来自其他过滤器，确定备份并覆盖 "+state.filter_filename+"？"))return;
    state.last_write=await api("export",{});
    state.foreign_filter=false;
    syncStatus();toast(tr(state.last_write.changed?"已手动写入":"内容未变")+" "+state.last_write.path);
  }else location.href="/api/export";
}
action("export",()=>write(true));
action("download",()=>write(false));
async function applyJSON(raw){
  let obj;try{obj=JSON.parse(raw)}catch{throw Error(tr("策略格式无效，请检查字段和分档"))}
  await flush().catch(()=>{});
  await api("policy",obj);await init(true);toast(tr("策略已更新"));
}
action("apply",() =>applyJSON($("json").value));
$("import").onclick=()=>$("file").click();
$("file").onchange=async e=>{
  try{
    const file=e.target.files[0];
    if(!file)return;
    if(file.name.toLowerCase().endsWith(".filter")){
      const config=await api("import-filter",{header:await file.slice(0,262144).text()});
      if(confirm("恢复 "+config.league+" 的策略？这将替换当前选项，并沿用本机自动覆盖设置。")){
        await applyJSON(JSON.stringify(config));
      }
    }else await applyJSON(await file.text());
  }catch(err){toast(err.message)}
  e.target.value="";
};
action("saveJson",async()=>{
  await flush();
  const a=document.createElement("a");a.download="policy.json";
  a.href=URL.createObjectURL(new Blob([JSON.stringify(p,null,2)],{type:"application/json"}));
  a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
});
async function init(force=false){
  if(!force)await flush();
  const id=revision;
  const data=await api("state");
  if(id!==revision)return;
  if(!state){
    itemLang=data.item_language==="en"?"en":"zh-TW";
    localStorage.setItem("item_language",itemLang);applyItemLang();
  }
  state=data;p=data.policy;
  metadata();leagueOptions();
  renderBaseProgress();
  $("json").value=JSON.stringify(p,null,2);
  await loadCompiled(id);
}
init().then(()=>{
  if(state.check_updates)checkVersion(false);
  if(state.restored)toast(state.restored);
  if(state.foreign_filter||(!state.installed&&state.detected_dirs.length))$("pathBox").hidden=false;
  if(!baseRun&&state.job.status==="running"){
    baseRun={job:state.job,starting:false,cancelling:false,lastSyncedDone:0};
    renderBaseProgress();
    monitor(baseRun);
  }
  return api("leagues");
}).then(data=>{
  leagues=data.leagues;leagueOptions();
  if(data.offline)toast(tr("赛季列表暂不可用，使用本地缓存"));
}).catch(e=>toast(e.message));

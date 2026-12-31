"use strict";
const pickupTypes={
  currency:["通货策略","layers",["常规","高严","极严"]],
  jewels:["珠宝策略","gem",["常规","极严"]],
  materials:["玩法材料","sliders",["常规","高严","极严"]]
};
const modes=["loose","balanced","strict"];
const pickupTips={
  currency:["Regular · 保留全部 38 种基础通货","Very Strict · 单个崇高、富豪和瓦尔均保留，低阶通货按市价","Uber Plus Strict · 单个崇高和瓦尔保留，富豪改按市价"],
  jewels:["Regular / Very Strict · 全部未鉴定蓝黄珠宝","Uber Plus Strict · 保留全部黄色和失落珠宝，隐藏常规蓝色"],
  materials:["Regular · 保留已匹配材料","Very Strict · 部分符文按市价，维里西姆单个保留","Uber Plus Strict · 维里西姆 ≥30，裂痕和谵妄碎片仍单个保留"]
};
let editing=null;

function pickRows(key){
  return rows.filter(x=>key==="currency"?x.pickup_group==="currency":
    Object.hasOwn(state.presets.groups,x.pickup_group));
}
function updatePick(key=editing){
  if(key==="jewels")p.static_sections.jewels=true;
  const toggle=document.querySelector('[data-field="static_sections.jewels"]');
  if(toggle)toggle.checked=p.static_sections.jewels;
  drawPickup();
  queue();
}
function drawPickup(){
  $("pickupCards").innerHTML=Object.entries(pickupTypes).map(([key,[title,symbol,names]])=>{
    const cfg=p[key], jewel=key==="jewels", off=jewel&&!p.static_sections.jewels;
    const custom=jewel?!!(cfg.magic||cfg.rare||!cfg.protect_corrupted):
      !!(Object.keys(cfg.overrides).length||Object.keys(cfg.groups||{}).length);
    const choices=jewel?["balanced","strict"]:modes;
    const active=jewel&&cfg.preset==="loose"?"balanced":cfg.preset;
    const summary=jewel?["magic","rare"].map((k,i)=>
      (i?"黄":"蓝")+" "+(cfg[k]||state.presets.jewels[cfg.preset][k]).length+" 种").join(" · "):
      pickRows(key).length+" 种"+(key==="currency"?"通货":"材料");
    return '<section class="panel card"><div class="row card-head"><h2>'+icon(symbol)+title+
      '</h2><button class="link-btn" data-edit="'+key+'">'+(editing===key?"收起":"自定义")+
      '</button></div><div class="row pick-presets">'+choices.map((m,i)=>
      '<button title="NeverSink · '+pickupTips[key][i]+'" data-strategy="'+key+'" data-preset="'+m+'" class="'+(!off&&!custom&&active===m?"active":"")+'">'+names[i]+'</button>').join("")+
      '</div><div class="hint">'+(off?"高级设置中已关闭珠宝规则":summary+" · "+(custom?"自定义 · ":"")+
      (custom?"沿用自选规则":"参考 NeverSink "+(jewel&&active==="balanced"?"Regular":[ "Regular","Very Strict","Uber Plus Strict"][modes.indexOf(active)])))+'</div></section>';
  }).join("");
  all("[data-strategy]").forEach(btn=>btn.onclick=()=>{
    const key=btn.dataset.strategy, preset=btn.dataset.preset;
    const cfg=p[key], jewel=key==="jewels";
    if((jewel?(cfg.magic||cfg.rare||!cfg.protect_corrupted):
      Object.keys(cfg.overrides).length+Object.keys(cfg.groups||{}).length)&&
      !confirm("应用预设会清除本区块自定义选项，继续吗？"))return;
    p[key]=jewel?{preset,magic:null,rare:null,protect_corrupted:true}:
      {preset,overrides:{},...(key==="materials"?{groups:{}}:{})};
    if(jewel)p.static_sections.jewels=true;
    updatePick(key);
  });
  all("[data-edit]").forEach(btn=>btn.onclick=()=>{
    editing=editing===btn.dataset.edit?null:btn.dataset.edit;
    $("pickSearch").value="";
    drawPickup();
    if(editing){
      $("pickList").scrollTop=0;
      $("pickupCards").scrollIntoView({block:"start"});
    }
  });
  $("pickupEditor").hidden=!editing;
  if(!editing)return;
  if(document.activeElement?.matches("[data-quantity]"))return;
  const jewel=editing==="jewels", mat=editing==="materials";
  $("pickupTitle").textContent=pickupTypes[editing][0]+" · 自定义";
  $("pickGroup").hidden=$("groupMode").hidden=!mat;
  $("pickSearch").hidden=jewel;
  $("closePick").onclick=()=>{editing=null;drawPickup()};
  $("pickSearch").oninput=drawItems;
  if(mat){
    const select=$("pickGroup"), last=select.value;
    select.replaceChildren(...Object.entries(state.presets.groups).map(([k,v])=>new Option(v,k)));
    if(last)select.value=last;
    select.onchange=()=>{$("pickSearch").value="";$("pickList").scrollTop=0;drawItems()};
  }
  if(jewel)drawJewels();else drawItems();
}
function drawJewels(){
  const j=p.jewels, defaults=state.presets.jewels[j.preset];
  $("pickTip").textContent="仅调整未鉴定蓝、黄珠宝。已鉴定与传奇珠宝沿用原规则。";
  $("pickList").innerHTML=state.presets.jewels.loose.magic.map(n=>
    '<div class="pill">'+baseIcon(n)+'<strong>'+itemName(n)+'</strong>'+
    ["magic","rare"].map((k,i)=>'<label><input type="checkbox" data-rarity="'+k+'" data-gem="'+n+'" '+
    ((j[k]||defaults[k]).includes(n)?"checked":"")+'>'+(i?"黄色":"蓝色")+'</label>').join("")+'</div>').join("")+
    '<label class="pill"><input id="corruptJewels" type="checkbox" '+(j.protect_corrupted?"checked":"")+'>始终显示上述腐化蓝黄珠宝</label>';
  all("[data-rarity]").forEach(el=>el.onchange=()=>{
    const k=el.dataset.rarity;
    j[k]=all('[data-rarity="'+k+'"]:checked').map(x=>x.dataset.gem);
    updatePick();
  });
  $("corruptJewels").onchange=e=>{j.protect_corrupted=e.target.checked;updatePick()};
}
function ruleOptions(selected,inherit,stack){
  const options={inherit,market:"按市价",show:"始终显示",hide:"未达标时隐藏"};
  if(stack)options.stack="堆叠 ≥";
  return Object.entries(options).map(([k,v])=>'<option value="'+k+'" '+
    (selected===k?"selected":"")+'>'+esc(v)+'</option>').join("");
}
function drawItems(){
  const cfg=p[editing], mat=editing==="materials", group=$("pickGroup").value;
  const preset=state.presets[editing][cfg.preset];
  if(mat){
    $("groupMode").innerHTML=ruleOptions(cfg.groups[group]||"inherit","跟随预设",false);
    $("groupMode").onchange=e=>{
      if(e.target.value==="inherit")delete cfg.groups[group];else cfg.groups[group]=e.target.value;
      updatePick();
    };
  }
  $("pickTip").textContent="达到全局价值门槛就显示，开启堆叠计算时按整堆计价。未达标再按个人名单、单品、玩法、预设依次判断。";
  const term=$("pickSearch").value.trim().toLowerCase();
  const list=pickRows(editing).filter(x=>(!mat||x.pickup_group===group)&&
    [x.base_type,state.i18n_items[x.base_type]].some(n=>n?.toLowerCase().includes(term)));
  const box=$("pickList"), scroll=box.scrollTop;
  box.innerHTML=list.map((x,i)=>{
    const n=x.base_type, rule=cfg.overrides[n], max=x.max_stack_size||1;
    const inherited=cfg.groups?.[group]??preset[n]??preset["*"]??"market";
    const label={market:"按市价",show:"全显",hide:"未达标时隐藏"}[inherited]||"≥ "+inherited;
    const mode=typeof rule==="number"?"stack":rule||"inherit";
    return '<div class="pill">'+baseIcon(n,x.icon)+'<strong>'+itemName(n)+'</strong><small>'+
      (x.value_override?(x.stack?"达标显示 ≥ "+x.stack:"达标显示")+" · ":x.mode==="show"?"名单必显 · ":x.mode==="hide"?"名单隐藏 · ":"")+fmt(x.price_chaos)+' C</small>'+
      '<select data-rule="'+i+'" aria-label="'+esc(n)+'">'+ruleOptions(mode,"默认 · "+label,max>1)+'</select>'+
      (mode==="stack"?'<input type="number" aria-label="最低数量" min="2" max="'+max+'" value="'+rule+'" data-quantity="'+i+'">':"")+'</div>';
  }).join("")||'<p class="hint">没有匹配物品，请检查搜索条件或刷新市价。</p>';
  box.scrollTop=scroll;
  all("[data-rule]").forEach(el=>el.onchange=()=>{
    const n=list[el.dataset.rule].base_type;
    if(el.value==="inherit")delete cfg.overrides[n];
    else cfg.overrides[n]=el.value==="stack"?2:el.value;
    updatePick();
    if(el.value==="stack")box.querySelector('[data-quantity="'+el.dataset.rule+'"]')?.select();
  });
  all("[data-quantity]").forEach(el=>el.onchange=()=>{
    const n=list[el.dataset.quantity].base_type;
    if(!el.value||!el.reportValidity()){el.value=cfg.overrides[n];return}
    cfg.overrides[n]=+el.value;updatePick();
  });
}
function drawSettings(){
  $("checkUpdates").checked=state.check_updates;
  $("detected").textContent=(state.active_filter?"游戏选中 "+state.active_filter:"未识别当前过滤器")+
    (state.restored?" · "+state.restored:"");
  $("folders").replaceChildren(...state.detected_dirs.map(d=>new Option(d,d)));
  if(state.detected_dirs.includes(state.game_dir))$("folders").value=state.game_dir;
  $("folders").hidden=$("detect").hidden=!state.detected_dirs.length;
  $("detect").onclick=()=>{$("dir").value=$("folders").value};
  $("appVersion").textContent="v"+state.version;
  document.title="DropSense v"+state.version+" · by Alan Zhang";
  $("checkVersion").textContent="检查更新";
  $("checkVersion").onclick=()=>checkVersion(true);
}
async function checkVersion(manual){
  const btn=$("checkVersion");
  btn.disabled=true;
  try{
    const result=await api("updates");
    if(result.offline){
      if(manual){
        $("release").href="https://github.com/yifuz/poe2-filter-studio/releases/latest";
        $("release").textContent="打开发布页 ↗";
        $("release").hidden=false;
        toast(result.limited?"GitHub 请求受限，可直接查看发布页":"未能获取版本信息，可直接查看发布页");
      }
      return;
    }
    $("release").hidden=!result.newer;
    if(result.newer){
      $("release").href="https://github.com/yifuz/poe2-filter-studio/releases/tag/"+result.tag;
      $("release").textContent="查看新版 "+result.tag+" ↗";
    }else if(manual)toast("已检查 GitHub · 最新发布 "+result.tag+"，无需更新");
  }catch{if(manual)toast("暂时无法连接 GitHub，请稍后重试")}
  finally{btn.disabled=false}
}

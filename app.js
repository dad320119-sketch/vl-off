const SB_URL="https://"+"psqyckmqtzspzqoqpzmf"+".supabase.co";
const SB_KEY="sb_publishable_xVz4crCzvH0vEXHH9YW_vg_5UTHQgjr";
const $=id=>document.getElementById(id);
const esc=s=>String(s||"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

const CATS={
  cold:{n:"Холодная вода",gen:"холодной воды",ico:"💧",bg:"#03a9f4"},
  elec:{n:"Электричество",gen:"электричества",ico:"⚡",bg:"#7e57c2"},
  heat:{n:"Отопление",gen:"отопления",ico:"♨️",bg:"#fbc02d"},
  hot:{n:"Горячая вода",gen:"горячей воды",ico:"🔥",bg:"#ff7043"}
};
const ORGS=[
  "МУПВ «ВПЭС»","КГУП «Примтеплоэнерго»","КГУП «Приморский водоканал»",
  "ООО «УК «Бриз»","ООО «Управляющая компания Ленинского района»",
  "ООО «УК Первомайского района»","ООО «Дальэнергосеть»","ООО «ВладТеплоСервис»",
  "АО «ДРСК» Приморские электрические сети","ООО «УК «Эгершельд-Дом»"
];
const REASONS={
  cold:["Порыв на магистральном водоводе, ведутся сварочные работы","Аварийно-восстановительные работы на сетях ХВС","Замена запорной арматуры в колодце"],
  elec:["Возгорание электропроводки, ведутся ремонтные работы","Аварийное отключение на трансформаторной подстанции","Повреждение кабельной линии 6 кВ"],
  heat:["Порыв теплотрассы, проводится откачка воды и сварка","Планово-предупредительный ремонт на тепловом узле","Снижение параметров теплоносителя на магистрали"],
  hot:["Ремонт бойлерной установки и трубопровода ГВС","Порыв подающего трубопровода горячего водоснабжения","Устранение течи на внутридомовом стояке ГВС"]
};

let houses=new Array(),outages=new Array(),reports=new Array();
let cfg={heatOn:true,lastAutoAt:0,lastBotAt:0};
let myHouseId=localStorage.getItem("vl_my_house")||"H1";
let isDev=localStorage.getItem("vl_is_dev")==="1";
let homeTab="now",curView="home",curHouseId=null,curCat=null;

function vlNow(){return Date.now();}
function vlFmt(ts,withDate=false){
  let opt={timeZone:"Asia/Vladivostok",hour:"2-digit",minute:"2-digit"};
  if(withDate){opt.day="numeric";opt.month="short";}
  return new Date(Number(ts||vlNow())).toLocaleString("ru-RU",opt);
}
function vlHour(ts){
  return Number(new Date(Number(ts||vlNow())).toLocaleString("ru-RU",{timeZone:"Asia/Vladivostok",hour:"2-digit",hour12:false}))%24;
}
function vlDayKey(ts){
  return new Date(Number(ts||vlNow())).toLocaleDateString("ru-RU",{timeZone:"Asia/Vladivostok"});
}
function agoTxt(ts){
  let m=Math.max(1,Math.floor((vlNow()-Number(ts||0))/60000));
  if(m<60)return m+" мин. назад";
  let h=Math.floor(m/60);
  if(h<24)return h+" ч. назад";
  return Math.floor(h/24)+" дн. назад";
}
function toast(t){let e=$("toast");e.textContent=t;e.style.top="14px";clearTimeout(e._t);e._t=setTimeout(()=>e.style.top="-65px",2600);}
function closeMod(){$("mainMod").style.display="none";}
function openMod(html){$("modBody").innerHTML=html;$("mainMod").style.display="flex";}

async function sb(path,method="GET",body=null){
  try{
    let opt={method,headers:{"apikey":SB_KEY,"Content-Type":"application/json","Prefer":"return=representation"}};
    if(body)opt.body=JSON.stringify(body);
    let r=await fetch(SB_URL+"/rest/v1/"+path,opt);
    if(!r.ok)return null;
    let txt=await r.text();return txt?JSON.parse(txt):new Array();
  }catch(e){return null;}
}
async function syncAll(){
  let [hs,os,rs]=await Promise.all([
    sb("vl_houses?select=*&limit=600"),
    sb("vl_outages?order=started_at.desc&limit=200"),
    sb("vl_reports?order=created_at.desc&limit=200")
  ]);
  if(Array.isArray(hs)){
    let cRow=hs.find(x=>x.id==="CFG_MAIN");
    if(cRow&&cRow.district){try{cfg=Object.assign(cfg,JSON.parse(cRow.district));}catch(e){}}
    houses=hs.filter(x=>x.id!=="CFG_MAIN");
  }
  if(Array.isArray(os))outages=os;
  if(Array.isArray(rs))reports=rs;
  await runAutomation();
  repaint();
}

async function saveCfg(){
  await sb("vl_houses?id=eq.CFG_MAIN","PATCH",{district:JSON.stringify(cfg)});
}

function activeKinds(){
  return cfg.heatOn?["cold","elec","heat","hot"]:["cold","elec","hot"];
}

async function runAutomation(){
  if(!houses.length)return;
  let now=vlNow(),changed=false;

  // 1. Авто-закрытие заявок по истечении случайного времени 1–24 часа
  for(let o of outages){
    if(o.status==="active"&&Number(o.end_at||0)>0&&now>=Number(o.end_at)){
      await sb("vl_outages?id=eq."+encodeURIComponent(o.id),"PATCH",{status:"closed"});
      o.status="closed";changed=true;
    }
  }

  // 2. Авто-авария раз в 6–7 часов со случайным закрытием через 1–24 часа
  let gap=(6+Math.random())*3600000;
  if(now-Number(cfg.lastAutoAt||0)>gap){
    cfg.lastAutoAt=now;await saveCfg();
    let h=houses[Math.floor(Math.random()*houses.length)];
    let ks=activeKinds(),k=ks[Math.floor(Math.random()*ks.length)];
    let rList=REASONS[k],rsn=rList[Math.floor(Math.random()*rList.length)];
    let org=ORGS[Math.floor(Math.random()*ORGS.length)];
    let durH=1+Math.floor(Math.random()*24);
    let obj={id:"O_"+now,house_id:h.id,addr:h.addr,district:h.district,kind:k,reason:rsn,org,req_num:"№"+(171000+Math.floor(Math.random()*9000)),status:"active",started_at:now,end_at:now+durH*3600000,is_mass:false};
    await sb("vl_outages","POST",obj);outages.unshift(obj);changed=true;
  }

  // 3. Умные боты-жалобщики (1–2 жалобы раз в ~45 мин, потом сами замолкают без спама)
  if(now-Number(cfg.lastBotAt||0)>45*60000){
    cfg.lastBotAt=now;await saveCfg();
    let h=houses[Math.floor(Math.random()*houses.length)];
    let existing=reports.filter(r=>r.house_id===h.id&&r.status==="new"&&now-Number(r.created_at)<6*3600000);
    if(existing.length<2){
      let ks=activeKinds(),k=ks[Math.floor(Math.random()*ks.length)];
      let cnt=1+Math.floor(Math.random()*2);
      for(let i=0;i<cnt;i++){
        let rep={id:"R_"+(now+i),house_id:h.id,addr:h.addr,kind:k,details:"Подъезд "+(1+Math.floor(Math.random()*4))+", кв. "+(1+Math.floor(Math.random()*120)),status:"new",is_bot:true,created_at:now-i*120000};
        await sb("vl_reports","POST",rep);reports.unshift(rep);
      }
      await checkMassOutage(h,k);changed=true;
    }
  }
  if(changed){
    let [os,rs]=await Promise.all([sb("vl_outages?order=started_at.desc&limit=200"),sb("vl_reports?order=created_at.desc&limit=200")]);
    if(Array.isArray(os))outages=os;if(Array.isArray(rs))reports=rs;
  }
}

async function checkMassOutage(h,k){
  let now=vlNow(),same=reports.filter(r=>r.house_id===h.id&&r.kind===k&&r.status==="new"&&now-Number(r.created_at)<6*3600000);
  let already=outages.some(o=>o.house_id===h.id&&o.kind===k&&o.status==="active");
  if(same.length>=3&&!already){
    let names={cold:"Массовое отключение холодной воды",elec:"Массовое отключение электричества",heat:"Массовое отключение отопления",hot:"Массовое отключение горячей воды"};
    let durH=2+Math.floor(Math.random()*10);
    let obj={id:"O_MASS_"+now,house_id:h.id,addr:h.addr,district:h.district,kind:k,reason:names[k],org:"—",req_num:"№"+(172000+Math.floor(Math.random()*9000)),status:"active",started_at:now,end_at:now+durH*3600000,is_mass:true};
    await sb("vl_outages","POST",obj);
    for(let r of same)await sb("vl_reports?id=eq."+encodeURIComponent(r.id),"PATCH",{status:"approved"});
    toast("⚠️ Массовое отключение открыто автоматически: "+h.addr);
  }
}
function openHome(){curView="home";repaint();}
function openHouse(id){curView="house";curHouseId=id;repaint();}
function openCatList(k){curView="cat";curCat=k;repaint();}
function repaint(){
  $("devHdrBtn").textContent=isDev?"🛠️":"🚪";
  if(curView==="house"&&curHouseId)renderHouse(curHouseId);
  else if(curView==="cat"&&curCat)renderCat(curCat);
  else if(curView==="dev"&&isDev)renderDev();
  else renderHome();
}

function renderHome(){
  let myH=houses.find(x=>x.id===myHouseId)||houses[0]||{id:"H1",addr:"Толстого ул. 45",district:"Ленинский район"};
  let now=vlNow(),todayStr=vlDayKey(now),curH=vlHour(now);
  let actOut=outages.filter(o=>o.status==="active");
  let todayOut=outages.filter(o=>vlDayKey(o.started_at)===todayStr);
  let list=(homeTab==="now")?actOut:todayOut;

  let h='<div class="row-sb" style="margin-bottom:14px"><button class="lnk" style="font-weight:600" onclick="openHouse(\''+myH.id+'\')">'+esc(myH.addr)+'</button><button class="lnk" style="font-size:13px" onclick="openSearch()">[ другой адрес ]</button></div>';
  h+='<h2 style="font-size:21px;font-weight:700;margin-bottom:8px">Аварийность по жалобам</h2>';
  h+='<div style="font-size:13px;color:var(--link);margin-bottom:4px">24 часа (время Владивостока: '+vlFmt(now)+')</div>';

  // Столбиковый график за 24 часа (по часам Владивостока)
  h+='<div class="bars">';
  for(let i=23;i>=0;i--){
    let hr=(curH-i+24)%24,tFrom=now-(i+1)*3600000,tTo=now-i*3600000;
    let segs="";
    activeKinds().forEach(k=>{
      let cnt=reports.filter(r=>r.kind===k&&Number(r.created_at)>=tFrom&&Number(r.created_at)<tTo).length
             +outages.filter(o=>o.kind===k&&Number(o.started_at)>=tFrom&&Number(o.started_at)<tTo).length;
      if(cnt>0)segs+='<div class="seg" style="height:'+Math.min(18,cnt*6)+'px;background:'+CATS[k].bg+'"></div>';
    });
    h+='<div class="bcol" title="'+hr+':00">'+segs+'</div>';
  }
  h+='</div>';

  h+='<h2 style="font-size:21px;font-weight:700;margin:18px 0 8px">'+(homeTab==="now"?"Сейчас в городе":"Всего за сегодня")+'</h2>';
  activeKinds().forEach(k=>{
    let cnt=list.filter(o=>o.kind===k).length;
    h+='<div class="cat-row" onclick="openCatList(\''+k+'\')"><div class="cat-l"><span class="ico-c" style="background:'+CATS[k].bg+'">'+CATS[k].ico+'</span><span class="lnk" style="text-decoration:underline">нет '+CATS[k].gen+'</span></div><span style="font-size:14px;color:var(--txt)">'+cnt+' домов</span></div>';
  });

  h+='<div class="tabs-line"><span>Сегодня:</span>';
  h+='<button class="lnk '+(homeTab==="now"?"tab-a":"")+'" onclick="homeTab=\'now\';renderHome()">сейчас в городе</button><span>|</span>';
  h+='<button class="lnk '+(homeTab==="today"?"tab-a":"")+'" onclick="homeTab=\'today\';renderHome()">общая сводка ('+todayOut.length+')</button></div>';
  if(isDev)h+='<button class="btn" style="margin-top:8px" onclick="curView=\'dev\';renderDev()">🛠️ Открыть панель разработчика (Заявки и жалобы)</button>';
  $("mainView").innerHTML=h;
}

function renderCat(k){
  let c=CATS[k],todayStr=vlDayKey(vlNow());
  let list=(homeTab==="now")?outages.filter(o=>o.status==="active"&&o.kind===k):outages.filter(o=>vlDayKey(o.started_at)===todayStr&&o.kind===k);
  let h='<button class="lnk" style="margin-bottom:10px" onclick="openHome()">← На главную</button>';
  h+='<div style="display:flex;align-items:center;gap:10px;margin-bottom:12px"><span class="ico-c" style="background:'+c.bg+'">'+c.ico+'</span><h3>Нет '+c.gen+' ('+list.length+')</h3></div>';
  if(!list.length)h+='<div class="box"><span style="color:var(--sub);font-size:14px">Отключений в этой категории сейчас нет</span></div>';
  list.forEach(o=>{
    let endTxt=Number(o.end_at||0)>0?("до "+vlFmt(o.end_at,true)):"время окончания неизвестно";
    h+='<div class="box" style="cursor:pointer" onclick="openHouse(\''+o.house_id+'\')"><div class="row-sb"><b>'+esc(o.addr)+'</b><span style="font-size:12px;color:var(--sub)">'+esc(o.district)+'</span></div>';
    h+='<div class="st-red">'+endTxt+'</div><div style="font-size:13px;margin-top:3px">'+esc(o.reason)+' ('+esc(o.req_num)+')</div>';
    h+='<div style="font-size:12px;color:var(--sub);margin-top:2px">'+esc(o.org)+'</div></div>';
  });
  $("mainView").innerHTML=h;
}

let swState={hot:true,cold:true,elec:true,heat:true};
function renderHouse(id){
  let hObj=houses.find(x=>x.id===id)||houses[0];if(!hObj)return;
  swState={hot:true,cold:true,elec:true,heat:true};
  let now=vlNow(),todayStr=vlDayKey(now);
  let hAct=outages.filter(o=>o.house_id===hObj.id&&o.status==="active");
  let hReps=reports.filter(r=>r.house_id===hObj.id&&vlDayKey(r.created_at)===todayStr);
  let subbed=localStorage.getItem("vl_sub_"+hObj.id)==="1";

  let h='<div class="row-sb" style="margin-bottom:6px"><button class="lnk" onclick="openHome()">← На главную</button><button class="lnk" onclick="setMyHome(\''+hObj.id+'\')">🏠 Сделать моим домом</button></div>';
  h+='<h1 style="font-size:24px;font-weight:700;margin-top:6px">≡ '+esc(hObj.addr)+'</h1>';
  h+='<div style="color:var(--sub);font-size:14px;margin:3px 0 10px">'+esc(hObj.district)+(hObj.is_custom?' • <i>Новый квартал</i>':'')+'</div>';
  h+='<div style="display:flex;align-items:center;gap:10px;margin-bottom:4px"><span class="ico-c" style="background:#1565c0;font-weight:900">+</span><button class="lnk" onclick="toggleSub(\''+hObj.id+'\')">'+(subbed?'Вы подписаны на уведомления':'Подписаться на уведомления об отключении воды и света')+'</button></div>';
  h+='<div class="sub-pill">'+Number(hObj.subs||50)+' подписчиков</div>';

  if(!hAct.length&&!hReps.length){
    h+='<div class="st-ok"><div class="ok-ring">✓</div><div>На данный момент информации по отключениям в этом доме нет</div></div>';
  }else{
    activeKinds().forEach(k=>{
      let o=hAct.find(x=>x.kind===k);
      let kr=hReps.filter(r=>r.kind===k);
      let neigh=outages.find(x=>x.status==="active"&&x.kind===k&&x.house_id!==hObj.id&&x.district===hObj.district);
      if(!o&&!kr.length&&!neigh)return;
      h+='<div style="padding:12px 0;border-bottom:1px solid var(--brd)"><div style="display:flex;align-items:center;gap:10px;margin-bottom:6px"><span class="ico-c" style="background:'+CATS[k].bg+'">'+CATS[k].ico+'</span><b style="font-size:16px">'+CATS[k].n+'</b></div>';
      if(o){
        let over4=(now-Number(o.started_at)>4*3600000);
        let endT=Number(o.end_at||0)>0?("до "+vlFmt(o.end_at,true)):"время окончания неизвестно";
        h+='<div class="st-red">'+endT+(over4?' &nbsp;(превышает 4 часа)':'')+'</div>';
        h+='<div style="font-size:14px;line-height:1.4">'+esc(o.reason)+' (<span class="lnk">'+esc(o.req_num)+'</span>)</div>';
        h+='<div style="font-size:12px;color:var(--sub);margin-top:3px;text-decoration:underline">'+esc(o.org)+'</div>';
      }else{
        if(kr.length){
          let lastR=kr[0];
          h+='<div style="font-size:14px;margin-bottom:4px"><b>'+kr.length+' сообщения, что нет</b> <span style="color:var(--sub)">('+agoTxt(lastR.created_at)+')</span></div>';
          h+='<div style="font-size:13px;color:#455a64;line-height:1.4">Отключение не подтвердилось, требуется обращение в обслуживающую организацию</div>';
        }
        if(neigh){
          h+='<div style="font-size:13px;margin-top:6px">нет по соседству &nbsp;<span style="color:var(--sub)">(превышает 4 часа)</span><br><button class="lnk" onclick="openHouse(\''+neigh.house_id+'\')">'+esc(neigh.addr)+'</button></div>';
        }
      }
      h+='</div>';
    });
  }

  // Форма «Сообщите, если у вас что-то отключили об отключении» как на скриншоте
  h+='<div class="rep-box"><div style="text-align:center;font-size:15px;font-weight:600;margin-bottom:10px;color:#37474f">Сообщите, если у вас что-то отключили об отключении</div>';
  activeKinds().forEach(k=>{
    h+='<div class="sw-row"><span>'+CATS[k].n+'</span><div class="sw-ctrl" onclick="flipSw(\''+k+'\')"><span style="color:#689f38">есть</span><div class="pill-sw" id="sw_'+k+'"></div><span style="color:#e64a19">нет</span></div></div>';
  });
  h+='<div style="font-size:11px;color:var(--sub);margin:10px 0 6px">дополнительная информация для модератора и аварийно-диспетчерской службы, нигде не публикуется</div>';
  h+='<input id="repPod" placeholder="Подъезд"><input id="repEt" placeholder="Этаж"><input id="repKv" placeholder="Квартира">';
  h+='<button class="btn btn-g" onclick="sendUserReport(\''+hObj.id+'\')">Отправить</button></div>';
  $("mainView").innerHTML=h;
}

function flipSw(k){
  swState[k]=!swState[k];
  let el=$("sw_"+k);if(el)el.classList.toggle("off",!swState[k]);
}
function setMyHome(id){myHouseId=id;localStorage.setItem("vl_my_house",id);toast("🏠 Дом сохранён по умолчанию!");}
async function toggleSub(id){
  let hObj=houses.find(x=>x.id===id);if(!hObj)return;
  let key="vl_sub_"+id,sub=localStorage.getItem(key)==="1";
  let next=Math.max(1,Number(hObj.subs||50)+(sub?-1:1));
  localStorage.setItem(key,sub?"0":"1");hObj.subs=next;
  await sb("vl_houses?id=eq."+encodeURIComponent(id),"PATCH",{subs:next});
  toast(sub?"Подписка отменена":"🔔 Вы подписались на уведомления дома!");renderHouse(id);
}

async function sendUserReport(houseId){
  let hObj=houses.find(x=>x.id===houseId);if(!hObj)return;
  let offKinds=activeKinds().filter(k=>!swState[k]);
  if(!offKinds.length)return toast("Переключите в положение «нет» то, что отключили!");
  let det="Подъезд: "+($("repPod")?.value||"—")+", Этаж: "+($("repEt")?.value||"—")+", Кв: "+($("repKv")?.value||"—");
  let now=vlNow();
  for(let i=0;i<offKinds.length;i++){
    let k=offKinds[i];
    await sb("vl_reports","POST",{id:"R_"+(now+i)+"_"+Math.floor(Math.random()*99),house_id:hObj.id,addr:hObj.addr,kind:k,details:det,status:"new",is_bot:false,created_at:now});
    await checkMassOutage(hObj,k);
  }
  toast("✅ Сообщение отправлено в аварийно-диспетчерскую службу!");
  await syncAll();renderHouse(houseId);
}

function openSearch(){
  let h='<h3>🔍 Поиск адреса во Владивостоке</h3><p style="font-size:12px;color:var(--sub);margin:4px 0 8px">В базе '+houses.length+' домов (реальные и выдуманные)</p>';
  h+='<input id="srchIn" placeholder="Введите улицу или дом (например: Липовая, Толстого, Падь)..." oninput="paintSearchList()">';
  h+='<div id="srchList" style="max-height:55dvh;overflow-y:auto"></div><button class="btn btn-g" style="margin-top:8px" onclick="closeMod()">Закрыть</button>';
  openMod(h);paintSearchList();
}
function paintSearchList(){
  let q=($("srchIn")?.value||"").trim().toLowerCase();
  let list=houses.filter(x=>!q||x.addr.toLowerCase().includes(q)||x.district.toLowerCase().includes(q)).slice(0,40);
  $("srchList").innerHTML=list.map(x=>'<div style="padding:9px 4px;border-bottom:1px solid var(--brd);cursor:pointer" onclick="closeMod();openHouse(\''+x.id+'\')"><b>'+esc(x.addr)+'</b><div style="font-size:12px;color:var(--sub)">'+esc(x.district)+' • '+Number(x.subs||50)+' подписчиков</div></div>').join("")||'<div style="color:var(--sub);padding:10px">Ничего не найдено</div>';
}

function openDevOrLogin(){
  if(isDev){curView="dev";renderDev();return;}
  let h='<h3>🚪 Вход в диспетчерскую VL.RU</h3><p style="font-size:13px;color:var(--sub);margin:6px 0 10px">Введите логин разработчика (<b>developer</b>), чтобы управлять заявками и отключениями:</p>';
  h+='<input id="devLoginIn" placeholder="Логин (developer)"><button class="btn" onclick="doDevLogin()">Войти</button>';
  openMod(h);
}
function doDevLogin(){
  let v=($("devLoginIn")?.value||"").trim().toLowerCase();
  if(v!=="developer")return toast("Неверный юзернейм разработчика!");
  isDev=true;localStorage.setItem("vl_is_dev","1");closeMod();toast("🛠️ Режим разработчика активирован!");curView="dev";renderDev();
}

function renderDev(){
  let act=outages.filter(o=>o.status==="active");
  let newReps=reports.filter(r=>r.status==="new");
  let orgOpts=ORGS.map(o=>'<option value="'+esc(o)+'">'+esc(o)+'</option>').join("")+'<option value="—">— (без организации)</option>';
  let kindOpts=activeKinds().map(k=>'<option value="'+k+'">'+CATS[k].ico+' '+CATS[k].n+'</option>').join("");

  let h='<div class="row-sb" style="margin-bottom:10px"><button class="lnk" onclick="openHome()">← На сайт VL.RU</button><button class="lnk" style="color:var(--bad)" onclick="isDev=false;localStorage.removeItem(\'vl_is_dev\');openHome()">Выйти</button></div>';
  h+='<h2 style="margin-bottom:10px">🛠️ Диспетчерская (developer)</h2>';

  // Сезонный рубильник Отопления (Зима / Лето)
  h+='<div class="box"><div class="row-sb"><div><b>♨️ Сезон отопления</b><div style="font-size:12px;color:var(--sub)">Сейчас: '+(cfg.heatOn?'Зима (отопление включено)':'Лето (отопление убрано)')+'</div></div>';
  h+='<button class="btn" style="width:auto;padding:8px 12px;background:'+(cfg.heatOn?'#ff7043':'#1565c0')+'" onclick="toggleSeasonHeat()">'+(cfg.heatOn?'☀️ Убрать (Лето)':'❄️ Включить (Зима)')+'</button></div></div>';

  // Открыть официальную заявку на отключение (на существующий или выдуманный адрес)
  h+='<div class="box"><h4 style="margin-bottom:8px">🚨 Открыть официальное отключение</h4>';
  h+='<input id="devAddr" list="vlAddrList" placeholder="Выберите или впишите выдуманный адрес..."><datalist id="vlAddrList">'+houses.slice(0,250).map(x=>'<option value="'+esc(x.addr)+'">').join("")+'</datalist>';
  h+='<select id="devDist"><option>Ленинский район</option><option>Первомайский район</option><option>Первореченский район</option><option>Советский район</option><option>Фрунзенский район</option></select>';
  h+='<select id="devKind">'+kindOpts+'</select><select id="devOrg">'+orgOpts+'</select>';
  h+='<input id="devReason" placeholder="Причина (например: Порыв теплотрассы, сварка)">';
  h+='<select id="devDur"><option value="0">Время окончания неизвестно</option><option value="2">На 2 часа</option><option value="4">На 4 часа</option><option value="8">На 8 часов</option><option value="12">На 12 часов</option><option value="24">На 24 часа</option></select>';
  h+='<button class="btn" onclick="createOfficialOutage()">Опубликовать отключение</button></div>';

  // Входящие жалобы от ботов и жителей
  h+='<div class="box"><h4 style="margin-bottom:8px">📩 Жалобы жителей и ботов ('+newReps.length+')</h4>';
  if(!newReps.length)h+='<div style="font-size:13px;color:var(--sub)">Новых жалоб пока нет</div>';
  newReps.slice(0,25).forEach(r=>{
    h+='<div style="padding:8px 0;border-bottom:1px solid var(--brd);font-size:13px"><b>'+esc(r.addr)+'</b> • '+(CATS[r.kind]?.n||r.kind)+' <span style="color:var(--sub)">('+agoTxt(r.created_at)+')</span>';
    h+='<div style="color:var(--sub);font-size:12px">'+esc(r.details)+'</div>';
    h+='<div style="display:flex;gap:6px;margin-top:5px"><button class="btn" style="padding:6px;font-size:12px" onclick="approveReport(\''+r.id+'\')">✅ Открыть заявку</button><button class="btn btn-g" style="padding:6px;font-size:12px" onclick="dismissReport(\''+r.id+'\')">Отклонить</button></div></div>';
  });
  h+='</div>';

  // Активные отключения (закрытие вручную)
  h+='<div class="box"><h4 style="margin-bottom:8px">⚡ Активные заявки ('+act.length+')</h4>';
  if(!act.length)h+='<div style="font-size:13px;color:var(--sub)">Активных аварий нет</div>';
  act.forEach(o=>{
    h+='<div style="padding:8px 0;border-bottom:1px solid var(--brd);font-size:13px"><b>'+esc(o.addr)+'</b> • '+(CATS[o.kind]?.n||o.kind)+' ('+esc(o.req_num)+')';
    h+='<div style="color:var(--sub);font-size:12px">'+esc(o.reason)+' • '+esc(o.org)+'</div>';
    h+='<button class="btn btn-d" style="padding:6px;font-size:12px;margin-top:5px" onclick="closeOutage(\''+o.id+'\')">🔒 Закрыть заявку (подача восстановлена)</button></div>';
  });
  h+='</div>';
  $("mainView").innerHTML=h;
}

async function toggleSeasonHeat(){
  cfg.heatOn=!cfg.heatOn;await saveCfg();
  toast(cfg.heatOn?"❄️ Зимний режим: отопление включено":"☀️ Летний режим: отопление убрано");renderDev();
}
async function createOfficialOutage(){
  let addr=($("devAddr")?.value||"").trim(),dist=$("devDist").value,k=$("devKind").value,org=$("devOrg").value;
  let rsn=($("devReason")?.value||"").trim()||REASONS[k][0],durH=Number($("devDur").value||0);
  if(!addr)return toast("Введите адрес!");
  let hObj=houses.find(x=>x.addr.toLowerCase()===addr.toLowerCase());
  if(!hObj){
    hObj={id:"HC_"+vlNow(),addr,district:dist,subs:45+Math.floor(Math.random()*150),is_custom:true};
    await sb("vl_houses","POST",hObj);houses.push(hObj);
  }
  let now=vlNow();
  let obj={id:"O_"+now,house_id:hObj.id,addr:hObj.addr,district:hObj.district,kind:k,reason:rsn,org,req_num:"№"+(171000+Math.floor(Math.random()*9000)),status:"active",started_at:now,end_at:durH>0?(now+durH*3600000):0,is_mass:false};
  await sb("vl_outages","POST",obj);toast("🚨 Заявка опубликована на VL.RU!");await syncAll();renderDev();
}
async function approveReport(repId){
  let r=reports.find(x=>x.id===repId);if(!r)return;
  let hObj=houses.find(x=>x.id===r.house_id)||{id:r.house_id,addr:r.addr,district:"Ленинский район"};
  let now=vlNow(),org=ORGS[Math.floor(Math.random()*ORGS.length)],rsn=REASONS[r.kind][0];
  await sb("vl_outages","POST",{id:"O_"+now,house_id:hObj.id,addr:hObj.addr,district:hObj.district,kind:r.kind,reason:rsn,org,req_num:"№"+(171000+Math.floor(Math.random()*9000)),status:"active",started_at:now,end_at:now+(2+Math.floor(Math.random()*8))*3600000,is_mass:false});
  await sb("vl_reports?id=eq."+encodeURIComponent(repId),"PATCH",{status:"approved"});
  toast("✅ Заявка подтверждена и открыта!");await syncAll();renderDev();
}
async function dismissReport(repId){
  await sb("vl_reports?id=eq."+encodeURIComponent(repId),"PATCH",{status:"rejected"});
  toast("Жалоба отклонена");await syncAll();renderDev();
}
async function closeOutage(id){
  await sb("vl_outages?id=eq."+encodeURIComponent(id),"PATCH",{status:"closed"});
  toast("🔒 Заявка закрыта!");await syncAll();renderDev();
}

window.addEventListener("load",()=>{syncAll();setInterval(syncAll,15000);});

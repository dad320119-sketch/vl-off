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
// === УЛУЧШЕНИЯ VL.RU: ФИКС КЛАВИАТУРЫ, ПОСЛЕДНИЙ ДОМ, СПИСОК ПО РАЙОНАМ И МЕНЮ ≡ ===
let houseSubTab="off";

const _origRepaint=repaint;
repaint=function(){
  let ae=document.activeElement;
  if(ae&&["INPUT","TEXTAREA","SELECT"].includes(ae.tagName))return;
  _origRepaint();
};

const _origOpenHouse=openHouse;
openHouse=function(id){
  myHouseId=id;localStorage.setItem("vl_my_house",id);
  houseSubTab="off";_origOpenHouse(id);
};

renderCat=function(k){
  let c=CATS[k],todayStr=vlDayKey(vlNow());
  let list=(homeTab==="now")?outages.filter(o=>o.status==="active"&&o.kind===k):outages.filter(o=>vlDayKey(o.started_at)===todayStr&&o.kind===k);
  let h='<div class="tabs-line" style="padding-top:0"><button class="lnk" onclick="openHome()">← к общей сводке</button><span>|</span><button class="lnk '+(homeTab==="today"?"tab-a":"")+'" onclick="homeTab=\'today\';renderCat(\''+k+'\')">сегодня</button><span>|</span><button class="lnk '+(homeTab==="now"?"tab-a":"")+'" onclick="homeTab=\'now\';renderCat(\''+k+'\')">сейчас</button></div>';
  h+='<div style="display:flex;align-items:center;gap:10px;margin:6px 0 12px"><span class="ico-c" style="background:'+c.bg+'">'+c.ico+'</span><h3>нет '+c.gen+'</h3><span class="sub-pill">'+list.length+' домов</span></div>';
  if(!list.length){$("mainView").innerHTML=h+'<div class="box"><span style="color:var(--sub);font-size:14px">Отключений в этой категории нет</span></div>';return;}

  let byDist={};
  list.forEach(o=>{
    let d=o.district||"Ленинский район";if(!byDist[d])byDist[d]=new Array();
    byDist[d].push(o);
  });

  Object.keys(byDist).forEach(d=>{
    let arr=byDist[d],bySt={};
    arr.forEach(o=>{
      let parts=String(o.addr||"").trim().split(" ");
      let num=parts.pop()||"1",st=parts.join(" ")||o.addr;
      if(!bySt[st])bySt[st]=new Array();
      bySt[st].push({num,id:o.house_id});
    });
    h+='<h3 style="font-size:18px;margin:14px 0 8px">'+esc(d)+' ('+arr.length+')</h3>';
    Object.keys(bySt).forEach(st=>{
      let links=bySt[st].map(x=>'<button class="lnk" style="font-weight:600" onclick="openHouse(\''+x.id+'\')">'+esc(x.num)+'</button>').join(", ");
      h+='<div style="font-size:14px;line-height:1.6;margin-bottom:4px"><b>'+esc(st)+'</b> &nbsp;'+links+'</div>';
    });
  });
  $("mainView").innerHTML=h;
};

function houseSpecs(hObj){
  let seed=0;for(let i=0;i<hObj.id.length;i++)seed=(seed*31+hObj.id.charCodeAt(i))%9999;
  let mats=["кирпичные","панельные","монолитные","шлакоблочные"];
  let yr=1972+(seed%52),fl=5+(seed%20),ent=1+(seed%6);
  let area=(fl*ent*320+(seed%400)).toFixed(1),live=(area*0.82).toFixed(1);
  let org=ORGS[seed%ORGS.length],zip="6900"+String(10+(seed%89));
  return {zip,yr,mat:mats[seed%mats.length],fl,ent,area,live,org};
}

function toggleHouseMenu(){
  let m=$("vlHMenu");if(m)m.style.display=m.style.display==="block"?"none":"block";
}

const _origRenderHouse=renderHouse;
renderHouse=function(id){
  let hObj=houses.find(x=>x.id===id)||houses[0];if(!hObj)return;
  if(houseSubTab==="off"){
    _origRenderHouse(id);
    let h1=$("mainView").querySelector("h1");
    if(h1){
      h1.innerHTML='<span style="cursor:pointer;padding-right:6px" onclick="toggleHouseMenu()">≡</span>'+esc(hObj.addr)+'<div id="vlHMenu" style="display:none;position:absolute;background:#fff;border:1px solid var(--brd);border-radius:10px;box-shadow:0 6px 20px rgba(0,0,0,.15);padding:6px 0;z-index:50;min-width:200px;font-size:15px;font-weight:500"><div style="padding:9px 14px;cursor:pointer;font-weight:700;background:#f4f6f8" onclick="houseSubTab=\'off\';renderHouse(\''+hObj.id+'\')">Отключения</div><div style="padding:9px 14px;cursor:pointer;color:var(--link)" onclick="houseSubTab=\'hist\';renderHouse(\''+hObj.id+'\')">История отключений</div><div style="padding:9px 14px;cursor:pointer;color:var(--link)" onclick="houseSubTab=\'info\';renderHouse(\''+hObj.id+'\')">Информация о доме</div></div>';
    }
    return;
  }

  let subbed=localStorage.getItem("vl_sub_"+hObj.id)==="1";
  let top='<div class="row-sb" style="margin-bottom:6px"><button class="lnk" onclick="openHome()">← На главную</button><button class="lnk" onclick="houseSubTab=\'off\';renderHouse(\''+hObj.id+'\')">← К отключениям дома</button></div>';
  top+='<h1 style="font-size:24px;font-weight:700;margin-top:6px;position:relative"><span style="cursor:pointer;padding-right:6px" onclick="toggleHouseMenu()">≡</span>'+esc(hObj.addr)+'<div id="vlHMenu" style="display:none;position:absolute;background:#fff;border:1px solid var(--brd);border-radius:10px;box-shadow:0 6px 20px rgba(0,0,0,.15);padding:6px 0;z-index:50;min-width:200px;font-size:15px;font-weight:500"><div style="padding:9px 14px;cursor:pointer;color:var(--link)" onclick="houseSubTab=\'off\';renderHouse(\''+hObj.id+'\')">Отключения</div><div style="padding:9px 14px;cursor:pointer;color:var(--link)" onclick="houseSubTab=\'hist\';renderHouse(\''+hObj.id+'\')">История отключений</div><div style="padding:9px 14px;cursor:pointer;color:var(--link)" onclick="houseSubTab=\'info\';renderHouse(\''+hObj.id+'\')">Информация о доме</div></div></h1>';
  top+='<div style="color:var(--sub);font-size:14px;margin:3px 0 8px">'+esc(hObj.district)+'</div>';
  top+='<div class="sub-pill">'+Number(hObj.subs||50)+' подписчиков</div>';

  if(houseSubTab==="hist"){
    let hist=outages.filter(o=>o.house_id===hObj.id);
    top+='<h2 style="font-size:20px;margin:12px 0">История отключений ('+hist.length+')</h2>';
    if(!hist.length)top+='<div class="box"><span style="color:var(--sub)">Записей в истории этого дома пока нет</span></div>';
    hist.forEach(o=>{
      let c=CATS[o.kind]||CATS.cold,stD=vlFmt(o.started_at,true),enD=Number(o.end_at||0)>0?vlFmt(o.end_at,true):"идёт сейчас";
      let durH=Math.max(1,Math.round(((Number(o.end_at||vlNow())-Number(o.started_at))/3600000)));
      top+='<div style="padding:12px 0;border-bottom:1px solid var(--brd)"><div class="row-sb"><b>'+c.n+'</b><span style="font-size:12px;color:var(--sub)">'+durH+' ч.</span></div>';
      top+='<div style="font-size:13px;font-weight:600;margin:3px 0">'+stD+' — '+enD+'</div>';
      top+='<div style="height:4px;border-radius:3px;background:#ff7043;margin:6px 0"></div>';
      top+='<div style="font-size:13px">'+esc(o.reason)+' (<span class="lnk">'+esc(o.req_num)+'</span>)</div><div style="font-size:12px;color:var(--sub)">'+esc(o.org)+'</div></div>';
    });
    $("mainView").innerHTML=top;return;
  }

  let sp=houseSpecs(hObj);
  top+='<h2 style="font-size:20px;margin:12px 0">Общая информация</h2>';
  let rows=[
    ["Почтовый индекс",sp.zip],["Ввод в эксплуатацию",sp.yr],["Материал стен",sp.mat],
    ["Количество этажей",sp.fl],["Количество подъездов",sp.ent],["Общая площадь МКД",sp.area],
    ["Площадь помещений МКД",sp.live],["Управляющая компания",sp.org],
    ["Центральное отопление",cfg.heatOn?"подключено":"отключено на лето"],
    ["Горячее водоснабжение","подключено"],["Холодное водоснабжение","подключено"]
  ];
  rows.forEach(r=>{
    top+='<div class="row-sb" style="padding:7px 0;border-bottom:1px solid #f0f2f5;font-size:14px"><span style="color:var(--sub)">'+r[0]+'</span><b style="text-align:right;max-width:58%">'+esc(r[1])+'</b></div>';
  });
  $("mainView").innerHTML=top;
};
// === МГНОВЕННАЯ СИНХРОНИЗАЦИЯ МЕЖДУ ТЕЛЕФОНАМИ + ВСЕ УЛУЧШЕНИЯ VL.RU ===
const REAL_SB_URL="https://"+"psqyckmqtzspzqoqpzmf"+".supabase.co";
sb=async function(path,method="GET",body=null){
  try{
    let opt={method,headers:{"apikey":SB_KEY,"Content-Type":"application/json","Prefer":"return=representation"}};
    if(body)opt.body=JSON.stringify(body);
    let r=await fetch(REAL_SB_URL+"/rest/v1/"+path,opt);
    if(!r.ok)return null;
    let txt=await r.text();return txt?JSON.parse(txt):new Array();
  }catch(e){return null;}
};

(function(){
  let hi=document.querySelector(".hicons");
  if(hi&&!$("syncHdrBtn")){
    let b=document.createElement("button");b.id="syncHdrBtn";b.className="ic-btn";b.textContent="🔄";
    b.onclick=()=>{toast("🔄 Обновление...");syncAll();};
    hi.insertBefore(b,hi.firstChild);
  }
  clearInterval(window._vlFastSync);
  window._vlFastSync=setInterval(syncAll,4000);
})();

const _origAuto2=runAutomation;
runAutomation=async function(){
  let now=vlNow();
  for(let r of reports){
    if(r.status==="new"&&r.is_bot&&(now-Number(r.created_at||0)>28*60000)){
      await sb("vl_reports?id=eq."+encodeURIComponent(r.id),"PATCH",{status:"expired"});
      r.status="expired";
    }
  }
  await _origAuto2();
};

paintSearchList=function(){
  let q=($("srchIn")?.value||"").trim().toLowerCase();
  let list=houses.filter(x=>!q||String(x.addr||"").toLowerCase().includes(q)||String(x.district||"").toLowerCase().includes(q)).slice(0,50);
  $("srchList").innerHTML=list.map(x=>'<div style="padding:9px 4px;border-bottom:1px solid var(--brd);cursor:pointer" onclick="closeMod();openHouse(\''+x.id+'\')"><b>'+esc(x.addr)+'</b><div style="font-size:12px;color:var(--sub)">'+esc(x.district)+' • '+Number(x.subs||50)+' подписчиков</div></div>').join("")||'<div style="color:var(--sub);padding:10px">Ничего не найдено</div>';
};

const _origRenderHouse2=renderHouse;
renderHouse=function(id){
  _origRenderHouse2(id);
  let rb=$("mainView").querySelector(".rep-box");
  if(rb&&!rb.dataset.accOk){
    rb.dataset.accOk="1";
    let inner=rb.innerHTML;
    rb.style.padding="0";rb.style.background="none";rb.style.border="none";
    rb.innerHTML='<button class="btn btn-g" style="padding:13px;font-size:15px;border:1px solid var(--brd)" onclick="let p=this.nextElementSibling;p.style.maxHeight=p.style.maxHeight===\'700px\'?\'0px\':\'700px\';p.style.padding=p.style.maxHeight===\'700px\'?\'14px\':\'0 14px\'">Сообщите, если у вас что-то отключили об отключении</button><div style="max-height:0px;overflow:hidden;transition:all .35s ease;background:#f7f8fa;border:1px solid var(--brd);border-top:none;border-radius:0 0 10px 10px;padding:0 14px">'+inner+'</div>';
  }
};

renderDev=function(){
  let act=outages.filter(o=>o.status==="active");
  let newReps=reports.filter(r=>r.status==="new");
  let orgOpts=ORGS.map(o=>'<option value="'+esc(o)+'">'+esc(o)+'</option>').join("")+'<option value="—">— (без организации)</option>';
  let kindOpts=activeKinds().map(k=>'<option value="'+k+'">'+CATS[k].ico+' '+CATS[k].n+'</option>').join("");
  let sortedH=houses.slice().sort((a,b)=>a.addr.localeCompare(b.addr,"ru"));
  let houseOpts='<option value="">— Выберите дом из списка ('+sortedH.length+') —</option>'+sortedH.map(x=>'<option value="'+esc(x.addr)+'" data-dist="'+esc(x.district)+'">'+esc(x.addr)+' ('+esc(x.district)+')</option>').join("");

  let h='<div class="row-sb" style="margin-bottom:10px"><button class="lnk" onclick="openHome()">← На сайт VL.RU</button><button class="lnk" style="color:var(--bad)" onclick="isDev=false;localStorage.removeItem(\'vl_is_dev\');openHome()">Выйти</button></div>';
  h+='<h2 style="margin-bottom:10px">🛠️ Диспетчерская (developer)</h2>';

  h+='<div class="box"><div class="row-sb"><div><b>♨️ Сезон отопления</b><div style="font-size:12px;color:var(--sub)">Сейчас: '+(cfg.heatOn?'Зима (включено)':'Лето (убрано)')+'</div></div>';
  h+='<button class="btn" style="width:auto;padding:8px 12px;background:'+(cfg.heatOn?'#ff7043':'#1565c0')+'" onclick="toggleSeasonHeat()">'+(cfg.heatOn?'☀️ Убрать (Лето)':'❄️ Включить (Зима)')+'</button></div></div>';

  h+='<div class="box"><h4 style="margin-bottom:8px">🚨 Открыть официальное отключение</h4>';
  h+='<select id="devAddrSel" onchange="let o=this.options[this.selectedIndex];if(o.value){$(\'devAddr\').value=o.value;$(\'devDist\').value=o.dataset.dist||\'Ленинский район\';}">'+houseOpts+'</select>';
  h+='<input id="devAddr" placeholder="Или впишите адрес вручную...">';
  h+='<select id="devDist"><option>Ленинский район</option><option>Первомайский район</option><option>Первореченский район</option><option>Советский район</option><option>Фрунзенский район</option></select>';
  h+='<select id="devKind">'+kindOpts+'</select><select id="devOrg">'+orgOpts+'</select>';
  h+='<input id="devReason" placeholder="Причина отключения...">';
  h+='<select id="devDur"><option value="0">Время окончания неизвестно</option><option value="2">На 2 часа</option><option value="4">На 4 часа</option><option value="8">На 8 часов</option><option value="12">На 12 часов</option><option value="24">На 24 часа</option></select>';
  h+='<button class="btn" onclick="createOfficialOutage()">Опубликовать отключение</button></div>';

  h+='<div class="box"><h4 style="margin-bottom:8px">➕ Добавить новый дом в базу (без отключения)</h4>';
  h+='<input id="newHouseAddr" placeholder="Например: Морская волна ул. 14"><select id="newHouseDist"><option>Ленинский район</option><option>Первомайский район</option><option>Первореченский район</option><option>Советский район</option><option>Фрунзенский район</option></select>';
  h+='<button class="btn btn-g" onclick="addOnlyHouse()">Добавить адрес в базу</button></div>';

  h+='<div class="box"><h4 style="margin-bottom:8px">📩 Жалобы жителей и ботов ('+newReps.length+')</h4>';
  if(!newReps.length)h+='<div style="font-size:13px;color:var(--sub)">Новых жалоб пока нет</div>';
  newReps.slice(0,25).forEach(r=>{
    h+='<div style="padding:8px 0;border-bottom:1px solid var(--brd);font-size:13px"><b>'+esc(r.addr)+'</b> • '+(CATS[r.kind]?.n||r.kind)+' <span style="color:var(--sub)">('+agoTxt(r.created_at)+')</span>';
    h+='<div style="color:var(--sub);font-size:12px">'+esc(r.details)+'</div>';
    h+='<div style="display:flex;gap:6px;margin-top:5px"><button class="btn" style="padding:6px;font-size:12px" onclick="openApproveModal(\''+r.id+'\')">✅ Открыть заявку</button><button class="btn btn-g" style="padding:6px;font-size:12px" onclick="dismissReport(\''+r.id+'\')">Отклонить</button></div></div>';
  });
  h+='</div>';

  h+='<div class="box"><h4 style="margin-bottom:8px">⚡ Активные заявки ('+act.length+')</h4>';
  if(!act.length)h+='<div style="font-size:13px;color:var(--sub)">Активных аварий нет</div>';
  act.forEach(o=>{
    h+='<div style="padding:8px 0;border-bottom:1px solid var(--brd);font-size:13px"><b>'+esc(o.addr)+'</b> • '+(CATS[o.kind]?.n||o.kind)+' ('+esc(o.req_num)+')';
    h+='<div style="color:var(--sub);font-size:12px">'+esc(o.reason)+' • '+esc(o.org)+'</div>';
    h+='<button class="btn btn-d" style="padding:6px;font-size:12px;margin-top:5px" onclick="closeOutage(\''+o.id+'\')">🔒 Закрыть заявку</button></div>';
  });
  $("mainView").innerHTML=h+'</div>';
};

async function addOnlyHouse(){
  let addr=($("newHouseAddr")?.value||"").trim(),dist=$("newHouseDist").value;
  if(!addr)return toast("Введите название улицы и номер дома!");
  if(houses.some(x=>x.addr.toLowerCase()===addr.toLowerCase()))return toast("Такой дом уже есть в базе!");
  let hObj={id:"HC_"+vlNow(),addr,district:dist,subs:50+Math.floor(Math.random()*120),is_custom:true};
  await sb("vl_houses","POST",hObj);toast("✅ Дом «"+addr+"» добавлен в базу!");await syncAll();renderDev();
}

function openApproveModal(repId){
  let r=reports.find(x=>x.id===repId);if(!r)return;
  let orgOpts=ORGS.map(o=>'<option value="'+esc(o)+'">'+esc(o)+'</option>').join("")+'<option value="—">— (без организации)</option>';
  let h='<h3>🚨 Оформление заявки</h3><p style="font-size:13px;color:var(--sub);margin:4px 0 10px"><b>'+esc(r.addr)+'</b> • '+(CATS[r.kind]?.n||r.kind)+'</p>';
  h+='<select id="apOrg">'+orgOpts+'</select>';
  h+='<input id="apReason" value="'+esc(REASONS[r.kind][0])+'" placeholder="Напишите причину аварии...">';
  h+='<select id="apDur"><option value="0">Время окончания неизвестно</option><option value="2">На 2 часа</option><option value="4">На 4 часа</option><option value="8">На 8 часов</option><option value="12">На 12 часов</option><option value="24">На 24 часа</option></select>';
  h+='<button class="btn" style="margin-bottom:6px" onclick="confirmApproveRep(\''+repId+'\')">Опубликовать заявку</button><button class="btn btn-g" onclick="closeMod()">Отмена</button>';
  openMod(h);
}
async function confirmApproveRep(repId){
  let r=reports.find(x=>x.id===repId);if(!r)return;
  let hObj=houses.find(x=>x.id===r.house_id)||{id:r.house_id,addr:r.addr,district:"Ленинский район"};
  let org=$("apOrg").value,rsn=($("apReason").value||"").trim()||REASONS[r.kind][0],durH=Number($("apDur").value||0),now=vlNow();
  await sb("vl_outages","POST",{id:"O_"+now,house_id:hObj.id,addr:hObj.addr,district:hObj.district,kind:r.kind,reason:rsn,org,req_num:"№"+(171000+Math.floor(Math.random()*9000)),status:"active",started_at:now,end_at:durH>0?(now+durH*3600000):0,is_mass:false});
  await sb("vl_reports?id=eq."+encodeURIComponent(repId),"PATCH",{status:"approved"});
  closeMod();toast("✅ Официальная заявка открыта!");await syncAll();renderDev();
}
// === ДИАГНОСТИКА СВЯЗИ С ОБЛАКОМ ПО НАЖАТИЮ НА 🔄 ===
(function(){
  let b=$("syncHdrBtn");
  if(b)b.onclick=async()=>{
    toast("🔄 Синхронизация с базой...");
    let r=await sb("vl_houses?select=id&limit=5");
    if(!r)toast("❌ Нет связи с Supabase (проверь интернет/VPN)");
    else{await syncAll();toast("✅ База онлайн • Домов в списке: "+houses.length);}
  };
})();
// === ТОЧНЫЙ КОД ОШИБКИ ПРИ НАЖАТИИ НА 🔄 ===
(function(){
  let b=$("syncHdrBtn");
  if(b)b.onclick=async()=>{
    try{
      let r=await fetch(REAL_SB_URL+"/rest/v1/vl_houses?select=id&limit=1",{headers:{"apikey":SB_KEY,"Authorization":"Bearer "+SB_KEY}});
      let t=await r.text();
      toast("Код: "+r.status+" | "+t.slice(0,45));
    }catch(e){toast("Ошибка сети: "+e.message);}
  };
})();
// === БЛОК «НЕТ ПО СОСЕДСТВУ» + ЖИВОЙ ТАЙМЕР ДЛИТЕЛЬНОСТИ И НОРМАТИВ 4 ЧАСА ===
(function(){
  let b=$("syncHdrBtn");
  if(b)b.onclick=async()=>{toast("🔄 Обновлено");await syncAll();};
})();

function durAndNorm(startedAt){
  let mins=Math.max(1,Math.floor((vlNow()-Number(startedAt||vlNow()))/60000));
  let h=Math.floor(mins/60),m=mins%60;
  let durStr=h>0?(h+" ч. "+m+" мин."):(m+" мин.");
  let normStr=h>=4?"(превышает 4 часа)":"(идёт "+durStr+", норматив 4 часа)";
  return normStr;
}

const _origRenderHouse3=renderHouse;
renderHouse=function(id){
  let hObj=houses.find(x=>x.id===id)||houses[0];if(!hObj)return;
  if(houseSubTab!=="off"){_origRenderHouse3(id);return;}

  swState={hot:true,cold:true,elec:true,heat:true};
  let now=vlNow(),todayStr=vlDayKey(now);
  let hAct=outages.filter(o=>o.house_id===hObj.id&&o.status==="active");
  let hReps=reports.filter(r=>r.house_id===hObj.id&&vlDayKey(r.created_at)===todayStr);
  let subbed=localStorage.getItem("vl_sub_"+hObj.id)==="1";
  let mySt=String(hObj.addr||"").trim().split(" ").slice(0,-1).join(" ").toLowerCase();

  let top='<div class="row-sb" style="margin-bottom:6px"><button class="lnk" onclick="openHome()">← На главную</button><button class="lnk" onclick="setMyHome(\''+hObj.id+'\')">🏠 Сделать моим домом</button></div>';
  top+='<h1 style="font-size:24px;font-weight:700;margin-top:6px;position:relative"><span style="cursor:pointer;padding-right:6px" onclick="toggleHouseMenu()">≡</span>'+esc(hObj.addr)+'<div id="vlHMenu" style="display:none;position:absolute;background:#fff;border:1px solid var(--brd);border-radius:10px;box-shadow:0 6px 20px rgba(0,0,0,.15);padding:6px 0;z-index:50;min-width:200px;font-size:15px;font-weight:500"><div style="padding:9px 14px;cursor:pointer;font-weight:700;background:#f4f6f8" onclick="houseSubTab=\'off\';renderHouse(\''+hObj.id+'\')">Отключения</div><div style="padding:9px 14px;cursor:pointer;color:var(--link)" onclick="houseSubTab=\'hist\';renderHouse(\''+hObj.id+'\')">История отключений</div><div style="padding:9px 14px;cursor:pointer;color:var(--link)" onclick="houseSubTab=\'info\';renderHouse(\''+hObj.id+'\')">Информация о доме</div></div></h1>';
  top+='<div style="color:var(--sub);font-size:14px;margin:3px 0 10px">'+esc(hObj.district)+(hObj.is_custom?' • <i>Новый квартал</i>':'')+'</div>';
  top+='<div style="display:flex;align-items:center;gap:10px;margin-bottom:4px"><span class="ico-c" style="background:#1565c0;font-weight:900">+</span><button class="lnk" onclick="toggleSub(\''+hObj.id+'\')">'+(subbed?'Вы подписаны на уведомления':'Подписаться на уведомления об отключении воды и света')+'</button></div>';
  top+='<div class="sub-pill">'+Number(hObj.subs||50)+' подписчиков</div>';

  let cards="";
  activeKinds().forEach(k=>{
    let o=hAct.find(x=>x.kind===k);
    let kr=hReps.filter(r=>r.kind===k);
    let sameSt=outages.filter(x=>x.status==="active"&&x.kind===k&&x.house_id!==hObj.id&&mySt&&String(x.addr||"").toLowerCase().startsWith(mySt+" "));
    let neighList=sameSt.length?sameSt:outages.filter(x=>x.status==="active"&&x.kind===k&&x.house_id!==hObj.id&&x.district===hObj.district).slice(0,5);
    if(!o&&!kr.length&&!neighList.length)return;

    cards+='<div style="padding:12px 0;border-bottom:1px solid var(--brd)"><div style="display:flex;align-items:center;gap:10px;margin-bottom:6px"><span class="ico-c" style="background:'+CATS[k].bg+'">'+CATS[k].ico+'</span><b style="font-size:16px">'+CATS[k].n+'</b></div>';
    if(o){
      let endT=Number(o.end_at||0)>0?("до "+vlFmt(o.end_at,true)):"время окончания неизвестно";
      cards+='<div class="st-red">'+endT+' &nbsp;<span style="color:var(--sub);font-weight:400">'+durAndNorm(o.started_at)+'</span></div>';
      cards+='<div style="font-size:14px;line-height:1.4">'+esc(o.reason)+' (<span class="lnk">'+esc(o.req_num)+'</span>)</div>';
      cards+='<div style="font-size:12px;color:var(--sub);margin-top:3px;text-decoration:underline">'+esc(o.org)+'</div>';
    }else{
      if(kr.length){
        cards+='<div style="font-size:14px;margin-bottom:4px"><b>'+kr.length+' сообщения, что нет</b> <span style="color:var(--sub)">('+agoTxt(kr[0].created_at)+')</span></div>';
        cards+='<div style="font-size:13px;color:#455a64;line-height:1.4;margin-bottom:6px">Отключение не подтвердилось, требуется обращение в обслуживающую организацию</div>';
      }
      if(neighList.length){
        let oldest=neighList.reduce((a,b)=>Number(a.started_at)<Number(b.started_at)?a:b);
        let links=neighList.map(n=>'<button class="lnk" onclick="openHouse(\''+n.house_id+'\')">'+esc(n.addr)+'</button>').join(", ");
        cards+='<div style="font-size:13px;margin-top:4px;line-height:1.5">нет по соседству &nbsp;<span style="color:var(--sub)">'+durAndNorm(oldest.started_at)+'</span><br>'+links+'</div>';
      }
    }
    cards+='</div>';
  });

  if(!cards)top+='<div class="st-ok"><div class="ok-ring">✓</div><div>На данный момент информации по отключениям в этом доме нет</div></div>';
  else top+=cards;

  top+='<div class="rep-box" style="padding:0;background:none;border:none" data-acc-ok="1"><button class="btn btn-g" style="padding:13px;font-size:15px;border:1px solid var(--brd)" onclick="let p=this.nextElementSibling;p.style.maxHeight=p.style.maxHeight===\'700px\'?\'0px\':\'700px\';p.style.padding=p.style.maxHeight===\'700px\'?\'14px\':\'0 14px\'">Сообщите, если у вас что-то отключили об отключении</button><div style="max-height:0px;overflow:hidden;transition:all .35s ease;background:#f7f8fa;border:1px solid var(--brd);border-top:none;border-radius:0 0 10px 10px;padding:0 14px"><div style="text-align:center;font-size:15px;font-weight:600;margin-bottom:10px;color:#37474f">Сообщите, если у вас что-то отключили об отключении</div>';
  activeKinds().forEach(k=>{
    top+='<div class="sw-row"><span>'+CATS[k].n+'</span><div class="sw-ctrl" onclick="flipSw(\''+k+'\')"><span style="color:#689f38">есть</span><div class="pill-sw" id="sw_'+k+'"></div><span style="color:#e64a19">нет</span></div></div>';
  });
  top+='<div style="font-size:11px;color:var(--sub);margin:10px 0 6px">дополнительная информация для модератора и аварийно-диспетчерской службы, нигде не публикуется</div><input id="repPod" placeholder="Подъезд"><input id="repEt" placeholder="Этаж"><input id="repKv" placeholder="Квартира"><button class="btn btn-g" onclick="sendUserReport(\''+hObj.id+'\')">Отправить</button></div></div>';
  $("mainView").innerHTML=top;
};
// === ДАТА/ВРЕМЯ ОКОНЧАНИЯ, МУЛЬТИ-ЗАЯВКИ, КАРТОЧКА ЗАЯВКИ № И ЭТАПЫ ПРОВЕРКИ ЖАЛОБ ===
let curReqNum=null,devMultiAddrs=new Array();

function fmtEndVl(endTs){
  let e=Number(endTs||0);
  if(!e)return "время окончания неизвестно";
  let sameDay=(vlDayKey(e)===vlDayKey(vlNow()));
  return "время окончания: "+vlFmt(e,!sameDay);
}
function parseVlDateTime(dtStr,tmStr,unk){
  if(unk||!dtStr||!tmStr)return 0;
  let ts=Date.parse(dtStr+"T"+tmStr+":00+10:00");
  return isNaN(ts)?0:ts;
}
function vlTodayIso(){
  return new Date(vlNow()+10*3600000).toISOString().slice(0,10);
}

const _origRepaint2=repaint;
repaint=function(){
  let ae=document.activeElement;
  if(ae&&["INPUT","TEXTAREA","SELECT"].includes(ae.tagName))return;
  if(curView==="req"&&curReqNum){renderReqCard(curReqNum);return;}
  _origRepaint2();
};

function openReqCard(reqNum){
  curView="req";curReqNum=reqNum;renderReqCard(reqNum);
}

function renderReqCard(reqNum){
  let list=outages.filter(o=>String(o.req_num)===String(reqNum));
  if(!list.length){openHome();return;}
  let main=list[0],c=CATS[main.kind]||CATS.cold;
  let h='<div style="margin-bottom:10px"><button class="lnk" onclick="openHome()">← отключения</button></div>';
  h+='<div style="display:flex;align-items:center;gap:11px;margin:8px 0 12px"><span class="ico-c" style="width:34px;height:34px;font-size:17px;background:'+c.bg+'">'+c.ico+'</span><h2 style="font-size:21px;font-weight:700">Отключение '+c.gen+'</h2></div>';
  h+='<div style="font-size:14px;margin-bottom:6px"><b>с '+vlFmt(main.started_at,true)+'</b> &nbsp; '+fmtEndVl(main.end_at)+' &nbsp; <span style="color:var(--sub)">'+durAndNorm(main.started_at)+'</span></div>';
  h+='<div style="font-size:15px;line-height:1.45;margin-bottom:6px">'+esc(main.reason)+'</div>';
  h+='<div style="margin-bottom:4px"><span class="lnk">'+esc(main.org)+'</span></div>';
  h+='<div style="font-size:13px;margin-bottom:10px"><span class="lnk">+7 (423) 206-09-50</span> - диспетчер, аварийная</div>';
  h+='<div style="font-size:12px;color:var(--sub);margin-bottom:16px">источник данных<br><span style="color:var(--txt)">'+esc(main.org)+'</span></div>';

  h+='<h3 style="font-size:19px;margin-bottom:10px">Адреса ('+list.length+')</h3>';
  let byDist={};
  list.forEach(o=>{let d=o.district||"Ленинский район";if(!byDist[d])byDist[d]=new Array();byDist[d].push(o);});
  Object.keys(byDist).forEach(d=>{
    let arr=byDist[d],bySt={};
    arr.forEach(o=>{
      let p=String(o.addr||"").trim().split(" "),num=p.pop()||"1",st=p.join(" ")||o.addr;
      if(!bySt[st])bySt[st]=new Array();bySt[st].push({num,id:o.house_id});
    });
    h+='<div style="font-size:16px;font-weight:700;margin:10px 0 6px">'+esc(d)+' ('+arr.length+')</div>';
    Object.keys(bySt).forEach(st=>{
      let links=bySt[st].map(x=>'<button class="lnk" style="font-weight:600" onclick="openHouse(\''+x.id+'\')">'+esc(x.num)+'</button>').join(", ");
      h+='<div style="font-size:14px;line-height:1.6;margin-bottom:4px">'+esc(st)+' '+links+'</div>';
    });
  });
  $("mainView").innerHTML=h;
}

renderHouse=function(id){
  let hObj=houses.find(x=>x.id===id)||houses[0];if(!hObj)return;
  if(houseSubTab!=="off"){_origRenderHouse3(id);return;}

  swState={hot:true,cold:true,elec:true,heat:true};
  let now=vlNow(),todayStr=vlDayKey(now);
  let hAct=outages.filter(o=>o.house_id===hObj.id&&o.status==="active");
  let hReps=reports.filter(r=>r.house_id===hObj.id&&vlDayKey(r.created_at)===todayStr);
  let subbed=localStorage.getItem("vl_sub_"+hObj.id)==="1";
  let mySt=String(hObj.addr||"").trim().split(" ").slice(0,-1).join(" ").toLowerCase();

  let top='<div class="row-sb" style="margin-bottom:6px"><button class="lnk" onclick="openHome()">← На главную</button><button class="lnk" onclick="setMyHome(\''+hObj.id+'\')">🏠 Сделать моим домом</button></div>';
  top+='<h1 style="font-size:24px;font-weight:700;margin-top:6px;position:relative"><span style="cursor:pointer;padding-right:6px" onclick="toggleHouseMenu()">≡</span>'+esc(hObj.addr)+'<div id="vlHMenu" style="display:none;position:absolute;background:#fff;border:1px solid var(--brd);border-radius:10px;box-shadow:0 6px 20px rgba(0,0,0,.15);padding:6px 0;z-index:50;min-width:200px;font-size:15px;font-weight:500"><div style="padding:9px 14px;cursor:pointer;font-weight:700;background:#f4f6f8" onclick="houseSubTab=\'off\';renderHouse(\''+hObj.id+'\')">Отключения</div><div style="padding:9px 14px;cursor:pointer;color:var(--link)" onclick="houseSubTab=\'hist\';renderHouse(\''+hObj.id+'\')">История отключений</div><div style="padding:9px 14px;cursor:pointer;color:var(--link)" onclick="houseSubTab=\'info\';renderHouse(\''+hObj.id+'\')">Информация о доме</div></div></h1>';
  top+='<div style="color:var(--sub);font-size:14px;margin:3px 0 10px">'+esc(hObj.district)+(hObj.is_custom?' • <i>Новый квартал</i>':'')+'</div>';
  top+='<div style="display:flex;align-items:center;gap:10px;margin-bottom:4px"><span class="ico-c" style="background:#1565c0;font-weight:900">+</span><button class="lnk" onclick="toggleSub(\''+hObj.id+'\')">'+(subbed?'Вы подписаны на уведомления':'Подписаться на уведомления об отключении воды и света')+'</button></div>';
  top+='<div class="sub-pill">'+Number(hObj.subs||50)+' подписчиков</div>';

  let cards="";
  activeKinds().forEach(k=>{
    let o=hAct.find(x=>x.kind===k);
    let kr=hReps.filter(r=>r.kind===k);
    let sameSt=outages.filter(x=>x.status==="active"&&x.kind===k&&x.house_id!==hObj.id&&mySt&&String(x.addr||"").toLowerCase().startsWith(mySt+" "));
    let neighList=sameSt.length?sameSt:outages.filter(x=>x.status==="active"&&x.kind===k&&x.house_id!==hObj.id&&x.district===hObj.district).slice(0,5);
    if(!o&&!kr.length&&!neighList.length)return;

    cards+='<div style="padding:12px 0;border-bottom:1px solid var(--brd)"><div style="display:flex;align-items:center;gap:10px;margin-bottom:6px"><span class="ico-c" style="background:'+CATS[k].bg+'">'+CATS[k].ico+'</span><b style="font-size:16px">'+CATS[k].n+'</b></div>';
    if(o){
      cards+='<div class="st-red">'+fmtEndVl(o.end_at)+' &nbsp;<span style="color:var(--sub);font-weight:400">'+durAndNorm(o.started_at)+'</span></div>';
      cards+='<div style="font-size:14px;line-height:1.4">'+esc(o.reason)+' (<button class="lnk" onclick="openReqCard(\''+esc(o.req_num)+'\')">'+esc(o.req_num)+'</button>)</div>';
      cards+='<div style="font-size:12px;color:var(--sub);margin-top:3px;text-decoration:underline">'+esc(o.org)+'</div>';
    }else{
      if(kr.length){
        let mins=Math.max(1,Math.floor((now-Number(kr[0].created_at||now))/60000));
        cards+='<div style="font-size:14px;margin-bottom:4px"><b>'+kr.length+' сообщения, что нет</b> <span style="color:var(--sub)">('+agoTxt(kr[0].created_at)+')</span></div>';
        if(mins>=6&&mins<=10){
          cards+='<div style="font-size:13px;color:#e65100;line-height:1.4;margin-bottom:6px">Не удалось дозвониться до обслуживающей организации, повторная попытка через 5 минут</div>';
        }else if(mins>=11){
          cards+='<div style="font-size:13px;color:#455a64;line-height:1.4;margin-bottom:6px">Отключение не подтвердилось, требуется обращение в обслуживающую организацию</div>';
        }
      }
      if(neighList.length){
        let oldest=neighList.reduce((a,b)=>Number(a.started_at)<Number(b.started_at)?a:b);
        let links=neighList.map(n=>'<button class="lnk" onclick="openHouse(\''+n.house_id+'\')">'+esc(n.addr)+'</button>').join(", ");
        cards+='<div style="font-size:13px;margin-top:4px;line-height:1.5">нет по соседству &nbsp;<span style="color:var(--sub)">'+durAndNorm(oldest.started_at)+'</span><br>'+links+'</div>';
      }
    }
    cards+='</div>';
  });

  if(!cards)top+='<div class="st-ok"><div class="ok-ring">✓</div><div>На данный момент информации по отключениям в этом доме нет</div></div>';
  else top+=cards;

  top+='<div class="rep-box" style="padding:0;background:none;border:none" data-acc-ok="1"><button class="btn btn-g" style="padding:13px;font-size:15px;border:1px solid var(--brd)" onclick="let p=this.nextElementSibling;p.style.maxHeight=p.style.maxHeight===\'700px\'?\'0px\':\'700px\';p.style.padding=p.style.maxHeight===\'700px\'?\'14px\':\'0 14px\'">Сообщите, если у вас что-то отключили об отключении</button><div style="max-height:0px;overflow:hidden;transition:all .35s ease;background:#f7f8fa;border:1px solid var(--brd);border-top:none;border-radius:0 0 10px 10px;padding:0 14px"><div style="text-align:center;font-size:15px;font-weight:600;margin-bottom:10px;color:#37474f">Сообщите, если у вас что-то отключили об отключении</div>';
  activeKinds().forEach(k=>{
    top+='<div class="sw-row"><span>'+CATS[k].n+'</span><div class="sw-ctrl" onclick="flipSw(\''+k+'\')"><span style="color:#689f38">есть</span><div class="pill-sw" id="sw_'+k+'"></div><span style="color:#e64a19">нет</span></div></div>';
  });
  top+='<div style="font-size:11px;color:var(--sub);margin:10px 0 6px">дополнительная информация для модератора и аварийно-диспетчерской службы, нигде не публикуется</div><input id="repPod" placeholder="Подъезд"><input id="repEt" placeholder="Этаж"><input id="repKv" placeholder="Квартира"><button class="btn btn-g" onclick="sendUserReport(\''+hObj.id+'\')">Отправить</button></div></div>';
  $("mainView").innerHTML=top;
};

function addAddrToMulti(){
  let a=($("devAddr")?.value||"").trim(),d=$("devDist")?.value||"Ленинский район";
  if(!a)return toast("Выберите или введите адрес!");
  if(!devMultiAddrs.some(x=>x.addr.toLowerCase()===a.toLowerCase()))devMultiAddrs.push({addr:a,dist:d});
  $("devAddr").value="";paintMultiList();
}
function paintMultiList(){
  let b=$("devMultiBox");if(!b)return;
  b.innerHTML=devMultiAddrs.map((x,i)=>'<span class="sub-pill" style="margin:2px 4px 6px 0">'+esc(x.addr)+' <b style="cursor:pointer;color:var(--bad)" onclick="devMultiAddrs.splice('+i+',1);paintMultiList()">×</b></span>').join("");
}

createOfficialOutage=async function(){
  let curA=($("devAddr")?.value||"").trim(),curD=$("devDist")?.value||"Ленинский район";
  let list=devMultiAddrs.slice();
  if(curA&&!list.some(x=>x.addr.toLowerCase()===curA.toLowerCase()))list.push({addr:curA,dist:curD});
  if(!list.length)return toast("Добавьте хотя бы 1 адрес!");

  let k=$("devKind").value,org=$("devOrg").value,rsn=($("devReason")?.value||"").trim()||REASONS[k][0];
  let unk=$("devEndUnk")?.checked,endAt=parseVlDateTime($("devEndDate")?.value,$("devEndTime")?.value,unk);
  let now=vlNow(),reqNum="№"+(171000+Math.floor(Math.random()*9000));

  for(let i=0;i<list.length;i++){
    let it=list[i],hObj=houses.find(x=>x.addr.toLowerCase()===it.addr.toLowerCase());
    if(!hObj){
      hObj={id:"HC_"+(now+i),addr:it.addr,district:it.dist,subs:45+Math.floor(Math.random()*150),is_custom:true};
      await sb("vl_houses","POST",hObj);houses.push(hObj);
    }
    await sb("vl_outages","POST",{id:"O_"+(now+i)+"_"+i,house_id:hObj.id,addr:hObj.addr,district:hObj.district,kind:k,reason:rsn,org,req_num:reqNum,status:"active",started_at:now,end_at:endAt,is_mass:list.length>1});
  }
  devMultiAddrs=new Array();
  toast("🚨 Заявка "+reqNum+" открыта ("+list.length+" дом.)!");await syncAll();renderDev();
};

const _origRenderDev2=renderDev;
renderDev=function(){
  _origRenderDev2();
  let sel=$("devDur"),today=vlTodayIso();
  if(sel){
    let box=document.createElement("div");
    box.innerHTML="<div style='font-size:12px;color:var(--sub);margin:4px 0'>Дата и время окончания (например 22:00 или послезавтра):</div><div class='row-sb'><input id='devEndDate' type='date' value='"+today+"' style='margin:0'><input id='devEndTime' type='time' value='22:00' style='margin:0'></div><label style='display:flex;align-items:center;gap:6px;font-size:13px;margin:6px 0'><input id='devEndUnk' type='checkbox' style='width:auto;margin:0'> Время окончания неизвестно</label>";
    sel.parentNode.replaceChild(box,sel);
  }
  let inp=$("devAddr");
  if(inp&&!$("devMultiBtn")){
    let addB=document.createElement("button");addB.id="devMultiBtn";addB.className="btn btn-g";addB.style.cssText="margin-bottom:6px;padding:7px;font-size:13px";
    addB.textContent="+ Добавить дом в эту заявку (если несколько домов)";addB.onclick=addAddrToMulti;
    let mBox=document.createElement("div");mBox.id="devMultiBox";
    inp.parentNode.insertBefore(addB,inp.nextSibling);
    addB.parentNode.insertBefore(mBox,addB.nextSibling);
    paintMultiList();
  }
};

openApproveModal=function(repId){
  let r=reports.find(x=>x.id===repId);if(!r)return;
  let orgOpts=ORGS.map(o=>"<option value='"+esc(o)+"'>"+esc(o)+"</option>").join("")+"<option value='—'>— (без организации)</option>";
  let today=vlTodayIso();
  let h="<h3>🚨 Оформление заявки</h3><p style='font-size:13px;color:var(--sub);margin:4px 0 10px'><b>"+esc(r.addr)+"</b> • "+(CATS[r.kind]?.n||r.kind)+"</p>";
  h+="<select id='apOrg'>"+orgOpts+"</select>";
  h+="<input id='apReason' value='"+esc(REASONS[r.kind][0])+"' placeholder='Напишите причину аварии...'>";
  h+="<div style='font-size:12px;color:var(--sub);margin:4px 0'>Дата и время окончания:</div><div class='row-sb'><input id='apEndDate' type='date' value='"+today+"' style='margin:0'><input id='apEndTime' type='time' value='22:00' style='margin:0'></div>";
  h+="<label style='display:flex;align-items:center;gap:6px;font-size:13px;margin:6px 0'><input id='apEndUnk' type='checkbox' style='width:auto;margin:0'> Время окончания неизвестно</label>";
  h+="<button class='btn' style='margin-bottom:6px' onclick='confirmApproveRep(\""+repId+"\")'>Опубликовать заявку</button><button class='btn btn-g' onclick='closeMod()'>Отмена</button>";
  openMod(h);
};
confirmApproveRep=async function(repId){
  let r=reports.find(x=>x.id===repId);if(!r)return;
  let hObj=houses.find(x=>x.id===r.house_id)||{id:r.house_id,addr:r.addr,district:"Ленинский район"};
  let org=$("apOrg").value,rsn=($("apReason").value||"").trim()||REASONS[r.kind][0];
  let endAt=parseVlDateTime($("apEndDate")?.value,$("apEndTime")?.value,$("apEndUnk")?.checked),now=vlNow();
  await sb("vl_outages","POST",{id:"O_"+now,house_id:hObj.id,addr:hObj.addr,district:hObj.district,kind:r.kind,reason:rsn,org,req_num:"№"+(171000+Math.floor(Math.random()*9000)),status:"active",started_at:now,end_at:endAt,is_mass:false});
  await sb("vl_reports?id=eq."+encodeURIComponent(repId),"PATCH",{status:"approved"});
  closeMod();toast("✅ Заявка открыта!");await syncAll();renderDev();
};
// === ЧАСТЬ 1: ФИКС ЗАКРЫТИЯ, НОРМАТИВ БЕЗ ТАЙМЕРА, ПЛАНОВЫЕ ОТКЛЮЧЕНИЯ И «СЕГОДНЯ БЫЛИ ОТКЛЮЧЕНИЯ» ===
durAndNorm=function(startedAt){
  let h=Math.floor(Math.max(0,vlNow()-Number(startedAt||vlNow()))/3600000);
  return h>=4?"(превышает 4 часа)":"(норматив 4 часа)";
};

closeOutage=async function(id){
  let now=vlNow(),o=outages.find(x=>x.id===id);
  let patch={status:"closed"};
  if(!o||!Number(o.end_at||0)||Number(o.end_at)>now)patch.end_at=now;
  await sb("vl_outages?id=eq."+encodeURIComponent(id),"PATCH",patch);
  toast("🔒 Заявка закрыта!");await syncAll();if(curView==="dev")renderDev();
};

const _origAuto3=runAutomation;
runAutomation=async function(){
  let now=vlNow();
  for(let o of outages){
    if(o.status==="planned"&&now>=Number(o.started_at||0)){
      await sb("vl_outages?id=eq."+encodeURIComponent(o.id),"PATCH",{status:"active"});
      o.status="active";
    }
  }
  await _origAuto3();
};

function fmtPlanVl(o){
  let st=Number(o.started_at||vlNow()),en=Number(o.end_at||0);
  let dSt=new Date(st).toLocaleDateString("ru-RU",{timeZone:"Asia/Vladivostok",day:"numeric",month:"short"});
  let tSt=vlFmt(st,false),tEn=en?vlFmt(en,false):"неизвестно";
  let days=Math.max(1,Math.ceil((st-vlNow())/86400000));
  let dWord=days===1?"1 день":days<5?(days+" дня"):(days+" дней");
  return "не будет "+dSt+" с "+tSt+" по "+tEn+" &nbsp;<span style='color:var(--sub)'>(начнётся через "+dWord+")</span>";
}
// === ЧАСТЬ 2: СОСЕДСТВО СТРОГО ПО УЛИЦЕ, ПЛАНОВЫЕ ЗАЯВКИ И «СЕГОДНЯ БЫЛИ ОТКЛЮЧЕНИЯ» ===
renderHouse=function(id){
  let hObj=houses.find(x=>x.id===id)||houses[0];if(!hObj)return;
  if(houseSubTab!=="off"){_origRenderHouse3(id);return;}

  swState={hot:true,cold:true,elec:true,heat:true};
  let now=vlNow(),todayStr=vlDayKey(now);
  let hAct=outages.filter(o=>o.house_id===hObj.id&&o.status==="active");
  let hPlan=outages.filter(o=>o.house_id===hObj.id&&o.status==="planned");
  let hTodayClosed=outages.filter(o=>o.house_id===hObj.id&&o.status==="closed"&&vlDayKey(o.started_at)===todayStr);
  let hReps=reports.filter(r=>r.house_id===hObj.id&&vlDayKey(r.created_at)===todayStr);
  let subbed=localStorage.getItem("vl_sub_"+hObj.id)==="1";
  let mySt=String(hObj.addr||"").trim().split(" ").slice(0,-1).join(" ").toLowerCase();

  let top='<div class="row-sb" style="margin-bottom:6px"><button class="lnk" onclick="openHome()">← На главную</button><button class="lnk" onclick="setMyHome(\''+hObj.id+'\')">🏠 Сделать моим домом</button></div>';
  top+='<h1 style="font-size:24px;font-weight:700;margin-top:6px;position:relative"><span style="cursor:pointer;padding-right:6px" onclick="toggleHouseMenu()">≡</span>'+esc(hObj.addr)+'<div id="vlHMenu" style="display:none;position:absolute;background:#fff;border:1px solid var(--brd);border-radius:10px;box-shadow:0 6px 20px rgba(0,0,0,.15);padding:6px 0;z-index:50;min-width:200px;font-size:15px;font-weight:500"><div style="padding:9px 14px;cursor:pointer;font-weight:700;background:#f4f6f8" onclick="houseSubTab=\'off\';renderHouse(\''+hObj.id+'\')">Отключения</div><div style="padding:9px 14px;cursor:pointer;color:var(--link)" onclick="houseSubTab=\'hist\';renderHouse(\''+hObj.id+'\')">История отключений</div><div style="padding:9px 14px;cursor:pointer;color:var(--link)" onclick="houseSubTab=\'info\';renderHouse(\''+hObj.id+'\')">Информация о доме</div></div></h1>';
  top+='<div style="color:var(--sub);font-size:14px;margin:3px 0 10px">'+esc(hObj.district)+(hObj.is_custom?' • <i>Новый квартал</i>':'')+'</div>';
  top+='<div style="display:flex;align-items:center;gap:10px;margin-bottom:4px"><span class="ico-c" style="background:#1565c0;font-weight:900">+</span><button class="lnk" onclick="toggleSub(\''+hObj.id+'\')">'+(subbed?'Вы подписаны на уведомления':'Подписаться на уведомления об отключении воды и света')+'</button></div>';
  top+='<div class="sub-pill">'+Number(hObj.subs||50)+' подписчиков</div>';

  let cards="";
  activeKinds().forEach(k=>{
    let o=hAct.find(x=>x.kind===k),pl=hPlan.find(x=>x.kind===k),kr=hReps.filter(r=>r.kind===k);
    let neighList=mySt?outages.filter(x=>x.status==="active"&&x.kind===k&&x.house_id!==hObj.id&&String(x.addr||"").toLowerCase().startsWith(mySt+" ")):new Array();
    if(!o&&!pl&&!kr.length&&!neighList.length)return;

    cards+='<div style="padding:12px 0;border-bottom:1px solid var(--brd)"><div style="display:flex;align-items:center;gap:10px;margin-bottom:6px"><span class="ico-c" style="background:'+CATS[k].bg+'">'+CATS[k].ico+'</span><b style="font-size:16px">'+CATS[k].n+'</b></div>';
    if(o){
      cards+='<div class="st-red">'+fmtEndVl(o.end_at)+' &nbsp;<span style="color:var(--sub);font-weight:400">'+durAndNorm(o.started_at)+'</span></div>';
      cards+='<div style="font-size:14px;line-height:1.4">'+esc(o.reason)+' (<button class="lnk" onclick="openReqCard(\''+esc(o.req_num)+'\')">'+esc(o.req_num)+'</button>)</div>';
      cards+='<div style="font-size:12px;color:var(--sub);margin-top:3px;text-decoration:underline">'+esc(o.org)+'</div>';
    }
    if(pl){
      cards+='<div style="font-size:14px;margin:'+(o?'8px':'0')+' 0 3px">'+fmtPlanVl(pl)+'</div>';
      cards+='<div style="font-size:14px;line-height:1.4">'+esc(pl.reason)+' (<button class="lnk" onclick="openReqCard(\''+esc(pl.req_num)+'\')">'+esc(pl.req_num)+'</button>)</div>';
      cards+='<div style="font-size:12px;color:var(--sub);margin-top:3px;text-decoration:underline">'+esc(pl.org)+'</div>';
    }
    if(!o&&!pl){
      if(kr.length){
        let mins=Math.max(1,Math.floor((now-Number(kr[0].created_at||now))/60000));
        cards+='<div style="font-size:14px;margin-bottom:4px"><b>'+kr.length+' сообщения, что нет</b> <span style="color:var(--sub)">('+agoTxt(kr[0].created_at)+')</span></div>';
        if(mins>=6&&mins<=10)cards+='<div style="font-size:13px;color:#e65100;line-height:1.4;margin-bottom:6px">Не удалось дозвониться до обслуживающей организации, повторная попытка через 5 минут</div>';
        else if(mins>=11)cards+='<div style="font-size:13px;color:#455a64;line-height:1.4;margin-bottom:6px">Отключение не подтвердилось, требуется обращение в обслуживающую организацию</div>';
      }
      if(neighList.length){
        let oldest=neighList.reduce((a,b)=>Number(a.started_at)<Number(b.started_at)?a:b);
        let links=neighList.map(n=>'<button class="lnk" onclick="openHouse(\''+n.house_id+'\')">'+esc(n.addr)+'</button>').join(", ");
        cards+='<div style="font-size:13px;margin-top:4px;line-height:1.5">нет по соседству &nbsp;<span style="color:var(--sub)">'+durAndNorm(oldest.started_at)+'</span><br>'+links+'</div>';
      }
    }
    cards+='</div>';
  });

  if(!cards)top+='<div class="st-ok"><div class="ok-ring">✓</div><div>На данный момент информации по отключениям в этом доме нет</div></div>';
  else top+=cards;
  if(hTodayClosed.length)top+='<div style="padding:10px 0"><button class="lnk" onclick="houseSubTab=\'hist\';renderHouse(\''+hObj.id+'\')">сегодня были отключения</button></div>';

  top+='<div class="rep-box" style="padding:0;background:none;border:none" data-acc-ok="1"><button class="btn btn-g" style="padding:13px;font-size:15px;border:1px solid var(--brd)" onclick="let p=this.nextElementSibling;p.style.maxHeight=p.style.maxHeight===\'700px\'?\'0px\':\'700px\';p.style.padding=p.style.maxHeight===\'700px\'?\'14px\':\'0 14px\'">Сообщите, если у вас что-то отключили об отключении</button><div style="max-height:0px;overflow:hidden;transition:all .35s ease;background:#f7f8fa;border:1px solid var(--brd);border-top:none;border-radius:0 0 10px 10px;padding:0 14px"><div style="text-align:center;font-size:15px;font-weight:600;margin-bottom:10px;color:#37474f">Сообщите, если у вас что-то отключили об отключении</div>';
  activeKinds().forEach(k=>top+='<div class="sw-row"><span>'+CATS[k].n+'</span><div class="sw-ctrl" onclick="flipSw(\''+k+'\')"><span style="color:#689f38">есть</span><div class="pill-sw" id="sw_'+k+'"></div><span style="color:#e64a19">нет</span></div></div>');
  top+='<div style="font-size:11px;color:var(--sub);margin:10px 0 6px">дополнительная информация для модератора и аварийно-диспетчерской службы, нигде не публикуется</div><input id="repPod" placeholder="Подъезд"><input id="repEt" placeholder="Этаж"><input id="repKv" placeholder="Квартира"><button class="btn btn-g" onclick="sendUserReport(\''+hObj.id+'\')">Отправить</button></div></div>';
  $("mainView").innerHTML=top;
};

const _origRenderDev3=renderDev;
renderDev=function(){
  _origRenderDev3();
  let kSel=$("devKind"),today=vlTodayIso();
  if(kSel&&!$("devModeSel")){
    let mBox=document.createElement("div");
    mBox.innerHTML='<select id="devModeSel" onchange="$(\'devPlanBox\').style.display=this.value===\'planned\'?\'block\':\'none\'"><option value="active">🚨 Аварийное отключение (сейчас)</option><option value="planned">📅 Плановое отключение (заранее)</option></select><div id="devPlanBox" style="display:none;background:#f4f6f8;padding:8px;border-radius:8px;margin-bottom:8px"><div style="font-size:12px;color:var(--sub);margin-bottom:4px">Дата и время начала планового отключения:</div><div class="row-sb"><input id="devStartDate" type="date" value="'+today+'" style="margin:0"><input id="devStartTime" type="time" value="09:00" style="margin:0"></div></div>';
    kSel.parentNode.insertBefore(mBox,kSel);
  }
  let planAct=outages.filter(o=>o.status==="planned");
  if(planAct.length){
    let pCard=document.createElement("div");pCard.className="box";
    pCard.innerHTML='<h4 style="margin-bottom:8px">📅 Запланированные заявки ('+planAct.length+')</h4>'+planAct.map(o=>'<div style="padding:7px 0;border-bottom:1px solid var(--brd);font-size:13px"><b>'+esc(o.addr)+'</b> • '+(CATS[o.kind]?.n||o.kind)+' ('+esc(o.req_num)+')<div style="color:var(--sub);font-size:12px">Начало: '+vlFmt(o.started_at,true)+' • '+esc(o.reason)+'</div><button class="btn btn-d" style="padding:5px;font-size:12px;margin-top:4px" onclick="closeOutage(\''+o.id+'\')">Отменить плановую заявку</button></div>').join("");
    $("mainView").appendChild(pCard);
  }
};

createOfficialOutage=async function(){
  let curA=($("devAddr")?.value||"").trim(),curD=$("devDist")?.value||"Ленинский район";
  let list=devMultiAddrs.slice();
  if(curA&&!list.some(x=>x.addr.toLowerCase()===curA.toLowerCase()))list.push({addr:curA,dist:curD});
  if(!list.length)return toast("Добавьте хотя бы 1 адрес!");

  let mode=$("devModeSel")?.value||"active",k=$("devKind").value,org=$("devOrg").value;
  let rsn=($("devReason")?.value||"").trim()||REASONS[k][0];
  let startAt=mode==="planned"?(parseVlDateTime($("devStartDate")?.value,$("devStartTime")?.value,false)||vlNow()):vlNow();
  let endAt=parseVlDateTime($("devEndDate")?.value,$("devEndTime")?.value,$("devEndUnk")?.checked);
  let reqNum="№"+(171000+Math.floor(Math.random()*9000));

  for(let i=0;i<list.length;i++){
    let it=list[i],hObj=houses.find(x=>x.addr.toLowerCase()===it.addr.toLowerCase());
    if(!hObj){hObj={id:"HC_"+(vlNow()+i),addr:it.addr,district:it.dist,subs:45+Math.floor(Math.random()*150),is_custom:true};await sb("vl_houses","POST",hObj);houses.push(hObj);}
    await sb("vl_outages","POST",{id:"O_"+(vlNow()+i)+"_"+i,house_id:hObj.id,addr:hObj.addr,district:hObj.district,kind:k,reason:rsn,org,req_num:reqNum,status:mode,started_at:startAt,end_at:endAt,is_mass:list.length>1});
  }
  devMultiAddrs=new Array();
  toast((mode==="planned"?"📅 Плановая заявка ":"🚨 Заявка ")+reqNum+" создана!");await syncAll();renderDev();
};
// === ФИКС «ИДЁТ СЕЙЧАС» В ИСТОРИИ ДЛЯ ВСЕХ ЗАКРЫТЫХ ЗАЯВОК ===
const _origRenderHistFix=_origRenderHouse3;
_origRenderHouse3=function(id){
  if(houseSubTab==="hist"){
    outages.forEach(o=>{
      if(o.status==="closed"&&!Number(o.end_at||0))o.end_at=Number(o.started_at||vlNow())+3600000;
    });
  }
  _origRenderHistFix(id);
};

// === ПОЛНЫЙ ДЕНЬ ЖАЛОБ БОТОВ И ЖИЛЬЦОВ ДО 00:00 ВЛАДИВОСТОКА + СТАТУС «ЧТО НЕ БЫЛО СЕГОДНЯ» ЧЕРЕЗ 1 ЧАС ===
function repCountWord(n,pastHour){
  let m10=n%10,m100=n%100;
  let w=(m10===1&&m100!==11)?"жалоба":(m10>=2&&m10<=4&&(m100<10||m100>=20))?"жалобы":"жалоб";
  return pastHour?(n+" "+w+", что не было сегодня"):(n+" "+w+", что нет");
}

const _origRenderHouse4=renderHouse;
renderHouse=function(id){
  let hObj=houses.find(x=>x.id===id)||houses[0];if(!hObj)return;
  if(houseSubTab!=="off"){_origRenderHouse4(id);return;}

  swState={hot:true,cold:true,elec:true,heat:true};
  let now=vlNow(),todayStr=vlDayKey(now);
  let hAct=outages.filter(o=>o.house_id===hObj.id&&o.status==="active");
  let hPlan=outages.filter(o=>o.house_id===hObj.id&&o.status==="planned");
  let hTodayClosed=outages.filter(o=>o.house_id===hObj.id&&o.status==="closed"&&vlDayKey(o.started_at)===todayStr);
  let hReps=reports.filter(r=>r.house_id===hObj.id&&vlDayKey(r.created_at)===todayStr);
  let subbed=localStorage.getItem("vl_sub_"+hObj.id)==="1";
  let mySt=String(hObj.addr||"").trim().split(" ").slice(0,-1).join(" ").toLowerCase();

  let top='<div class="row-sb" style="margin-bottom:6px"><button class="lnk" onclick="openHome()">← На главную</button><button class="lnk" onclick="setMyHome(\''+hObj.id+'\')">🏠 Сделать моим домом</button></div>';
  top+='<h1 style="font-size:24px;font-weight:700;margin-top:6px;position:relative"><span style="cursor:pointer;padding-right:6px" onclick="toggleHouseMenu()">≡</span>'+esc(hObj.addr)+'<div id="vlHMenu" style="display:none;position:absolute;background:#fff;border:1px solid var(--brd);border-radius:10px;box-shadow:0 6px 20px rgba(0,0,0,.15);padding:6px 0;z-index:50;min-width:200px;font-size:15px;font-weight:500"><div style="padding:9px 14px;cursor:pointer;font-weight:700;background:#f4f6f8" onclick="houseSubTab=\'off\';renderHouse(\''+hObj.id+'\')">Отключения</div><div style="padding:9px 14px;cursor:pointer;color:var(--link)" onclick="houseSubTab=\'hist\';renderHouse(\''+hObj.id+'\')">История отключений</div><div style="padding:9px 14px;cursor:pointer;color:var(--link)" onclick="houseSubTab=\'info\';renderHouse(\''+hObj.id+'\')">Информация о доме</div></div></h1>';
  top+='<div style="color:var(--sub);font-size:14px;margin:3px 0 10px">'+esc(hObj.district)+(hObj.is_custom?' • <i>Новый квартал</i>':'')+'</div>';
  top+='<div style="display:flex;align-items:center;gap:10px;margin-bottom:4px"><span class="ico-c" style="background:#1565c0;font-weight:900">+</span><button class="lnk" onclick="toggleSub(\''+hObj.id+'\')">'+(subbed?'Вы подписаны на уведомления':'Подписаться на уведомления об отключении воды и света')+'</button></div>';
  top+='<div class="sub-pill">'+Number(hObj.subs||50)+' подписчиков</div>';

  let cards="";
  activeKinds().forEach(k=>{
    let o=hAct.find(x=>x.kind===k),pl=hPlan.find(x=>x.kind===k),kr=hReps.filter(r=>r.kind===k);
    let neighList=mySt?outages.filter(x=>x.status==="active"&&x.kind===k&&x.house_id!==hObj.id&&String(x.addr||"").toLowerCase().startsWith(mySt+" ")):new Array();
    if(!o&&!pl&&!kr.length&&!neighList.length)return;

    cards+='<div style="padding:12px 0;border-bottom:1px solid var(--brd)"><div style="display:flex;align-items:center;gap:10px;margin-bottom:6px"><span class="ico-c" style="background:'+CATS[k].bg+'">'+CATS[k].ico+'</span><b style="font-size:16px">'+CATS[k].n+'</b></div>';
    if(o){
      cards+='<div class="st-red">'+fmtEndVl(o.end_at)+' &nbsp;<span style="color:var(--sub);font-weight:400">'+durAndNorm(o.started_at)+'</span></div>';
      cards+='<div style="font-size:14px;line-height:1.4">'+esc(o.reason)+' (<button class="lnk" onclick="openReqCard(\''+esc(o.req_num)+'\')">'+esc(o.req_num)+'</button>)</div>';
      cards+='<div style="font-size:12px;color:var(--sub);margin-top:3px;text-decoration:underline">'+esc(o.org)+'</div>';
    }
    if(pl){
      cards+='<div style="font-size:14px;margin:'+(o?'8px':'0')+' 0 3px">'+fmtPlanVl(pl)+'</div>';
      cards+='<div style="font-size:14px;line-height:1.4">'+esc(pl.reason)+' (<button class="lnk" onclick="openReqCard(\''+esc(pl.req_num)+'\')">'+esc(pl.req_num)+'</button>)</div>';
      cards+='<div style="font-size:12px;color:var(--sub);margin-top:3px;text-decoration:underline">'+esc(pl.org)+'</div>';
    }
    if(!o&&!pl){
      if(kr.length){
        let mins=Math.max(1,Math.floor((now-Number(kr[0].created_at||now))/60000));
        if(mins>=60){
          cards+='<div style="font-size:14px;color:var(--sub);margin-bottom:4px">'+repCountWord(kr.length,true)+'</div>';
        }else{
          cards+='<div style="font-size:14px;margin-bottom:4px"><b>'+repCountWord(kr.length,false)+'</b> <span style="color:var(--sub)">('+agoTxt(kr[0].created_at)+')</span></div>';
          if(mins>=6&&mins<=10)cards+='<div style="font-size:13px;color:#e65100;line-height:1.4;margin-bottom:6px">Не удалось дозвониться до обслуживающей организации, повторная попытка через 5 минут</div>';
          else if(mins>=11)cards+='<div style="font-size:13px;color:#455a64;line-height:1.4;margin-bottom:6px">Отключение не подтвердилось, требуется обращение в обслуживающую организацию</div>';
        }
      }
      if(neighList.length){
        let oldest=neighList.reduce((a,b)=>Number(a.started_at)<Number(b.started_at)?a:b);
        let links=neighList.map(n=>'<button class="lnk" onclick="openHouse(\''+n.house_id+'\')">'+esc(n.addr)+'</button>').join(", ");
        cards+='<div style="font-size:13px;margin-top:4px;line-height:1.5">нет по соседству &nbsp;<span style="color:var(--sub)">'+durAndNorm(oldest.started_at)+'</span><br>'+links+'</div>';
      }
    }
    cards+='</div>';
  });

  if(!cards)top+='<div class="st-ok"><div class="ok-ring">✓</div><div>На данный момент информации по отключениям в этом доме нет</div></div>';
  else top+=cards;
  if(hTodayClosed.length)top+='<div style="padding:10px 0"><button class="lnk" onclick="houseSubTab=\'hist\';renderHouse(\''+hObj.id+'\')">сегодня были отключения</button></div>';

  top+='<div class="rep-box" style="padding:0;background:none;border:none" data-acc-ok="1"><button class="btn btn-g" style="padding:13px;font-size:15px;border:1px solid var(--brd)" onclick="let p=this.nextElementSibling;p.style.maxHeight=p.style.maxHeight===\'700px\'?\'0px\':\'700px\';p.style.padding=p.style.maxHeight===\'700px\'?\'14px\':\'0 14px\'">Сообщите, если у вас что-то отключили об отключении</button><div style="max-height:0px;overflow:hidden;transition:all .35s ease;background:#f7f8fa;border:1px solid var(--brd);border-top:none;border-radius:0 0 10px 10px;padding:0 14px"><div style="text-align:center;font-size:15px;font-weight:600;margin-bottom:10px;color:#37474f">Сообщите, если у вас что-то отключили об отключении</div>';
  activeKinds().forEach(k=>top+='<div class="sw-row"><span>'+CATS[k].n+'</span><div class="sw-ctrl" onclick="flipSw(\''+k+'\')"><span style="color:#689f38">есть</span><div class="pill-sw" id="sw_'+k+'"></div><span style="color:#e64a19">нет</span></div></div>');
  top+='<div style="font-size:11px;color:var(--sub);margin:10px 0 6px">дополнительная информация для модератора и аварийно-диспетчерской службы, нигде не публикуется</div><input id="repPod" placeholder="Подъезд"><input id="repEt" placeholder="Этаж"><input id="repKv" placeholder="Квартира"><button class="btn btn-g" onclick="sendUserReport(\''+hObj.id+'\')">Отправить</button></div></div>';
  $("mainView").innerHTML=top;
};
// === «У ВСЕХ ЕСТЬ», КНОПКА «ПЛАНОВЫЕ — N» И АВТО-ПЛАНОВЫЕ ЗАЯВКИ (1–10 ДОМОВ, ПН–ПТ) ===
function houseCountWord(n){
  if(!n)return "у всех есть";
  let m10=n%10,m100=n%100;
  let w=(m10===1&&m100!==11)?"дом":(m10>=2&&m10<=4&&(m100<10||m100>=20))?"дома":"домов";
  return n+" "+w;
}

const _origAuto4=runAutomation;
runAutomation=async function(){
  await _origAuto4();
  if(!houses.length)return;
  let now=vlNow();
  // Авто-плановое отключение ~3 раза в неделю (раз в 56 часов) на 1–10 домов, строго Пн–Пт
  if(now-Number(cfg.lastPlanAt||0)>56*3600000){
    cfg.lastPlanAt=now;await saveCfg();
    let d=new Date(now+10*3600000);
    let addDays=1+Math.floor(Math.random()*4);
    d.setUTCDate(d.getUTCDate()+addDays);
    let wd=d.getUTCDay(); // 0=Вс, 6=Сб
    if(wd===6)d.setUTCDate(d.getUTCDate()+2);
    else if(wd===0)d.setUTCDate(d.getUTCDate()+1);
    let isoDay=d.toISOString().slice(0,10);
    let startAt=Date.parse(isoDay+"T09:00:00+10:00");
    let endAt=Date.parse(isoDay+"T17:00:00+10:00");

    let baseH=houses[Math.floor(Math.random()*houses.length)];
    let stPrefix=String(baseH.addr||"").trim().split(" ").slice(0,-1).join(" ").toLowerCase();
    let pool=houses.filter(x=>stPrefix&&String(x.addr||"").toLowerCase().startsWith(stPrefix+" "));
    if(!pool.length)pool=[baseH];
    let cnt=Math.min(pool.length,1+Math.floor(Math.random()*10));
    let picked=pool.slice(0,cnt);

    let ks=activeKinds(),k=ks[Math.floor(Math.random()*ks.length)];
    let org=ORGS[Math.floor(Math.random()*ORGS.length)];
    let reqNum="№"+(173000+Math.floor(Math.random()*6000));
    let rsn="Планово-предупредительный ремонт на сетях ("+CATS[k].n.toLowerCase()+")";

    for(let i=0;i<picked.length;i++){
      let h=picked[i];
      await sb("vl_outages","POST",{id:"O_PL_"+(now+i)+"_"+i,house_id:h.id,addr:h.addr,district:h.district,kind:k,reason:rsn,org,req_num:reqNum,status:"planned",started_at:startAt,end_at:endAt,is_mass:picked.length>1});
    }
  }
};

renderHome=function(){
  let myH=houses.find(x=>x.id===myHouseId)||houses[0]||{id:"H1",addr:"Толстого ул. 45",district:"Ленинский район"};
  let now=vlNow(),todayStr=vlDayKey(now),curH=vlHour(now);
  let actOut=outages.filter(o=>o.status==="active");
  let todayOut=outages.filter(o=>vlDayKey(o.started_at)===todayStr);
  let planOut=outages.filter(o=>o.status==="planned");
  let list=(homeTab==="now")?actOut:todayOut;

  let h='<div class="row-sb" style="margin-bottom:14px"><button class="lnk" style="font-weight:600" onclick="openHouse(\''+myH.id+'\')">'+esc(myH.addr)+'</button><button class="lnk" style="font-size:13px" onclick="openSearch()">[ другой адрес ]</button></div>';
  h+='<h2 style="font-size:21px;font-weight:700;margin-bottom:8px">Аварийность по жалобам</h2>';
  h+='<div style="font-size:13px;color:var(--link);margin-bottom:4px">24 часа (время Владивостока: '+vlFmt(now)+')</div>';

  h+='<div class="bars">';
  for(let i=23;i>=0;i--){
    let hr=(curH-i+24)%24,tFrom=now-(i+1)*3600000,tTo=now-i*3600000,segs="";
    activeKinds().forEach(k=>{
      let cnt=reports.filter(r=>r.kind===k&&Number(r.created_at)>=tFrom&&Number(r.created_at)<tTo).length+outages.filter(o=>o.kind===k&&Number(o.started_at)>=tFrom&&Number(o.started_at)<tTo).length;
      if(cnt>0)segs+='<div class="seg" style="height:'+Math.min(18,cnt*6)+'px;background:'+CATS[k].bg+'"></div>';
    });
    h+='<div class="bcol" title="'+hr+':00">'+segs+'</div>';
  }
  h+='</div>';

  h+='<h2 style="font-size:21px;font-weight:700;margin:18px 0 8px">'+(homeTab==="now"?"Сейчас в городе":"Всего за сегодня")+'</h2>';
  activeKinds().forEach(k=>{
    let cnt=list.filter(o=>o.kind===k).length;
    let label=cnt>0?('<span class="lnk" style="text-decoration:underline">нет '+CATS[k].gen+'</span>'):('<span style="color:var(--txt);font-size:14px">'+CATS[k].n.toLowerCase()+'</span>');
    h+='<div class="cat-row" onclick="openCatList(\''+k+'\')"><div class="cat-l"><span class="ico-c" style="background:'+CATS[k].bg+'">'+CATS[k].ico+'</span>'+label+'</div><span style="font-size:14px;color:'+(cnt?'var(--txt)':'var(--sub)')+'">'+houseCountWord(cnt)+'</span></div>';
  });

  h+='<div class="tabs-line"><span>Сегодня:</span>';
  h+='<button class="lnk '+(homeTab==="now"?"tab-a":"")+'" onclick="homeTab=\'now\';renderHome()">сейчас в городе</button><span>|</span>';
  h+='<button class="lnk '+(homeTab==="today"?"tab-a":"")+'" onclick="homeTab=\'today\';renderHome()">общая сводка ('+todayOut.length+')</button>';
  if(planOut.length)h+='<span>|</span><button class="lnk" onclick="openPlannedList()">плановые — '+planOut.length+'</button>';
  h+='</div>';
  if(isDev)h+='<button class="btn" style="margin-top:8px" onclick="curView=\'dev\';renderDev()">🛠️ Открыть панель разработчика (Заявки и жалобы)</button>';
  $("mainView").innerHTML=h;
};

function openPlannedList(){
  curView="planned";
  let list=outages.filter(o=>o.status==="planned");
  let h='<div class="tabs-line" style="padding-top:0"><button class="lnk" onclick="openHome()">← к общей сводке</button></div>';
  h+='<h2 style="font-size:21px;margin:6px 0 12px">Плановые отключения ('+list.length+')</h2>';
  if(!list.length){$("mainView").innerHTML=h+'<div class="box"><span style="color:var(--sub)">Запланированных отключений сейчас нет</span></div>';return;}
  let byDist={};
  list.forEach(o=>{let d=o.district||"Ленинский район";if(!byDist[d])byDist[d]=new Array();byDist[d].push(o);});
  Object.keys(byDist).forEach(d=>{
    let arr=byDist[d];
    h+='<h3 style="font-size:18px;margin:12px 0 6px">'+esc(d)+' ('+arr.length+')</h3>';
    arr.forEach(o=>{
      let c=CATS[o.kind]||CATS.cold;
      h+='<div class="box" style="cursor:pointer" onclick="openHouse(\''+o.house_id+'\')"><div class="row-sb"><b>'+esc(o.addr)+'</b><span class="sub-pill" style="margin:0">'+c.ico+' '+c.n+'</span></div>';
      h+='<div style="font-size:13px;margin-top:4px">'+fmtPlanVl(o)+'</div><div style="font-size:12px;color:var(--sub);margin-top:2px">'+esc(o.reason)+' ('+esc(o.req_num)+')</div></div>';
    });
  });
  $("mainView").innerHTML=h;
}

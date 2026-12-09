/* GitHub Pages: isolated browser-only mock API. No real accounts, no network booking. */
(()=>{"use strict";
const realFetch=window.fetch.bind(window), key="barber-clan-pages-v1";
const branchNames={marx:"Карла Маркса, 90",krasrab:"Красноярский рабочий, 118"};
const branches=Object.entries(branchNames).map(([id,name],i)=>({id,name,masters:[1,2,3].map(n=>({id:i*10+n,name:"Тестовый мастер "+n,demo:true}))}));
const catalog=window.BARBER_CATALOG;
let state={bookings:[],blocks:[],messages:[],reviews:[]},admin=false;
try{const saved=JSON.parse(localStorage.getItem(key));if(saved&&Array.isArray(saved.bookings)&&Array.isArray(saved.blocks)&&Array.isArray(saved.messages)&&Array.isArray(saved.reviews))state=saved;}catch{}
function save(){try{localStorage.setItem(key,JSON.stringify(state));}catch{}}
function result(data,status=200){return new Response(JSON.stringify(data),{status,headers:{"Content-Type":"application/json"}});}
function fail(error,status=400){return result({error},status);}
const today=()=>new Intl.DateTimeFormat("en-CA",{timeZone:"Asia/Krasnoyarsk",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date());
function dayList(){const d=new Date(today()+"T12:00:00Z");return Array.from({length:150},(_,i)=>{const a=new Date(d);a.setUTCDate(a.getUTCDate()+i);return a.toISOString().slice(0,10);});}
function slots(branch,date,barber,duration=60){
if(!dayList().includes(date)||state.blocks.some(b=>b.branch===branch&&b.date===date))return [];
const ids=branches.find(b=>b.id===branch)?.masters.map(m=>m.id).filter(id=>barber==null||id===barber)||[];
const current=new Intl.DateTimeFormat("en-GB",{timeZone:"Asia/Krasnoyarsk",hour:"2-digit",minute:"2-digit",hourCycle:"h23"}).format(new Date()).split(":").map(Number);
const active=state.bookings.filter(b=>b.date===date&&["new","confirmed"].includes(b.status));
const out=[];
for(let start=540;start+duration<=1260;start+=30){
if(date===today()&&start<=current[0]*60+current[1])continue;
const masters=ids.filter(id=>!active.some(b=>b.barber_id===id&&start<b.start_minute+b.duration_minutes&&start+duration>b.start_minute));
if(masters.length)out.push({start,masters,count:masters.length});
}return out;
}
function quote(p){const main=catalog.main.find(i=>i.id===p.service),extras=p.extras||[];if(!main||!Array.isArray(extras)||new Set(extras).size!==extras.length||extras.some(id=>!catalog.extras.some(i=>i.id===id))||(p.service==="haircut"&&extras.includes("styling")))return null;
const items=[main,...extras.map(id=>catalog.extras.find(i=>i.id===id))];return {items,total:items.reduce((a,i)=>a+i.price,0),from_price:items.some(i=>i.from_price),duration_minutes:Math.ceil(items.reduce((a,i)=>a+i.minutes,0)/30)*30};}
function nextId(list){return Math.max(0,...list.map(i=>i.id||0))+1;}
window.fetch=async (input,opts={})=>{
if(typeof input!=="string"||!input.startsWith("/api/"))return realFetch(input,opts);
const u=new URL(input,"https://demo.invalid"),path=u.pathname.slice(5),post=opts.method==="POST";let p={};try{p=JSON.parse(opts.body||"{}");}catch{return fail("Некорректный запрос");}
const branch=u.searchParams.get("branch")||p.branch||"marx",date=u.searchParams.get("date")||p.date,raw=u.searchParams.get("barber"),barber=raw?Number(raw):p.barber_id??null;
if(path==="branches")return result(branches);
if(path==="catalog")return result(catalog);
if(path==="calendar")return result(dayList().map(date=>({date,remaining:slots(branch,date,null).length})));
if(path==="slots")return result(slots(branch,date,barber).map(({start,count})=>({start,count})));
if(path==="quote"||path==="bookings"&&post){const q=quote(p);if(!q)return fail("Выберите корректные услуги");
const available=slots(branch,date,barber,q.duration_minutes);
if(path==="quote")return result({...q,slots:available.map(({start,count})=>({start,count}))});
const match=available.find(s=>s.start===p.start_minute);if(!match)return fail("Окно уже недоступно",409);
if(!p.name?.trim())return fail("Введите тестовое имя");
const b={id:nextId(state.bookings),owner:"demo",name:p.name,comment:p.comment||"",date,branch,service:p.service,start_minute:p.start_minute,barber_id:match.masters[0],requested_barber:barber,duration_minutes:q.duration_minutes,extras_json:JSON.stringify(p.extras||[]),total:q.total,from_price:q.from_price,status:"new"};state.bookings.push(b);save();return result(b,201);}
if(path==="bookings")return result(state.bookings);
let m=path.match(/^bookings\/(\d+)\/cancel$/);
if(m&&post){const b=state.bookings.find(b=>b.id===Number(m[1]));if(!b||!["new","confirmed"].includes(b.status))return fail("Нельзя отменить",409);b.status="cancelled";save();return result({ok:true});}
if(path==="chat"){if(post){if(!p.text?.trim())return fail("Введите сообщение");state.messages.push({id:nextId(state.messages),owner:"demo",sender:"client",text:p.text});save();return result({ok:true});}return result(state.messages);}
if(path==="reviews"){if(post){if(!state.bookings.some(b=>b.status==="completed"))return fail("Отзыв после завершённого визита",403);state.reviews.push({id:nextId(state.reviews),rating:Number(p.rating),text:p.text,approved:0});save();return result({ok:true});}return result(state.reviews.filter(r=>r.approved));}
if(path==="admin/login"){if(p.password!=="demo")return fail("Демо-пароль: demo",403);admin=true;return result({ok:true});}
if(path==="admin/logout"){admin=false;return result({ok:true});}
if(path.startsWith("admin")&&!admin)return fail("Требуется вход",403);
if(path==="admin")return result({bookings:state.bookings,messages:state.messages,reviews:state.reviews});
m=path.match(/^admin\/bookings\/(\d+)$/);if(m&&post){const b=state.bookings.find(b=>b.id===Number(m[1]));if(!b||!({new:["confirmed","rejected"],confirmed:["completed","rejected"]}[b.status]||[]).includes(p.status))return fail("Недопустимый статус",409);b.status=p.status;save();return result({ok:true});}
if(path==="admin/blocks"){state.blocks=state.blocks.filter(b=>b.branch!==branch||b.date!==date);if(p.blocked==="1")state.blocks.push({branch,date});save();return result({ok:true});}
if(path==="admin/reply"){state.messages.push({id:nextId(state.messages),owner:"demo",sender:"admin",text:p.text});save();return result({ok:true});}
m=path.match(/^admin\/reviews\/(\d+)$/);if(m&&post){const r=state.reviews.find(r=>r.id===Number(m[1]));if(r)r.approved=p.approved?1:0;save();return result({ok:true});}
return fail("Демо: маршрут не поддерживается",404);
};
})();

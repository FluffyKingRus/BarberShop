'use strict';
const $=id=>document.getElementById(id);
const csrf=document.querySelector('meta[name=csrf-token]').content;
const services={haircut:'Мужская стрижка',haircut_beard:'Стрижка + борода'};
const statuses={new:'Новая заявка',confirmed:'Записан',completed:'Визит завершён',rejected:'Отклонена',cancelled:'Отменена'};
let service='haircut', selected=null, filter='new', branch='marx', branchData=[], calendarEpoch=0, submitting=false;
const branchNames={marx:'Карла Маркса, 90',krasrab:'Красноярский рабочий, 118'};
const masterName=(branch,id)=>id==null?'Любой свободный мастер':(branchData.find(b=>b.id===branch)?.masters.find(m=>m.id===id)?.name||'Мастер № '+id);
function renderMasters(){const select=$('masterChoice');const list=branchData.find(b=>b.id===branch)?.masters||[];const opts=[new Option('Любой свободный мастер',''),...list.map(m=>new Option(m.name,String(m.id)))];select.replaceChildren(...opts);$('masterHint').hidden=list.length>0;updateSummary();}

const fmt=d=>new Date(d+'T12:00:00').toLocaleDateString('ru-RU',{day:'numeric',month:'long'});
function el(tag,text,cls){const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n;}
function btn(text,fn){const n=el('button',text,'secondary');n.type='button';n.onclick=()=>fn().catch(e=>alert(e.message));return n;}
function card(...children){const n=el('div',null,'card');n.append(...children);return n;}
function fill(id,items){$(id).replaceChildren(...(items.length?items:[el('p','Пока ничего нет','empty')]));}
async function api(path,data){const options=data===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify(data)};const r=await fetch('/api/'+path,options);const b=await r.json();if(!r.ok)throw Error(b.error||'Ошибка запроса');return b;}
function updateSummary(){ $('selectedDate').textContent=selected?fmt(selected):'Выберите дату';$('selectedService').textContent=services[service];$('selectedBranch').textContent=branchNames[branch];$('selectedMaster').textContent=masterName(branch,$('masterChoice').value?Number($('masterChoice').value):null);$('priceHint').textContent=service==='haircut'?'Стрижка от 400 ₽. Итоговую стоимость и время уточнит администратор.':'Стоимость комплекса и время уточнит администратор.';$('book').disabled=!selected||submitting;}
async function calendar(){const epoch=++calendarEpoch;const days=await api('calendar?branch='+branch);if(epoch!==calendarEpoch)return;if(selected&&!days.some(d=>d.date===selected&&d.remaining))selected=null;const strip=$('dayStrip');const scroll=strip.scrollLeft;strip.replaceChildren(...days.map(d=>{const day=new Date(d.date+'T12:00:00');const n=el('button',null,'day-tile'+([0,6].includes(day.getDay())?' weekend':'')+(!d.remaining?' unavailable':''));n.type='button';n.disabled=!d.remaining;n.setAttribute('aria-pressed',String(selected===d.date));n.append(el('span',day.toLocaleDateString('ru-RU',{weekday:'short'})),el('strong',day.getDate(),'day-number'),el('span',day.toLocaleDateString('ru-RU',{month:'short'})),el('small',d.remaining?'Свободно':'Занято','day-note'));n.onclick=()=>{selected=d.date;strip.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b===n)));updateSummary();};return n;}));strip.scrollLeft=scroll;updateSummary();}
document.querySelectorAll('[data-service]').forEach(n=>n.onclick=()=>{service=n.dataset.service;document.querySelectorAll('[data-service]').forEach(b=>b.setAttribute('aria-pressed',String(b===n)));updateSummary();});
document.querySelectorAll('[data-branch]').forEach(n=>n.onclick=()=>{if(branch===n.dataset.branch||submitting)return;branch=n.dataset.branch;selected=null;$('dayStrip').replaceChildren();document.querySelectorAll('[data-branch]').forEach(b=>b.setAttribute('aria-selected',String(b===n)));renderMasters();calendar().catch(e=>$('status').textContent=e.message);});
$('masterChoice').onchange=updateSummary;
$('adminBranch').onchange=()=>admin().catch(e=>alert(e.message));
function bind(id,fn,status='status'){ $(id).onsubmit=async e=>{e.preventDefault();const button=e.target.querySelector('button');button.disabled=true;try{await fn(Object.fromEntries(new FormData(e.target)));}catch(err){if($(status))$(status).textContent=err.message;alert(err.message);}finally{button.disabled=id==='bookingForm'&&!selected;}}; }
bind('bookingForm',async p=>{if(!selected||submitting)return;submitting=true;updateSummary();try{const b=await api('bookings',{...p,date:selected,service,branch,barber_id:$('masterChoice').value?Number($('masterChoice').value):null});$('status').textContent='Заявка № '+b.id+' отправлена';selected=null;$('bookingForm').reset();await calendar();}finally{submitting=false;updateSummary();}});
async function profile(){fill('myOrders',(await api('bookings')).map(b=>{const n=card(el('strong',fmt(b.date)+' · '+services[b.service]),el('p',statuses[b.status]),el('p',branchNames[b.branch]),el('small',masterName(b.branch,b.barber_id)));if(['new','confirmed'].includes(b.status))n.append(btn('Отменить',async()=>{if(confirm('Отменить запись?')){await api('bookings/'+b.id+'/cancel',{});await profile();}}));return n;}));}
async function chat(){fill('chat',(await api('chat')).map(m=>card(el('small',m.sender==='admin'?'Администратор':'Вы'),el('p',m.text))));}
bind('chatForm',async p=>{await api('chat',p);$('chatForm').reset();await chat();});
async function reviews(){fill('reviewList',(await api('reviews')).map(r=>card(el('strong','★ '+r.rating+'/5'),el('p',r.text))));}
bind('reviewForm',async p=>{await api('reviews',p);$('reviewForm').reset();alert('Отзыв отправлен на модерацию');await reviews();});
async function admin(){let data;try{data=await api('admin');}catch(e){$('adminLogin').hidden=false;$('adminPanel').hidden=true;return;} $('adminLogin').hidden=true;$('adminPanel').hidden=false;
fill('adminOrders',data.bookings.filter(b=>(filter==='all'||b.status===filter)&&($('adminBranch').value==='all'||b.branch===$('adminBranch').value)).map(b=>{const n=card(el('strong','№ '+b.id+' · '+fmt(b.date)),el('p',services[b.service]+' · '+statuses[b.status]),el('p',branchNames[b.branch]),el('small',masterName(b.branch,b.barber_id)),el('p',b.name),el('p',b.comment));const a=el('div',null,'action-row');for(const [target,label] of (b.status==='new'?[['confirmed','Подтвердить'],['rejected','Отклонить']]:b.status==='confirmed'?[['completed','Завершить'],['rejected','Отменить']]:[]))a.append(btn(label,async()=>{await api('admin/bookings/'+b.id,{status:target});await admin();}));n.append(a);return n;}));
const groups=new Map();for(const m of data.messages){if(!groups.has(m.owner))groups.set(m.owner,[]);groups.get(m.owner).push(m);}
fill('adminChat',[...groups].map(([owner,messages],i)=>{const n=card(el('strong','Диалог '+(i+1)),...messages.map(m=>el('p',(m.sender==='admin'?'Админ: ':'Клиент: ')+m.text)));const input=el('textarea');input.placeholder='Ответ';input.maxLength=1000;n.append(input,btn('Ответить',async()=>{await api('admin/reply',{owner,text:input.value});await admin();}));return n;}));
fill('adminReviews',data.reviews.map(r=>card(el('strong','★ '+r.rating+'/5'),el('p',r.text),btn(r.approved?'Скрыть':'Опубликовать',async()=>{await api('admin/reviews/'+r.id,{approved:!r.approved});await admin();}))));
}
bind('adminLogin',async p=>{await api('admin/login',p);$('adminLogin').reset();await admin();},'adminStatus');
bind('blockForm',async p=>{await api('admin/blocks',p);$('adminStatus').textContent='Календарь обновлён';await admin();},'adminStatus');
$('logout').onclick=async()=>{await api('admin/logout',{});await admin();};
document.querySelectorAll('[data-filter]').forEach(n=>n.onclick=()=>{filter=n.dataset.filter;admin().catch(e=>alert(e.message));});
async function page(id){document.querySelectorAll('main>section').forEach(n=>n.hidden=n.id!==id);document.querySelectorAll('.nav button').forEach(n=>n.setAttribute('aria-current',String(n.dataset.page===id)));window.scrollTo(0,0);await ({home:calendar,profile,support:chat,reviews,admin}[id]||(()=>{}))();}
document.querySelectorAll('[data-page]').forEach(n=>n.onclick=()=>page(n.dataset.page).catch(e=>alert(e.message)));
api('branches').then(data=>{branchData=data;renderMasters();return calendar();}).catch(e=>$('status').textContent=e.message);

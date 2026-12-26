'use strict';
const $ = id => document.getElementById(id);
const el = (tag, text, cls) => {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
const btn = (title, action, cls) => {
  const b = el('button', title, cls);
  b.type = 'button';
  b.onclick = () => Promise.resolve(action()).catch(warn);
  return b;
};
let token = sessionStorage.getItem('twiggy'), profile, busy = false, audio = false, timer;
let account = sessionStorage.getItem('member') === '1';
const streams = new Map();
const warn = e => {
  const target = $('modal').open ? $('error') : $('toast');
  target.textContent = e.message || String(e);
  clearTimeout(timer);
  timer = setTimeout(() => target.textContent = '', 5000);
};
async function request(path, data, method, signal) {
  const headers = {};
  if (token) headers.Authorization = 'Bearer ' + token;
  if (data) headers['Content-Type'] = 'application/json';
  const r = await fetch('/api/' + path, {
    headers, signal, method:method || (data ? 'POST':'GET'), body:JSON.stringify(data)
  });
  if (r.status === 401) {
    sessionStorage.removeItem('twiggy');
    sessionStorage.removeItem('member');
    window.location.reload();
    throw Error('Session expired');
  }
  if (!r.ok) throw Error((await r.json().catch(()=>({}))).detail || 'Request failed. Please retry.');
  return r;
}
const api = async (...params) => (await request(...params)).json();
async function events(response, consume) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = '';
  for (;;) {
    const {done,value} = await reader.read();
    if (done) return;
    buffer += value;
    const parts = buffer.split('\n\n');
    buffer = parts.pop();
    for (const part of parts) {
      const [type,line] = part.split('\n');
      if (line) consume(type.slice(7), JSON.parse(line.slice(6)));
    }
  }
}
function cartView(cart) {
  const count = cart.items.reduce((n,x)=>n+x.quantity,0);
  $('num').textContent = count;
  $('count').textContent = count+' item'+(count===1?'':'s');
  $('checkout').disabled = !count;
  $('cart').replaceChildren();
  if (!count) {
    $('cart').innerHTML = '<div class="empty"><svg viewBox="0 0 175 120" aria-hidden="true"><ellipse cx="87" cy="65" rx="58" ry="53" fill="#fff0d9" stroke="none"/><path d="M38 53h98q-4 42-49 44-42-1-49-44Z" fill="#fffaf1"/><path d="M40 61h94m-65 39h37M80 43c-13-10 10-13-1-26m15 26c-8-7 8-13 2-19M57 43l-17-23M64 43 51 16M144 17v18m-9-9h18M30 78v12m-6-6h12" stroke="#ee5732"/><path d="M73 71v4m28-4v4m-20 4q6 8 12 0"/></svg><h3>Your bowl is empty</h3><p>Pick a dish or ask Genie to find something you’ll love.</p></div>';
  } else {
    $('cart').append(el('h3',cart.restaurant,'line'));
    for (const d of cart.items) {
      const row=el('div','','line'), copy=el('div'), step=el('div','','step');
      copy.append(el('b',d.name),el('small','₹'+d.price+' each · '+d.veg_type));
      function edit(delta) {
        return async () => {
          if (busy) return;
          const changed = await api('tools/add_to_cart',{dish_id:d.id,mode:'set',quantity:d.quantity+delta});
          cartView(changed);
          clearActions();
        };
      }
      step.append(btn('−',edit(-1)),el('b',String(d.quantity)),btn('+',edit(1)));
      row.append(copy,step);
      $('cart').append(row);
    }
    $('cart').append(el('small','Estimated delivery · '+cart.eta_minutes+' minutes'));
  }
  const row=el('div','','row');
  row.append(el('b','Total'),el('b','₹'+cart.total));
  $('bill').replaceChildren(row,el('small','₹'+(cart.budget-cart.total)+' remaining in your budget'));
}
const refresh = async () => cartView(await api('tools/view_cart',{}));
function clearActions() {
  document.querySelectorAll('.actions, .choice').forEach(n=>n.remove());
}
function scrollDown() { $('scroll').scrollTop = $('scroll').scrollHeight; }
function line(text,cls) {
  const node = el('div',text,cls);
  $('messages').append(node);
  scrollDown();
  return node;
}
async function send(text, label) {
  if (busy || !text.trim()) return;
  if (!profile) return warn('Connecting to the kitchen. Please try again in a moment.');
  busy = true;
  $('submit').disabled=true;
  $('aside').classList.remove('open');
  $('intro').hidden=true;
  $('prompt').value='';
  clearActions();
  line(label || text,'me');
  const log=el('details'), summary=el('summary','Genie is checking…');
  log.append(summary);
  $('messages').append(log);
  const reply=line('','bubble');
  let calls=0;
  try {
    await events(await request('chat',{text}), (type,x)=>{
      if (type==='tool') {
        summary.textContent=++calls+' tool call'+(calls>1?'s':'')+' · View details';
        log.append(el('div',(x.ok?'✓ ':'× ')+x.name+' · '+x.ms+' ms '+JSON.stringify(x.args)));
      }
      if (type==='delta') reply.textContent+=x;
      if (type==='done') {
        if (!calls) log.remove();
        reply.textContent=x.text;
        if (audio && window.speechSynthesis) speechSynthesis.speak(new SpeechSynthesisUtterance(x.text));
        if (['preview','again'].includes(x.kind)) {
          const actions=el('div','','actions');
          actions.append(btn(x.kind==='again'?'Yes, confirm amount':'Yes, place order',()=>send('yes'),'red'),btn('No, keep cart',()=>send('no')));
          reply.append(actions);
        }
        for (const d of x.choices||[]) {
          const choice=btn(d.name+' · ₹'+d.price+'  +',()=>send('add '+d.id,'Add '+d.name),'choice');
          choice.append(el('small',d.restaurant+' · ★ '+d.rating+' · '+d.eta_minutes+' min · Spice '+d.spice_level+'/5'),
            el('small',d.veg_type+' · Listed allergens: '+(d.allergens.join(', ')||'none')));
          $('messages').append(choice);
        }
        if (x.order) track(x.order).catch(warn);
      }
      scrollDown();
    });
    await refresh();
  } catch(e) { warn(e); log.remove(); reply.textContent='Couldn’t finish this request. Check your cart and orders before retrying.'; }
  finally { busy=false; $('submit').disabled=false; scrollDown(); }
}
async function track(order) {
  const id=order.order_id;
  if(streams.has(id)) return;
  const control=new AbortController();
  streams.set(id,control);
  try {
    await events(await request('orders/'+id+'/events',undefined,'GET',control.signal),(_,x)=>{
      const text=id+' · '+x.status.replaceAll('_',' ');
      $('tracking').replaceChildren(el('b',text),el('small',x.restaurant+' · ₹'+x.total));
      if (['PLACED','ACCEPTED'].includes(x.status)) {
        $('tracking').append(btn('Cancel order',()=>send('cancel order '+id),'outline'));
      }
      if (x.status!=='PLACED') line(text,'status');
    });
  } finally { streams.delete(id); }
}
function dialog(title) {
  $('error').textContent='';
  $('content').replaceChildren(el('h2',title));
  if (!$('modal').open) $('modal').showModal();
  return $('content');
}
function editProfile() {
  const box=dialog('Delivery & preferences');
  const form=el('form');
  form.innerHTML='<label>Delivery city<select name="city"><option>Bengaluru</option><option>Mumbai</option><option>Delhi</option><option>Hyderabad</option><option>Chennai</option><option>Pune</option></select></label><label>Address<input name="address" required maxlength="180"></label><label>Diet<select name="diet"><option value="veg">Vegetarian</option><option value="jain">Jain</option><option value="eggetarian">Eggetarian</option><option value="nonveg">Non-vegetarian</option></select></label><label>Allergens, separated by commas<input name="allergens" placeholder="peanut, soy"></label><small>Peanut, tree_nut, egg, dairy, gluten, soy, shellfish. Check cross-contact with the kitchen.</small><label>Budget per order (₹)<input name="budget" required type="number" min="1" max="100000"></label><details><summary>Delivery coordinates for ETA</summary><label>Latitude<input type="number" step="any" name="lat"></label><label>Longitude<input type="number" step="any" name="lng"></label></details><small>Blank coordinates use the city centre. Saving clears your current cart and preview.</small><button class="red wide">Save preferences</button>';
  for (const [k,v] of Object.entries(profile)) form.elements.namedItem(k).value=v??'';
  form.elements.city.onchange=()=>{form.elements.lat.value=form.elements.lng.value='';};
  form.onsubmit=async e=>{
    e.preventDefault();
    const data=Object.fromEntries(new FormData(form));
    data.allergens=data.allergens.split(',').map(x=>x.trim()).filter(Boolean);
    for (const k of ['lat','lng','budget']) data[k]=data[k]?Number(data[k]):null;
    try {await api('profile',data,'PUT');window.location.reload();} catch(err){warn(err);}
  };
  box.append(form);
}
function setToken(t,member) {
  sessionStorage.setItem('twiggy',t);
  sessionStorage.setItem('member',member?'1':'0');
  token=t;
}
function auth(signup=false) {
  if (account) {
    const panel=dialog('Your account');
    panel.append(btn('Edit preferences',editProfile,'outline'),btn('Sign out',async()=>{
      await api('logout',{});sessionStorage.removeItem('twiggy');sessionStorage.removeItem('member');window.location.reload();
    },'red wide'));
    return;
  }
  const box=dialog(signup?'Create account':'Sign in');
  const form=el('form');
  form.innerHTML='<label>Email<input type="email" name="email" autocomplete="username" required></label><label>Password<input type="password" minlength="10" maxlength="128" name="password" placeholder="At least 10 characters" required></label><small>Guest orders stay separate. New accounts start with your current preferences.</small>';
  form.append(el('button',signup?'Create account':'Sign in','red wide'));
  form.onsubmit=async e=>{
    e.preventDefault();
    const data=Object.fromEntries(new FormData(form));
    if (signup) data.profile=profile;
    try {setToken((await api(signup?'signup':'login',data)).token,true);window.location.reload();}catch(err){warn(err);}
  };
  box.append(form,btn(signup?'Already registered? Sign in':'Create an account',()=>auth(!signup),'outline'));
}
$('composer').onsubmit=e=>{e.preventDefault();send($('prompt').value);};
$('account').onclick=()=>auth();
$('close').onclick=()=>$('modal').close();
$('prefs').onclick=$('location').onclick=editProfile;
$('mobileBag').onclick=()=>$('aside').classList.toggle('open');
$('closeBag').onclick=()=>$('aside').classList.remove('open');
$('home').onclick=()=>{$('intro').hidden=false;$('scroll').scrollTop=0;};
$('history').onclick=async()=>{
  const box=dialog('Recent orders');
  try {
    const list=await api('orders');
    if (!list.length) box.append(el('p','Your first order will appear here.'));
    list.forEach(x=>{
      const card=el('div','','bubble');
      card.append(el('b',x.restaurant+' · ₹'+x.total),el('small',x.items.map(d=>d.quantity+' × '+d.name).join(', ')),el('small',x.order_id+' · '+x.status));
      if (['PLACED','ACCEPTED'].includes(x.status)) card.append(btn('Cancel order',()=>{$('modal').close();send('cancel order '+x.order_id);},'outline'));
      box.append(card);
    });
  } catch(e) {warn(e);}
};
$('checkout').onclick=()=>send('Preview order');
document.querySelectorAll('[data-ask]').forEach(b=>b.onclick=()=>send(b.dataset.ask));
$('voice').onclick=()=>{
  const Speech=window.SpeechRecognition||window.webkitSpeechRecognition;
  if (!Speech) return warn('Voice input requires a browser with speech recognition.');
  const mic=new Speech();
  mic.lang='en-IN';
  mic.onstart=()=>$('voice').classList.add('active');
  mic.onresult=e=>{$('prompt').value=e.results[0][0].transcript;$('prompt').focus();};
  mic.onerror=()=>warn('Could not hear you. Check microphone access.');
  mic.onend=()=>$('voice').classList.remove('active');
  mic.start();
};
$('speak').onclick=()=>{
  if (!window.speechSynthesis) return warn('Speech playback unavailable.');
  audio=!audio;
  if (!audio) speechSynthesis.cancel();
  $('speak').textContent='Read aloud · '+(audio?'On':'Off');
};
async function init() {
  if (!token) setToken((await api('eval/token',{city:'Bengaluru',diet:'veg',allergens:[],budget:500})).token,false);
  profile=await api('profile');
  $('city').textContent=profile.city;
  $('location').title=profile.address;
  if (account) $('account').querySelector('span').textContent='Account';
  const cards=document.querySelectorAll('#picks button');
  const change=(index,caption,query)=>{
    cards[index].querySelector('b').textContent=caption;
    cards[index].dataset.ask=query;
  };
  if(profile.city==='Delhi') change(0,'Street food','Show street food');
  if(['Delhi','Pune','Bengaluru'].includes(profile.city)) change(1,'Rice dishes','Show rice');
  if(!['Delhi','Pune','Bengaluru'].includes(profile.city)) change(3,'Mild picks','Show mild food');
  $('profile').textContent=[{veg:'Vegetarian',nonveg:'Non-vegetarian',jain:'Jain',eggetarian:'Eggetarian'}[profile.diet], '₹'+profile.budget+' budget', ...profile.allergens.map(a=>'No '+a)].join(' · ');
  await refresh();
  for (const o of await api('orders')) if(!['CANCELLED','DELIVERED'].includes(o.status)) track(o).catch(warn);
}
const indicator=document.querySelector('.kicker');
indicator.lastChild.textContent=' CONNECTING TO GENIE…';
const slowStart=setTimeout(()=>{
  indicator.lastChild.textContent=' WAKING THE KITCHEN · UP TO 60 SECONDS';
},4000);
init().then(()=>{
  clearTimeout(slowStart);
  indicator.lastChild.textContent=' GENIE IS READY';
}).catch(e=>{
  clearTimeout(slowStart);
  indicator.lastChild.textContent=' CONNECTION FAILED · RELOAD TO RETRY';
  warn(e);
});

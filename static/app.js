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
const activity={
  search_restaurants:'Search nearby restaurants', get_menu:'Check the menu',
  add_to_cart:'Update your cart', view_cart:'Check your cart',
  preview_order:'Review price and delivery time', place_order:'Check approval and submit order',
  track_order:'Check delivery progress', cancel_order:'Cancel the order'
};
async function send(text, label) {
  if (busy || !text.trim()) return;
  if (!profile) return warn('Connecting to the kitchen. Please try again in a moment.');
  minimiseRoute();
  busy = true;
  $('submit').disabled=true;
  $('aside').classList.remove('open');
  $('intro').hidden=true;
  $('prompt').value='';
  clearActions();
  line(label || text,'me');
  if(/^(?:(?:please |can you )?(?:show (?:me )?(?:the |my )?)?(?:gps|live map|delivery map|rider location|tracking|track my order)|where(?: is|.s) (?:my |the )?(?:rider|order|food|delivery))\s*[?.!]*$/i.test(text.trim())) {
    text='track my order';
  }
  const log=el('details'), summary=el('summary','Genie is checking…');
  log.append(summary);
  $('messages').append(log);
  const reply=line('','bubble');
  let calls=0, openedRoute=false;
  try {
    await events(await request('chat',{text}), (type,x)=>{
      if (type==='tool') {
        calls++;
        summary.textContent='Genie activity · '+calls+(calls===1?' step':' steps');
        log.append(el('div',(x.ok?'✓ ':'! ')+(activity[x.name]||'Order check')+(x.ok?'':' · Could not complete')));
      }
      if (type==='delta') reply.textContent+=x;
      if (type==='done') {
        if (!calls) log.remove();
        reply.textContent=x.text;
        if (audio && window.speechSynthesis) speechSynthesis.speak(new SpeechSynthesisUtterance(x.text));
        if (['preview','again'].includes(x.kind)) {
          const actions=el('div','','actions');
          actions.append(btn(x.kind==='again'?'Yes, confirm amount':'Yes, place order',()=>send('yes'),'red'),btn('No, keep cart',()=>send('no')));
          for(const action of actions.children) action.disabled=true;
          reply.append(actions);
        }
        for (const d of x.choices||[]) {
          const count=d.quantity||1;
          const description=(count>1?count+' × ':'')+d.name;
          const choice=btn(description+' · ₹'+(count*d.price)+'  +',()=>send('add '+d.id,'Add '+description),'choice');
          choice.append(el('small',d.restaurant+' · ★ '+d.rating+' · '+d.eta_minutes+' min · Spice '+d.spice_level+'/5'),
            el('small',d.veg_type+' · Listed allergens: '+(d.allergens.join(', ')||'none')));
          $('messages').append(choice);
        }
        if (x.order) {
          openedRoute=x.order.status!=='CANCELLED';
          track(x.order,openedRoute,x.kind==='placed').catch(warn);
        }
      }
      if(!openedRoute) scrollDown();
    });
    await refresh();
  } catch(e) { warn(e); log.remove(); reply.textContent='Couldn’t finish this request. Check your cart and orders before retrying.'; }
  finally {
    busy=false;
    $('submit').disabled=false;
    reply.querySelectorAll('.actions button').forEach(button=>button.disabled=false);
    if(!openedRoute) scrollDown();
  }
}
const stages=['PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED'];
const finished = x => x.status==='CANCELLED' || x.status==='DELIVERED';
const phaseCopy=[
  ['Order placed','Waiting for the restaurant to confirm.'],
  ['Order accepted','Your rider is heading to the restaurant.'],
  ['Preparing your food','Your rider is waiting at the restaurant.'],
  ['On the way','Your rider has picked up your food.'],
  ['Delivered','Your order has arrived. Enjoy your meal!']
];

// Original schematic. No device location, address lookup or third-party map requests.
function routeMap() {
  const map=el('div','','route-map');
  map.innerHTML=`
    <svg viewBox="0 0 560 260" aria-hidden="true" xmlns="http://www.w3.org/2000/svg">
      <defs>
        <pattern id="blocks" width="86" height="65" patternUnits="userSpaceOnUse" x="28" y="16">
          <rect width="86" height="65" fill="#fffdf7"/>
          <rect x="3" y="3" width="80" height="59" rx="5" fill="#ece7dd"/>
          <path fill="#e3ddd1" d="M10 10h31v14H10zM10 30h17v25H10zM34 31h17v24H34zM58 12h17v43H58z"/>
        </pattern>
        <g id="tree"><circle cy="1" r="6" fill="#8cc38e"/><circle cx="-1" cy="-1" r="5" fill="#add6a2"/></g>
      </defs>
      <rect x="-800" y="-800" width="2160" height="1860" fill="url(#blocks)"/>
      <path d="M255 -20Q310 -280 200 -800M304 280Q255 480 380 1100" stroke="#aad9e9" stroke-width="33"/>
      <path d="M-800 185H0M560 85H1360M200 -800V0M200 260V1100M-500 -200L0 16M1000 520L417 270" stroke="#fff" stroke-width="12"/>
      <g fill="#cfe5be">
        <rect x="120" y="19" width="76" height="59" rx="6"/>
        <path d="M376 153h56v56h-56zM440 153h70v56h-70zM0 213h110v47H0z"/>
      </g>
      <g>
        <use href="#tree" x="138" y="36"/><use href="#tree" x="177" y="55"/><use href="#tree" x="163" y="61"/>
        <use href="#tree" x="390" y="168"/><use href="#tree" x="412" y="189"/><use href="#tree" x="487" y="190"/>
        <use href="#tree" x="468" y="175"/><use href="#tree" x="20" y="232"/><use href="#tree" x="36" y="241"/>
      </g>
      <path d="M255 -20C220 76 348 127 304 280" stroke="#cbe6d9" stroke-width="48"/>
      <path d="M255 -20C220 76 348 127 304 280" stroke="#aad9e9" stroke-width="33"/>
      <path stroke="#fff" stroke-width="12" d="M-5 185H570M-5 85H570M200 0V270M124 85V270M463 0V147M-5 140H286L435 -9M38 0V85H75V185M318 177L417 270M0 16H560"/>
      <path stroke="#f7ddaa" stroke-width="6" d="M-5 85H570M167 270L441 -4M200 0V270"/>
      <g stroke-width="7">
        <path class="pickup" d="M38 68V77Q38 85 46 85H65Q75 85 75 95V175Q75 185 85 185H124" stroke="#927e65" stroke-width="4" stroke-dasharray="4 8"/>
        <path class="journey" d="M124 185H188Q200 185 200 173V152Q200 140 212 140H280Q286 140 292 134L335 91Q341 85 347 85H463" stroke="#e83e23"/>
        <path class="covered" stroke="#277551"/>
      </g>
      <g fill="#30241e" font-size="16" font-weight="700" text-anchor="middle">
        <rect x="55" y="216" width="138" height="32" rx="16" fill="#fff"/>
        <text x="124" y="238">Restaurant</text>
        <rect x="417" y="20" width="92" height="32" rx="16" fill="#fff"/>
        <text x="463" y="42">Home</text>
      </g>
      <g stroke="white" stroke-width="3">
        <circle cx="124" cy="185" r="20" fill="#35271e"/>
        <path d="M116 176v6q0 4 4 4t4-4v-6m-4 0v18m11 0v-18q-5 6-3 10h3" stroke-width="2"/>
        <circle cx="463" cy="85" r="20" fill="#277551"/>
        <path d="M452 84l11-9 11 9m-18-2v11h14V82m-7 11v-6" stroke-width="2.5"/>
      </g>
      <g class="rider">
        <circle r="32" fill="#e83e23" opacity=".14"/>
        <circle r="24" fill="#fff" stroke="#e83e23" stroke-width="3"/>
        <g stroke="#342921" stroke-width="2">
          <circle cx="-10" cy="9" r="4" fill="#fff"/><circle cx="11" cy="9" r="4" fill="#fff"/>
          <path d="M-16 6Q-15 0-10 0H-3L0 7H5L8-2L14 6Z" fill="#ff5733"/>
          <rect x="-16" y="-8" width="8" height="8" rx="1" fill="#ffac33"/>
          <path d="M11 9L7-6H4M-4 0L-1-7L4-3H8M-4 0L2 1V6" stroke-width="3"/>
          <circle cx="0" cy="-12" r="4" fill="#ff6244"/>
          <path d="M0-13H6"/>
        </g>
      </g>
    </svg>`;
  // SVG fragment IDs are document-wide, including when two deliveries are active.
  const prefix='route-'+crypto.randomUUID()+'-';
  for (const node of map.querySelectorAll('[id]')) node.id=prefix+node.id;
  for (const node of map.querySelectorAll('use')) node.setAttribute('href','#'+prefix+'tree');
  map.querySelector('rect[fill^="url"]').setAttribute('fill','url(#'+prefix+'blocks)');
  return map;
}

function deliveryCard(order) {
  const card=el('article','','delivery'), top=el('div','','row');
  card.setAttribute('aria-label','Delivery tracker '+order.order_id);
  const title=el('div'), headline=el('h2'), detail=el('small'), eta=el('b','','eta');
  title.append(headline,detail);
  title.setAttribute('role','status');
  top.append(title,eta);
  const map=routeMap(), svg=map.querySelector('svg');
  svg.classList.add('schematic');
  const streets=streetMap(map,order,svg.querySelector('.rider'));
  const back=btn('←  Genie chat',()=>minimiseRoute(true),'back-chat');
  const expand=btn('Open live map  ↗',()=>showRoute(state),'open-map');
  const tick=el('div','','order-tick');
  tick.innerHTML='<svg viewBox="0 0 32 32" aria-hidden="true"><path d="M6 16l7 7L26 9"/></svg>';
  top.prepend(tick);
  top.classList.add('trip-status');
  map.append(back,expand);

  const rider=map.querySelector('.rider'), pickup=map.querySelector('.pickup');
  const journey=map.querySelector('.journey'), covered=map.querySelector('.covered');
  covered.setAttribute('d',journey.getAttribute('d'));
  const zoom=btn('Follow rider',()=>{
    follow=!follow;
    zoom.textContent=follow?'Full route':'Follow rider';
    zoom.setAttribute('aria-pressed',String(follow));
    draw();
  },'follow');
  map.append(zoom,el('span','Simulated route','simulated'));
  const steps=el('ol','','milestones');
  for(const name of ['Placed','Accepted','Preparing','On the way','Delivered']) steps.append(el('li',name));
  const info=el('div','','destination'), bottom=el('div','','row');
  info.append(el('b',order.restaurant+' → '+order.address),el('small',order.order_id+' · ₹'+order.total));
  const cancel=btn('Cancel delivery',()=>send('cancel order '+order.order_id),'outline');
  bottom.append(info,cancel);
  const offline=el('small','','reconnect');
  const sheet=el('section','','trip-sheet');
  const banner=el('div','Order placed!','order-burst');
  banner.setAttribute('aria-hidden','true');
  sheet.append(top,steps,bottom,offline);
  card.append(map,sheet,banner);
  const shortcut=btn('',()=>showRoute(state),'route-link');
  const summary=el('div','','route-summary');
  const cancelSide=btn('Cancel order',()=>send('cancel order '+order.order_id),'outline');
  summary.append(shortcut,cancelSide);
  const slot=el('div','','track-slot');
  slot.append(card);
  const state={card,slot,summary,order,update,sync,offline,draw};
  let stage, follow=false, interval, clockOffset=0, stepSeconds=30;
  function sync(response) {
    const epoch=Date.parse(response.headers.get('date'));
    if (Number.isFinite(epoch)) clockOffset=epoch-Date.now();
    stepSeconds=Number(response.headers.get('x-twiggy-step-seconds'))||30;
    offline.textContent='';
    draw();
  }
  function update(x) {
    state.order=x;
    card.dataset.phase=x.status;
    if(x.status==='CANCELLED' && selectedTrip===state) minimiseRoute(true);
    stage=stages.indexOf(x.status);
    const [text,sub]=phaseCopy[stage]||['Order cancelled','This delivery has been stopped.'];
    headline.textContent=text;
    detail.textContent=sub;
    shortcut.textContent=text+' · '+x.restaurant+' →';
    cancel.hidden=cancelSide.hidden=stage<0||stage>=2;
    map.hidden=steps.hidden=stage<0;
    eta.hidden=stage<0;

    if (stage===4) follow=false;
    [...steps.children].forEach((item,i)=>{
      item.classList.toggle('reached',i<=stage);
      if(i===stage) item.setAttribute('aria-current','step');
      else item.removeAttribute('aria-current');
    });
    refreshTripLink();
    clearInterval(interval);
    if (!finished(x)) {
      interval=setInterval(draw,matchMedia('(prefers-reduced-motion: reduce)').matches?2000:80);
    } else {
      offline.textContent='';
      summary.remove();
    }
    draw();
  }
  function draw() {
    if(stage<0) return;
    // Only interpolate within the server-confirmed stage. Never infer delivery locally.
    const elapsed=((Date.now()+clockOffset)/1000-order.placed_at)/stepSeconds;
    const fraction=Math.max(0,Math.min(.995,elapsed-stage));
    const minutes=Math.max(1,Math.ceil(order.eta_minutes*(1-(stage+fraction)/4)));
    const label=stage===4?'Arrived':'~'+minutes+' min';
    if(eta.textContent!==label) eta.textContent=label;
    const approach=stage<2;
    const path=approach?pickup:journey;
    // Animate the pickup leg from placement, pause at the kitchen, then deliver.
    const progress=[fraction*.38,.38+.62*fraction,0,fraction,1][stage];
    streets.update(stage,progress,follow);
    const point=path.getPointAtLength(path.getTotalLength()*progress);
    pickup.setAttribute('visibility',approach?'visible':'hidden');
    rider.setAttribute('visibility',stage===4?'hidden':'visible');
    rider.setAttribute('transform','translate('+point.x+' '+point.y+')');
    covered.setAttribute('stroke-dasharray',journey.getTotalLength()*progress+' 1000');
    covered.setAttribute('visibility',stage>=3?'visible':'hidden');
    zoom.hidden=stage===4;
    const x=Math.min(280,Math.max(0,point.x-140)), y=Math.min(130,Math.max(0,point.y-65));
    svg.setAttribute('viewBox',follow?[x,y,280,130].join(' '):'0 0 560 260');
  }
  return state;
}
let selectedTrip=null;
function refreshTripLink() {
  const active=[...streams.values()].filter(s=>!finished(s.order)).sort((a,b)=>b.order.placed_at-a.order.placed_at)[0];
  const link=$('tripLink');
  link.hidden=!!selectedTrip||!active;
  if(active) {
    link.textContent='●  '+phaseCopy[stages.indexOf(active.order.status)][0]+'  ·  Track on map  →';
    link.onclick=()=>showRoute(active);
  }
}
function minimiseRoute(reveal=false) {
  if(!selectedTrip) return;
  const state=selectedTrip;
  selectedTrip=null;
  state.slot.append(state.card);
  $('trip').hidden=true;
  $('scroll').hidden=false;
  state.card.classList.remove('celebrate');
  refreshTripLink();
  if(reveal) state.card.scrollIntoView({block:'center'});
}
function showRoute(state,celebrate=false) {
  minimiseRoute();
  $('aside').classList.remove('open');
  $('intro').hidden=true;
  if(state.order.status==='CANCELLED') {
    state.card.scrollIntoView({block:'center'});
    return;
  }
  selectedTrip=state;
  $('prompt').blur();
  $('scroll').hidden=true;
  $('trip').hidden=false;
  $('trip').replaceChildren(state.card);
  state.card.classList.toggle('celebrate',celebrate);
  $('trip').scrollTop=0;
  refreshTripLink();
  state.draw();
}
async function track(order,focus=true,celebrate=false) {
  const id=order.order_id;
  let state=streams.get(id);
  if(!state) {
    state=deliveryCard(order);
    streams.set(id,state);
    $('messages').append(state.slot);
    if(!finished(order)) $('tracking').prepend(state.summary);
  }
  // A history dialog can hold an older snapshot than the open stream.
  if(order.status==='CANCELLED'||(!finished(state.order)&&
      stages.indexOf(order.status)>=stages.indexOf(state.order.status))||state.order===order) {
    state.update(order);
  }
  if(focus) showRoute(state,celebrate);
  if(finished(state.order)) {
    state.control?.abort();
    return;
  }
  if(state.control) return;
  const control=state.control=new AbortController();
  let delay=1000;
  while(!finished(state.order)) {
    try {
      const response=await request('orders/'+id+'/events',undefined,'GET',control.signal);
      state.sync(response);
      await events(response,(_,x)=>{
        if(x.order_id===id && !finished(state.order)) state.update(x);
        delay=1000;
      });
    } catch(e) {
      if(control.signal.aborted) return;
    }
    if(!finished(state.order)) {
      state.offline.textContent='Reconnecting to delivery updates…';
      await new Promise(resolve=>setTimeout(resolve,delay));
      delay=Math.min(delay*2,15000);
    }
  }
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
$('home').onclick=()=>{minimiseRoute();$('intro').hidden=false;$('scroll').scrollTop=0;};
$('history').onclick=async()=>{
  const box=dialog('Recent orders');
  try {
    const list=await api('orders');
    if (!list.length) box.append(el('p','Your first order will appear here.'));
    list.forEach(x=>{
      const card=el('div','','bubble');
      card.append(el('b',x.restaurant+' · ₹'+x.total),el('small',x.items.map(d=>d.quantity+' × '+d.name).join(', ')),el('small',x.order_id+' · '+x.status));
      if (['PLACED','ACCEPTED'].includes(x.status)) card.append(btn('Cancel order',()=>{$('modal').close();send('cancel order '+x.order_id);},'outline'));
      card.append(btn('View delivery',()=>{
        $('modal').close();
        return track(x);
      },'outline'));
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
  $('aside').prepend($('tracking'));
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
  const active=(await api('orders')).filter(x=>!finished(x));
  for(const o of active.reverse()) track(o,false).catch(warn);
  if(active.length) showRoute(streams.get(active.at(-1).order_id));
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

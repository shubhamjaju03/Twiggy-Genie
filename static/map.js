'use strict';
// Use only the public demo restaurant and its city centre. Never forward a user's
// address, delivery coordinates, order ID or Twiggy credentials to a map provider.
let locationIndex;
let nextRoutingRequest=0;
const tileHost='https://tile.openstreetmap.org';
const routeHost='https://routing.openstreetmap.de/routed-car/route/v1/driving/';
function project([lat,lon]) {
  return [(lon+180)/360,(1-Math.asinh(Math.tan(lat*Math.PI/180))/Math.PI)/2];
}
async function roadPoints(id,start,end) {
  const key='demo-road-v1-'+id;
  const saved=sessionStorage.getItem(key);
  if(saved) return JSON.parse(saved);
  if(Date.now()<nextRoutingRequest) return null;
  nextRoutingRequest=Date.now()+1100;
  const coords=[start,end].map(([lat,lng])=>lng+','+lat).join(';');
  const response=await fetch(routeHost+coords+'?overview=simplified&geometries=geojson',{
    credentials:'omit',referrerPolicy:'origin',signal:AbortSignal.timeout(4500)
  });
  if(!response.ok) return null;
  const road=(await response.json()).routes?.[0]?.geometry?.coordinates;
  if(!road||road.length<2||road.length>2500) return null;
  const points=road.map(([lng,lat])=>project([lat,lng]));
  if(points.some(p=>p.some(n=>!Number.isFinite(n)))) return null;
  sessionStorage.setItem(key,JSON.stringify(points));
  return points;
}

function streetMap(map,order,scooter) {
  const frame=el('div','','streets');
  frame.hidden=true;
  const tiles=el('div','','map-tiles');
  const credit=el('div','','map-credit');
  credit.innerHTML='<a target="_blank" rel="noopener" href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a> · <a target="_blank" rel="noopener" href="https://www.openstreetmap.org/fixthemap">Fix map</a>';
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('aria-hidden','true');
  svg.innerHTML=`
    <path class="approach" fill="none" stroke="#594735" stroke-width="3" stroke-dasharray="4 6"/>
    <path class="casing" fill="none" stroke="#fff" stroke-width="10"/>
    <path class="road" fill="none" stroke="#de3a22" stroke-width="6"/>
    <path class="travelled" fill="none" stroke="#238150" stroke-width="6"/>
    <g class="kitchen-pin">
      <circle cy="-17" r="20" fill="#35271e" stroke="#fff" stroke-width="3"/>
      <path d="M-8-26v6q0 4 4 4t4-4v-6m-4 0v18m11 0v-18q-5 6-3 10h3" stroke="white" stroke-width="2"/>
    </g>
    <g class="home-pin">
      <circle r="26" fill="#19754b" opacity=".17"/>
      <circle r="18" fill="#19754b" stroke="white" stroke-width="3"/>
      <path d="M-10-1L0-10 10-1M-7-3V8H7V-3M0 8V1" stroke="white" stroke-width="2.5"/>
    </g>`;
  const rider=scooter.cloneNode(true);
  svg.append(rider);
  frame.append(tiles,svg,credit);
  map.append(frame);
  const part=name=>svg.querySelector('.'+name);
  const road=part('road'),approach=part('approach'),travelled=part('travelled');
  const restaurant=part('kitchen-pin'),home=part('home-pin');
  const translate=(node,x,y)=>node.setAttribute('transform','translate('+x+' '+y+')');
  let points,stage=-1,progress=0,follow=false,width=0,height=0,ready=false;
  let pathLength,pickupLength,revision=0;
  const observer=new ResizeObserver(()=>layout());
  observer.observe(map);
  let loading=false;
  async function load() {
    loading=true;
    try {
      locationIndex??=fetch('/static/locations.json').then(r=>r.json());
      const index=await locationIndex;
      const id=order.items[0].restaurant_id;
      const [city,lat,lon]=index.restaurants[id];
      const start=[lat,lon],end=index.centres[city];
      const a=project(start),b=project(end);
      // Keep an approximate route when the demo routing service is unavailable.
      points=[a,[a[0]+.36*(b[0]-a[0]),a[1]+.15*(b[1]-a[1])],
        [a[0]+.65*(b[0]-a[0]),a[1]+.8*(b[1]-a[1])],b];
      layout(true);
      const path=await roadPoints(id,start,end).catch(()=>null);
      if(path && stage>=0) {
        points=path;
        credit.prepend('OSRM · ');
        layout(true);
      }
    } catch {
      // The inline illustrated map remains fully functional when offline.
      frame.hidden=true;
    }
  }
  function layout(force=false) {
    const w=map.clientWidth,h=map.clientHeight;
    if(!w||!h||stage<0) return;
    if(!loading) {load();return;}
    if(!points||(!force&&w===width&&h===height)) return;
    width=w;height=h;
    const revisionAtStart=++revision;
    const xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);
    const x0=Math.min(...xs),x1=Math.max(...xs),y0=Math.min(...ys),y1=Math.max(...ys);
    const scale=Math.min(Math.max(80,w-134)/(x1-x0||1e-8),Math.max(64,h-142)/(y1-y0||1e-8));
    const z=Math.min(17,Math.max(7,Math.round(Math.log2(scale/256))));
    const unit=256*2**z;
    const left=(x0+x1)*unit/2-w/2,top=(y0+y1)*unit/2-h/2-5;
    const pixel=([x,y])=>[x*unit-left,y*unit-top];
    const path=points.map(pixel);
    const [x,y]=path[0],[ex,ey]=path.at(-1);
    const px=x+(x<w/2?1:-1)*Math.min(88,w*.22);
    const py=y+(y<h/2?1:-1)*Math.min(86,h*.3);
    approach.setAttribute('d','M'+px+' '+py+'V'+y+'H'+x);
    const d='M'+path.map(p=>p.join(' ')).join('L');
    for(const node of [road,travelled,part('casing')]) node.setAttribute('d',d);
    translate(restaurant,x,y);
    translate(home,ex,ey);
    pathLength=road.getTotalLength();
    pickupLength=approach.getTotalLength();
    const fresh=[];
    for(let tx=Math.floor(left/256);tx*256<left+w;tx++) {
      for(let ty=Math.floor(top/256);ty*256<top+h;ty++) {
        const img=new Image(256,256);
        img.alt='';
        img.referrerPolicy='origin';
        img.src=tileHost+'/'+z+'/'+tx+'/'+ty+'.png';
        img.style.left=Math.round(tx*256-left)+'px';
        img.style.top=Math.round(ty*256-top)+'px';
        fresh.push(img);
      }
    }
    ready=false;
    frame.hidden=true;
    Promise.all(fresh.map(img=>img.decode())).then(()=>{
      if(revisionAtStart!==revision||stage<0) return;
      tiles.replaceChildren(...fresh);
      ready=true;
      frame.hidden=false;
      paint();
    }).catch(()=>{}); // Tile failure leaves the illustrated map visible.
  }
  function paint() {
    if(!ready||stage<0) return;
    const pickup=stage<2;
    const point=pickup?approach.getPointAtLength(progress*pickupLength):road.getPointAtLength(progress*pathLength);
    approach.setAttribute('visibility',pickup?'visible':'hidden');
    rider.setAttribute('visibility',stage===4?'hidden':'visible');
    rider.setAttribute('transform','translate('+point.x+' '+point.y+') scale(.86)');
    travelled.setAttribute('stroke-dasharray',(stage>=3?pathLength*progress:0)+' '+(pathLength+1));
    travelled.setAttribute('visibility',stage>=3?'visible':'hidden');
    const zoom=follow?1.65:1;
    const dx=Math.max(0,Math.min(width*(zoom-1),point.x*zoom-width/2));
    const dy=Math.max(0,Math.min(height*(zoom-1),point.y*zoom-height/2));
    const transform='translate('+-dx+'px,'+-dy+'px) scale('+zoom+')';
    tiles.style.transform=svg.style.transform=transform;
  }
  return {update(nextStage,nextProgress,nextFollow) {
    stage=nextStage;
    progress=nextProgress;
    follow=nextFollow;
    paint();
  }};
}

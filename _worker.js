// Production boundary. Only this Worker has access to the D1 binding.
const ENGINE = 'https://twiggy-genie-s9m3.onrender.com/engine';
const versions = ['2025-11-25','2025-06-18','2025-03-26'];
const privateHeaders = {'cache-control':'private, no-store','x-content-type-options':'nosniff'};
const json = (data,status=200) => Response.json(data,{status,headers:privateHeaders});
const fail = (detail,status=400) => json({detail},status);
const now = () => Date.now()/1000;
const id = () => crypto.randomUUID();
const enc = new TextEncoder();
const wait = ms => new Promise(resolve=>setTimeout(resolve,ms));
const blank = profile => ({profile,cart:{},preview:null,chat:{}});
let schemaReady = false;

async function setup(db) {
  if (schemaReady) return;
  await db.batch([
    'CREATE TABLE IF NOT EXISTS accounts (uid TEXT PRIMARY KEY,email TEXT UNIQUE,verifier TEXT,state TEXT NOT NULL,revision TEXT NOT NULL,created REAL NOT NULL)',
    'CREATE TABLE IF NOT EXISTS sessions (digest TEXT PRIMARY KEY,uid TEXT NOT NULL REFERENCES accounts(uid) ON DELETE CASCADE,expires REAL NOT NULL)',
    'CREATE INDEX IF NOT EXISTS expiry ON sessions(expires)',
    'CREATE INDEX IF NOT EXISTS account_sessions ON sessions(uid)',
    'CREATE TABLE IF NOT EXISTS orders (uid TEXT NOT NULL REFERENCES accounts(uid) ON DELETE CASCADE,id TEXT NOT NULL,snapshot TEXT NOT NULL,placed REAL NOT NULL,cancelled INTEGER NOT NULL,PRIMARY KEY(uid,id))',
    'CREATE INDEX IF NOT EXISTS history ON orders(uid,placed DESC)',
    'CREATE TABLE IF NOT EXISTS limits (scope TEXT PRIMARY KEY,uses INTEGER NOT NULL,expires INTEGER NOT NULL)',
    'CREATE INDEX IF NOT EXISTS buckets ON limits(expires)'
  ].map(sql=>db.prepare(sql)));
  schemaReady = true;
}

async function digest(str) {
  const bytes = new Uint8Array(await crypto.subtle.digest('SHA-256',enc.encode(str)));
  return Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('');
}

async function limited(db,request,group,max) {
  const bucket = Math.floor(now()/60);
  const key = await digest([group,bucket,request.headers.get('cf-connecting-ip')].join(':'));
  const usage = await db.prepare(
    'INSERT INTO limits VALUES(?,1,?) ON CONFLICT(scope) DO UPDATE SET uses=uses+1 RETURNING uses'
  ).bind(key,bucket+2).first();
  return usage.uses>max;
}

async function compute(input) {
  const r=await fetch(ENGINE,{method:'POST',redirect:'error',headers:{'content-type':'application/json'},
    body:JSON.stringify(input),signal:AbortSignal.timeout(90000)});
  if (!r.ok) {
    const detail=await r.json().catch(()=>null);
    throw fail(typeof detail?.detail==='string'?detail.detail:'The kitchen is unavailable. Please retry.',r.status);
  }
  return r.json();
}

async function authenticate(db,path,body) {
  const guest=path==='/api/eval/token';
  const email=guest?null:String(body.email||'').toLowerCase();
  // Database lookup and unique constraint use the same canonical key.
  const existing=guest?null:await db.prepare('SELECT uid,verifier FROM accounts WHERE email=?').bind(email).first();
  if (existing && path==='/api/signup') return fail('That email is already registered.',409);
  const result=await compute({path,body,verifier:existing?.verifier||null});
  if (path==='/api/login' && (!existing || !result.ok)) return fail('Invalid email or password.',401);
  const uid=existing?.uid || id();
  const token=id()+id();
  const create=[];
  if (!existing) create.push(db.prepare('INSERT INTO accounts VALUES(?,?,?,?,?,?)')
    .bind(uid,email,result.verifier||null,JSON.stringify(blank(result.profile)),id(),now()));
  create.push(db.prepare('INSERT INTO sessions VALUES(?,?,?)').bind(await digest(token),uid,now()+86400));
  await db.batch(create);
  return json({token});
}

const stages=['PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED'];
function order(row) {
  const stage=Math.max(0,Math.min(4,Math.floor((now()-row.placed)/30)));
  return {...JSON.parse(row.snapshot),order_id:row.id,placed_at:row.placed,
    status:row.cancelled?'CANCELLED':stages[stage]};
}

function stream(fn) {
  const body=new ReadableStream({
    async start(controller) {
      const emit=(event,value)=>controller.enqueue(enc.encode('event: '+event+'\ndata: '+JSON.stringify(value)+'\n\n'));
      try { await fn(emit); controller.close(); } catch { controller.error(new Error('Stream closed')); }
    }
  });
  return new Response(body,{headers:{...privateHeaders,'content-type':'text/event-stream; charset=utf-8'}});
}

// D1 batches are atomic. Each order write is conditional on the same unique
// revision winning the compare-and-swap. A losing checkout can never insert.
async function save(db,account,tokenHash,next,changes) {
  if (!next && !changes.length) return;
  const revision=id();
  const batch=[db.prepare(
    'UPDATE accounts SET state=?,revision=? WHERE uid=? AND revision=? AND EXISTS (SELECT 1 FROM sessions WHERE digest=? AND uid=? AND expires>?)'
  ).bind(next?JSON.stringify(next):account.state,revision,account.uid,account.revision,tokenHash,account.uid,now())];
  for (const item of changes) {
    if (item.cancelled) {
      batch.push(db.prepare('UPDATE orders SET cancelled=1 WHERE uid=? AND id=? AND EXISTS (SELECT 1 FROM accounts WHERE uid=? AND revision=?)')
        .bind(account.uid,item.id,account.uid,revision));
    } else {
      batch.push(db.prepare('INSERT INTO orders(uid,id,snapshot,placed,cancelled) SELECT uid,?,?,?,0 FROM accounts WHERE uid=? AND revision=?')
        .bind(item.id,item.snapshot,item.placed,account.uid,revision));
    }
  }
  const [outcome]=await db.batch(batch);
  if (outcome.meta.changes!==1) throw fail('Your session or cart changed. Refresh and review before retrying.',409);
}

async function route(request,env,ctx) {
  const url = new URL(request.url);
  const path=url.pathname;
  if (path!=='/mcp' && path!=='/health' && !path.startsWith('/api/')) {
    const result=await env.ASSETS.fetch(request);
    const response=new Response(result.body,result);
    response.headers.set('X-Content-Type-Options','nosniff');
    response.headers.set('Referrer-Policy','strict-origin-when-cross-origin');
    response.headers.set('Content-Security-Policy',"default-src 'self'; img-src 'self' https://tile.openstreetmap.org; connect-src 'self' https://routing.openstreetmap.de; frame-ancestors 'none'; base-uri 'none'; object-src 'none'");
    return response;
  }
  const from=request.headers.get('origin');
  if (from && from!==url.origin) return fail('Origin rejected',403);
  const method=request.method;
  if (path==='/mcp' && method!=='POST') return new Response(null,{status:405,headers:{Allow:'POST'}});
  if (path==='/mcp' && !versions.includes(request.headers.get('mcp-protocol-version')||versions[0]))
    return fail('Unsupported MCP version');
  const db=env.TWIGGY_DB;
  if (!db) return fail('Storage unavailable',503);
  await setup(db);
  if (path==='/health') {
    await db.prepare('SELECT 1').first();
    const r=await fetch(new URL('/health',ENGINE),{redirect:'error',signal:AbortSignal.timeout(90000)});
    return json({ok:r.ok,storage:'D1'},r.ok?200:503);
  }
  let body={};
  if (method==='POST'||method==='PUT') {
    if (Number(request.headers.get('content-length'))>64000) return fail('Payload too large',413);
    const raw=await request.text();
    if (raw.length>64000) return fail('Payload too large',413);
    try { body=JSON.parse(raw||'{}'); } catch { return fail('Invalid JSON'); }
    if (!body||typeof body!=='object'||Array.isArray(body)) return fail('Expected a JSON object');
  }
  if (['/api/eval/token','/api/signup','/api/login'].includes(path) && method==='POST') {
    const guest=path==='/api/eval/token';
    if (await limited(db,request,guest?'guest':'auth',guest?180:15)) return fail('Too many requests',429);
    if (Math.random()<0.05) ctx.waitUntil(db.batch([
      db.prepare('DELETE FROM sessions WHERE expires<=?').bind(now()),
      db.prepare('DELETE FROM limits WHERE expires<?').bind(Math.floor(now()/60)),
      db.prepare('DELETE FROM accounts WHERE email IS NULL AND created<? AND NOT EXISTS (SELECT 1 FROM sessions WHERE sessions.uid=accounts.uid)').bind(now()-172800)
    ]));
    return authenticate(db,path,body);
  }
  const bearer=/^Bearer (.+)$/i.exec(request.headers.get('authorization')||'');
  const hash=bearer?await digest(bearer[1]):'';
  const a=hash && await db.prepare('SELECT a.uid,a.state,a.revision FROM accounts a JOIN sessions s ON a.uid=s.uid WHERE s.digest=? AND s.expires>?').bind(hash,now()).first();
  if (!a) return new Response('{"detail":"Sign in again."}',{status:401,headers:{...privateHeaders,'www-authenticate':'Bearer','content-type':'application/json'}});
  const state=JSON.parse(a.state);
  if (path==='/api/logout' && method==='POST') {
    await db.prepare('DELETE FROM sessions WHERE digest=?').bind(hash).run();
    return json({ok:true});
  }
  if (path==='/api/profile') {
    if (method==='GET') return json(state.profile);
    if (method!=='PUT') return fail('Method not allowed',405);
    const {profile}=await compute({path,body});
    await save(db,a,hash,blank(profile),[]);
    return json(profile);
  }
  if (path==='/api/orders' && method==='GET') {
    const rows=await db.prepare('SELECT * FROM orders WHERE uid=? ORDER BY placed DESC LIMIT 20').bind(a.uid).all();
    return json(rows.results.map(order));
  }
  const byId=oid=>db.prepare('SELECT * FROM orders WHERE uid=? AND id=?').bind(a.uid,oid).first();
  const track=/^\/api\/orders\/(TG-[A-F0-9]{12})\/events$/.exec(path);
  if (method==='GET' && track) {
    let row=await byId(track[1]);
    if (!row) return fail('Order not found',404);
    return stream(async emit=>{
      let last='';
      while (row && !request.signal.aborted) {
        const current=order(row);
        if (current.status!==last) emit('order',current);
        last=current.status;
        if (['CANCELLED','DELIVERED'].includes(last)) break;
        await wait(4000);
        row=await byId(track[1]);
      }
    });
  }
  if (method!=='POST'||!(path==='/mcp'||path==='/api/chat'||path.startsWith('/api/tools/')))
    return fail('Unknown operation',404);
  if (await limited(db,request,'tools',600)) return fail('Too many requests',429);
  const orders=[];
  if (path==='/api/chat') {
    const recent=await db.prepare('SELECT * FROM orders WHERE uid=? AND cancelled=0 ORDER BY placed DESC LIMIT 1').bind(a.uid).first();
    if (recent) orders.push(recent);
  }
  const oid=path==='/api/chat'?String(body.text||'').match(/TG-[A-F0-9]{12}/i)?.[0]?.toUpperCase():
    path==='/mcp'?body.params?.arguments?.order_id:body.order_id;
  if (typeof oid==='string' && oid!==orders[0]?.id) {
    const target=await byId(oid);
    if (target) orders.push(target);
  }
  const result=await compute({path,body,state,orders});
  await save(db,a,hash,result.state,result.changes);
  const data=result.payload;
  if (path==='/api/chat') return stream(async emit=>{
    data.calls=data.calls.map(({name,ok})=>({name,ok}));
    for (const record of data.calls) emit('tool',record);
    for (const word of data.text.split(' ')) {emit('delta',word+' ');await wait(17);}
    emit('done',data);
  });
  return data===null?new Response(null,{status:202}):json(data);
}

export default {
  async fetch(request,env,ctx) {
    try {return await route(request,env,ctx);}
    catch (e) {
      if (e instanceof Response) return e;
      return fail('The service is temporarily unavailable. Check orders before retrying.',503);
    }
  }
};

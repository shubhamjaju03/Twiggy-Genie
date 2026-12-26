// Run "node edge_test.mjs" with Node 22.13+ and the Python runtime installed.
// Real SQLite statements with a small adapter for the D1 API and in-process ASGI requests.
import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import worker from './_worker.js';

const db = new DatabaseSync(':memory:');
class Statement {
  constructor(sql,args=[]) {this.sql=sql;this.args=args;}
  bind(...values) {return new Statement(this.sql,values);}
  first() {return db.prepare(this.sql).get(...this.args)||null;}
  all() {return {results:db.prepare(this.sql).all(...this.args)};}
  run() {return {meta:db.prepare(this.sql).run(...this.args)};}
}
const env = {TWIGGY_DB:{
  prepare:sql=>new Statement(sql),
  batch:list=>{
    db.exec('BEGIN');
    try {
      const result=list.map(s=>s.run());
      db.exec('COMMIT');
      return result;
    } catch(e) {db.exec('ROLLBACK');throw e;}
  }
}};
const python=String.raw`
import sys,json
from main import app
from fastapi.testclient import TestClient
client=TestClient(app)
for line in sys.stdin:
    response=client.post("/engine",json=json.loads(line))
    print(json.dumps([response.status_code,response.json()]),flush=True)
`;
let processRef;
function start(){
  const child=spawn(process.env.PYTHON||'python',['-u','-c',python],{stdio:['pipe','pipe','inherit']});
  processRef=child;
  const queue=[];
  createInterface({input:child.stdout}).on('line',line=>queue.shift()(JSON.parse(line)));
  child.on('exit',()=>{for (const resolve of queue) resolve([500,{}]);});
  globalThis.fetch=async(url,init)=>{
    assert.equal(new URL(url).pathname,'/engine');
    const [status,body]=await new Promise(resolve=>{
      queue.push(resolve);
      child.stdin.write(init.body+'\n');
    });
    return Response.json(body,{status});
  };
}

async function send(path,body,token) {
  const req=new Request('https://example.invalid'+path,{
    method:body?'POST':'GET',body:body?JSON.stringify(body):null,
    headers:token?{authorization:'Bearer '+token}:{}
  });
  const result=await worker.fetch(req,env,{waitUntil:()=>{}});
  const text=await result.text();
  assert(!text.includes('verifier')&&!text.includes('revision'));
  if(result.status>=500) throw Error('Failed '+path+' '+text);
  return {status:result.status,data:text.startsWith('event:')?
    JSON.parse(text.split('event: done\ndata: ').at(-1)):JSON.parse(text)};
}
start();
try {
  const creds={email:crypto.randomUUID()+'@example.invalid',password:crypto.randomUUID()};
  const signup=await send('/api/signup',{...creds,profile:{allergens:['peanut'],budget:3000}});
  assert.equal(signup.status,200);
  const a=signup.data.token;
  const b=(await send('/api/eval/token',{})).data.token;
  const turn=await send('/api/chat',{text:'order spicy veg under 300 in 30 minutes'},a);
  assert.equal(turn.data.kind,'preview');
  assert(!turn.data.cart.confirmation_id);
  assert.equal((await send('/api/tools/view_cart',{},b)).data.total,0);
  processRef.stdin.end();
  start();
  const login=await send('/api/login',creds);
  assert.equal(login.status,200);
  const fresh=login.data.token;
  assert.equal((await send('/api/tools/view_cart',{},fresh)).data.total,272);
  const key=(await send('/api/tools/preview_order',{},fresh)).data.confirmation_id;
  const place=t=>send('/api/tools/place_order',{confirmation_id:key},t);
  assert.equal((await place(b)).status,409);
  const results=await Promise.all([place(fresh),place(fresh),place(a)]);
  assert.equal(results.filter(r=>r.status===200).length,1);
  const orders=(await send('/api/orders',null,fresh)).data;
  assert.equal(orders.length,1);
  const order_id=orders[0].order_id;
  assert.equal((await send('/api/tools/cancel_order',{order_id},b)).status,409);
  assert.equal((await send('/api/tools/cancel_order',{order_id},a)).data.status,'CANCELLED');
  assert.equal((await send('/api/orders',null,fresh)).data[0].status,'CANCELLED');
  const mcp=async(name,args={})=>(await send('/mcp',{jsonrpc:'2.0',id:1,method:'tools/call',params:{name,arguments:args}},a)).data.result;
  assert((await mcp('add_to_cart',{dish_id:'D0002'})).isError);
  await mcp('add_to_cart',{dish_id:'D0001',quantity:7});
  const high=(await mcp('preview_order')).structuredContent.confirmation_id;
  const confirm={confirmation_id:high,confirm_high_value:true};
  assert((await mcp('place_order',confirm)).structuredContent.needs_confirmation);
  assert.equal((await mcp('place_order',confirm)).structuredContent.status,'PLACED');
  assert((await mcp('place_order',confirm)).isError);
  await send('/api/logout',{},a);
  assert.equal((await send('/api/profile',null,a)).status,401);
  console.log('PASS: restart, login, account isolation, race, cancellation, high-value consent, logout.');
} finally {processRef.stdin.end();db.close();}

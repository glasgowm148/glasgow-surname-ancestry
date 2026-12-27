const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../tools/source_master.js'),'utf8');

test('time out the source list, keep static links, and retry once on request',async()=>{
 let timeout, retry, attempts=0, cleared=0;
 const status={textContent:'',append(button){retry=button}};
 const element={addEventListener(){},querySelector(){return null},dataset:{}};
 const out={...element,innerHTML:'<a href="/sources/item/">Item</a>'};
 const root={dataset:{},querySelector:key=>({'.sc-m-count':status,'.sc-m-results':out})[key]||element};
 const ctx={
  document:{querySelector:()=>root},
  window:{},performance,AbortController,addEventListener(){},
  setTimeout(fn,ms){timeout=fn;assert.equal(ms,15000);return 1},
  clearTimeout(id){assert.equal(id,1);cleared++},
  fetch:async(_url,{signal})=>{
   attempts++;
   if(attempts>1)return {ok:false};
   return new Promise((_,reject)=>signal.addEventListener('abort',()=>reject(Error('timeout'))));
  }
 };
 ctx.document.createElement=()=>({addEventListener(type,fn,options){
  assert.equal(type,'click');assert.equal(options.once,true);this.click=fn;
 }});
 vm.runInNewContext(source,ctx);
 timeout();
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(attempts,1);
 assert.equal(retry.textContent,'Try again');
 await retry.click();
 assert.equal(attempts,2);
 assert.equal(cleared,2);
 assert.match(out.innerHTML,/Item/);
});

test('only searched rows need normalized text or name sort keys',()=>{
 const helpers=source.slice(source.indexOf('function searchable('),source.indexOf('function hit('))+
  source.slice(source.indexOf('const byYear='),source.indexOf('const hrefOf='));
 const ctx={row:{n:[['Anne Brown']],t:'Baptism',pl:['Antrim'],p:[['AB-1']],x:[['id','Alias']]}};
 vm.runInNewContext(helpers+'\nthis.text=searchable(row);this.name=surname(row)',ctx);
 assert.match(ctx.text,/baptism.*antrim.*anne brown.*ab-1.*alias/);
 assert.equal(ctx.name,'brown anne');
 assert.equal(ctx.row.sc,undefined);
});

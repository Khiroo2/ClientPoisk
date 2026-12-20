/* Offline queue-status integration with fake browser objects; no real website requests. */
const assert=require('node:assert/strict')
const {run}=require('./maps.cjs')
const realTimer=global.setTimeout
global.setTimeout=(fn,_ms,...args)=>realTimer(fn,1,...args)
const originalWrite=process.stdout.write.bind(process.stdout)
const card='/samara/firm/123'
function context(mode){
 let pages=0
 return {newPage:async()=>{
   const listing=pages++===0
   let current=''
   return {
     goto:async url=>{current=url;return {status:()=>mode==='listing-error'&&listing?500:mode==='card-error'&&!listing?500:200}},
     url:()=>current,title:async()=>'',waitForTimeout:async()=>{},
     getByText:()=>({first:()=>({isVisible:async()=>false})}),isClosed:()=>false,close:async()=>{},
     evaluate:async fn=>fn.name==='links'?['https://2gis.ru'+card]:
       fn.name==='details'?{name:'Демо',phone:'89991234567',chat:'',site:false}: 'end'
   }
 }}
}
async function status(mode){
 const events=[]
 process.stdout.write=line=>{events.push(JSON.parse(line));return true}
 try{await run(context(mode),'https://2gis.ru/samara/search/test',0,1)}
 finally{process.stdout.write=originalWrite}
 return events.find(x=>x.finished)
}
;(async()=>{
 try{
 assert.equal((await status('success')).ok,true)
 assert.equal((await status('listing-error')).ok,false)
 assert.equal((await status('card-error')).ok,false)
 originalWrite('Mocked browser: 3 completion-status scenarios OK\n')
 }finally{global.setTimeout=realTimer}
})().catch(err=>{console.error(err);process.exitCode=1})

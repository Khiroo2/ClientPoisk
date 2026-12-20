const {chromium}=require('playwright')
const {run}=require('./maps.cjs')
const assert=require('node:assert/strict')
;(async()=>{
 const b=await chromium.launch({...(process.env.CLIENT_TEST_BROWSER_PATH?{executablePath:process.env.CLIENT_TEST_BROWSER_PATH}:process.env.CLIENT_TEST_BROWSER==='chromium'?{}:{channel:'chrome'}),headless:true})
 const ctx=await b.newContext({serviceWorkers:'block'})
 const events=[]
 const write=process.stdout.write.bind(process.stdout)
 try {
  await ctx.route('**/*',route=>{
   const url=new URL(route.request().url())
   const y=url.hostname==='yandex.ru'
   const card=y?'/maps/org/test/1234/':'/samara/firm/1234'
   if(url.pathname==='/samara/firm/2222')return route.fulfill({status:500,body:'test'})
   const body=url.pathname==='/samara/firm/3333'?
    '<main><h1>Test B</h1><a href="tel:+70000000001">Телефон</a><a href="tel:+70000000002">Телефон</a><a href="https://t.me/test_bot">Telegram</a><span itemprop="ratingValue">4.8</span> 23 отзыва</main>':
    url.pathname.endsWith('/page/2')?'<a href="'+card+'">Test</a><a href="/samara/firm/2222">bad</a><a href="/samara/firm/3333">ok</a>':
    url.pathname===card?
    '<main><h1>Test</h1><a href="tel:+70000000000">+70000000000</a>'+(y?'<a href="https://test.invalid/">Сайт</a>':'')+'</main>':
    '<a href="'+card+'">Test</a>'+(y?'':'<a rel="next" href="/samara/search/test/page/2">2</a>')
   return route.fulfill({status:200,contentType:'text/html; charset=utf-8',body})
  })
  process.stdout.write=line=>{events.push(JSON.parse(line));return true}
  await Promise.all([run(ctx,'https://2gis.ru/samara/search/test',0),run(ctx,'https://yandex.ru/maps/51/samara/search/test/',1)])
  const cards=events.filter(x=>x.card).sort((a,b)=>a.id-b.id)
  assert.equal(cards.length,3,JSON.stringify(events))
  assert.equal(cards[0].card.site,false)
  assert.equal(cards[2].card.site,true)
  assert.equal(cards[1].card.phone,'+70000000001 • +70000000002')
  assert.equal(cards[1].card.chat,'https://t.me/test_bot')
  assert.equal(cards[1].card.rating,'4.8')
  assert.equal(cards[1].card.reviews,'23')
  assert.equal(events.filter(x=>x.miss).length,1)
  assert.equal(cards[0].card.phone,'+70000000000')
  assert.equal(events.find(x=>x.finished&&x.id===0).ok,false)
  assert.equal(events.find(x=>x.finished&&x.id===1).ok,true)
  write('Local map fixtures OK; partial source not marked complete\n')
 }finally{process.stdout.write=write;await b.close()}
})()

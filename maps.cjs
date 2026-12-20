// Read only public, displayed map cards. Do not retry rate-limited responses.
const {chromium}=require('playwright')
const emit=obj=>process.stdout.write(JSON.stringify(obj)+'\n')
const sleep=ms=>new Promise(r=>setTimeout(r,ms))
let stopped=false,browser
function links(provider) {
  const pattern=provider===0 ? /\/firm\/(\d+)/ : /\/org\/(?:[^/]+\/)?(\d+)/
  const out=new Map()
  for (const a of document.links) {
    const m=a.pathname.match(pattern)
    if(!m || a.origin!==location.origin || !a.getClientRects().length) continue
    const path=a.pathname.slice(0,m.index+m[0].length)
    const canonical=provider===0 ? '/'+path.split('/')[1]+'/firm/'+m[1] : '/maps'+m[0]+'/'
    out.set(m[1],a.origin+canonical)
  }
  return [...out.values()]
}
function details(provider) {
  const visible=x=>x.getClientRects().length>0
  const heading=[...document.querySelectorAll('h1,[itemprop="name"],.orgpage-header-view__header')].find(x=>visible(x)&&x.innerText?.trim())
  if(!heading) return null
  let root=heading
  const contact='a[href^="tel:"], [itemprop="telephone"], .card-phones-view, .orgpage-phones-view, [class*="business-contacts-view"]'
  while(root && !root.querySelector(contact)) root=root.parentElement
  if(!root) root=heading.closest('main,article,[role="main"],.business-card-view')||document.body
  // Include adjacent website and contact sections outside the heading.
  root=heading.closest('article,.business-card-view,.orgpage-view,[role="main"],main')||root
  const anchors=[...root.querySelectorAll('a[href]')].filter(visible)
  const uniq=a=>[...new Set(a.filter(Boolean))]
  const numbers=anchors.filter(a=>a.protocol==='tel:').map(a=>decodeURIComponent(a.href.slice(4)).split('?')[0])
  if(!numbers.length) numbers.push(...(root.innerText.match(/(?:\+7|8)[\s(-]*\d{3}[\s)-]*\d{3}[-\s]*\d{2}[-\s]*\d{2}/g)||[]))
  const phones=new Map()
  for(const num of numbers){
    const digits=num.replace(/\D/g,'')
    if(digits.length>=7)phones.set(digits.slice(-10),num.trim())
  }
  const phone=[...phones.values()].join(' • ')
  const channels={Telegram:[],VK:[],WhatsApp:[],Email:[],Другие:[]}
  const sites=[],unknown=[]
  for(const a of anchors){
    if(a.closest('nav,footer,[role="navigation"],[class*="related-business"]'))continue
    if(a.protocol==='mailto:'){channels.Email.push(a.href.slice(7).split('?')[0]);continue}
    if(!/^https?:/.test(a.protocol))continue
    const host=a.hostname.replace(/^(www|m)\./,'')
    const kind=({'vk.com':'VK','vk.ru':'VK','vk.me':'VK','t.me':'Telegram','telegram.me':'Telegram','wa.me':'WhatsApp','api.whatsapp.com':'WhatsApp','whatsapp.com':'WhatsApp','ok.ru':'Другие','max.ru':'Другие','instagram.com':'Другие'})[host]
    if(kind && Array.isArray(channels[kind])){
      if(!/^\/(share|share\.php|share\/url)(\/|$)/.test(a.pathname)){
        const n=new URL(a.href).searchParams.get('phone')
        const url=kind==='WhatsApp'&&n?'https://wa.me/'+n.replace(/\D/g,''):a.origin+a.pathname
        channels[kind].push(url.replace(/\/$/,''))
      }
      continue
    }
    const labels=[a.innerText,a.title,a.getAttribute('aria-label')].filter(Boolean).map(x=>x.trim())
    const website=labels.some(x=>/^(?:перейти на |открыть )?(?:веб-)?сайт(?: организации| компании)?$/i.test(x)||/^(?:https?:\/\/)?(?:www\.)?[\wа-яё.-]+\.[a-zа-я]{2,}(?:\/.*)?$/i.test(x))||
      a.matches('[itemprop="url"][rel*="nofollow"],[class*="business-urls"],[class*="website"]')
    if(website)sites.push(a.href)
    else if(!/(^|\.)(2gis|yandex|ya)\.(ru|com|net)$/.test(host)&&!labels.some(x=>/^(реклама|помощь|правила|отзыв|вакансии|политика)/i.test(x)))unknown.push(host)
  }
  const chat=uniq(Object.values(channels).flat()).join(' • ')
  const addr=root.querySelector('[itemprop="address"],.business-contacts-view__address-link,[class*="address-link"],a[href*="/geo/"]')
  const name=heading.innerText.trim().split('\n')[0]
  if(!name)return null
  const get=sel=>{
    const el=root.querySelector(sel)
    return (el?.getAttribute('content')||el?.getAttribute('aria-label')||el?.innerText||'').trim()
  }
  const ratingText=get('[itemprop="ratingValue"],[class*="rating-badge-view__rating"],[aria-label^="Рейтинг"]')
  const rating=ratingText.match(/\b[0-5](?:[.,]\d)?\b/)?.[0]||''
  const reviews=get('[itemprop="reviewCount"]').replace(/\D/g,'')||
    (root.innerText.match(/(?:^|[^\d.,])(\d{1,3}(?:[ \u00a0]\d{3})+|\d+)\s*отзыв(?:а|ов)?(?=\D|$)/i)?.[1]||'').replace(/\D/g,'')
  const category=get('[itemprop="category"],[class*="business-card-title-view__category"],[class*="breadcrumbs-view__breadcrumb"]:last-child').slice(0,90)
  const uncertain=unknown.length>0 || /(?:^|\n)(?:официальный сайт|сайт|перейти на сайт|[\wа-яё.-]+\.(?:ru|com|рф|pro|net|online|site|biz|org))\s*(?:\n|$)/i.test(root.innerText)
  return {name,phone,chat,channels,site:!!sites.length,sites:uniq(sites),uncertain:!sites.length&&uncertain,
     addr:addr?.innerText.trim()||'',rating,reviews,category}
}
function advance(id){
  const first=[...document.links].find(a=>a.getClientRects().length&&a.href.includes(id===0?'/firm/':'/org/'))
  let parent=first?.parentElement
  while(parent){
    if(parent.scrollHeight>parent.clientHeight+10 && /auto|scroll/.test(getComputedStyle(parent).overflowY)
       && parent.scrollTop+parent.clientHeight<parent.scrollHeight-4){
      parent.scrollBy(0,Math.max(120,parent.clientHeight*.8))
      return 'scroll'
    }
    parent=parent.parentElement
  }
  const controls=[...document.querySelectorAll('a,button,[role=button]')].filter(a=>a.getClientRects().length&&!a.disabled&&a.getAttribute('aria-disabled')!=='true')
  let next=controls.find(a=>a.rel==='next'||[a.title,a.innerText,a.getAttribute('aria-label')].some(s=>/^(следующая страница|следующая страница результатов|дальше|показать ещё организации)$/i.test(s?.trim())))
  if(!next && id===0){
    const pg=Number(location.pathname.match(/\/page\/(\d+)/)?.[1]||1)
    next=controls.find(a=>a.origin===location.origin && a.pathname?.includes('/search/') && a.pathname.match(/\/page\/(\d+)/)?.[1]===String(pg+1))
  }
  if(next && (!next.href || next.origin===location.origin)){next.click();return 'page'}
  return 'end'
}
async function load(p,url,id) {
  const res=await p.goto(url,{waitUntil:'domcontentloaded',timeout:24000})
  const status=res?.status()
  if(status===429||status===403) throw Error('доступ ограничен ('+status+')')
  if(status>=400)throw Error('ошибка '+status)
  await p.waitForTimeout(1400)
  const challenge=async()=> /captcha|showcaptcha/i.test(p.url()+' '+await p.title()) ||
    await p.getByText(/подтвердите, что вы не робот|подтвердить, что вы не робот|я не робот|заполните форму ниже/i).first().isVisible()
  if(await challenge()){
    if(process.env.CLIENT_NIGHT==='1')throw Error('проверка требуется')
    emit({id,msg:'пройдите проверку в окне Chrome'})
    await p.bringToFront()
    for(let i=0;i<60&&!stopped;i++){
      await sleep(2000)
      if(!await challenge())return
    }
    throw Error('проверка не завершена')
  }
}
async function run(ctx,url,id,limit=50) {
  let checked=0,parsed=0,misses=0,reason='',blocked=false
  const seen=new Set()
  let listing,p
  try{
    listing=await ctx.newPage()
    emit({id,msg:'загрузка выдачи'})
    await load(listing,url,id)
    p=await ctx.newPage()
    let idle=0
    while(!stopped&&checked<limit){
      const list=await listing.evaluate(links,id)
      const fresh=list.filter(src=>!seen.has(src))
      if(!fresh.length){
        if(++idle>=3){reason=checked?'нет новых ссылок':'не удалось прочитать список';break}
        await sleep(1200)
      }else idle=0
      for(const src of fresh){
        if(stopped||checked>=limit)break
        seen.add(src)
        emit({id,msg:'карточка '+(checked+1)+' / '+limit})
        try{
          await load(p,src,id)
          if(stopped)break
          const more=p.getByText(/^(?:показать (?:номер|телефон|телефоны|номер телефона)|ещё телефоны|\+7[^\n]{1,25}показать)$/i).first()
          if(await more.isVisible()){
            await more.click({timeout:1800}).catch(()=>{})
            await sleep(650)
          }
          let card=null
          for(let n=0;n<5&&!stopped;n++){
            card=await p.evaluate(details,id)
            if(card && (card.phone||card.chat||card.site))break
            await sleep(500)
          }
          if(card){parsed++;emit({id,card:{...card,src}})}
          else {misses++;emit({id,miss:true})}
        }catch(err){
          if(/^(доступ|проверка)/.test(err.message)||p.isClosed())throw err
          misses++;emit({id,miss:true})
        }
        checked++
        if(checked%40===0){await p.close();p=await ctx.newPage()}
        await sleep(850)
      }
      if(checked>=limit||stopped)break
      const step=await listing.evaluate(advance,id)
      if(step==='end'&&idle>=1){reason='конец доступной выдачи';break}
      await sleep(step==='page'?2200:900)
      if(/captcha|showcaptcha/i.test(listing.url()+' '+await listing.title()))throw Error('проверка требуется')
    }
    if(checked>=limit)reason='лимит'
  }catch(err){
    blocked=/^(доступ|проверка)/.test(err.message)
    reason=/^(доступ|ошибка|проверка)/.test(err.message)?err.message:'страница недоступна'
  }finally{
    await p?.close().catch(()=>{})
    await listing?.close().catch(()=>{})
    const ok=!stopped&&!blocked&&!misses&&['лимит','конец доступной выдачи','нет новых ссылок'].includes(reason)
    emit({id,finished:true,ok,blocked,checked,parsed,msg:stopped?'остановлено':parsed+' из '+checked+' • '+reason+(misses?' • ошибок '+misses:'')})
  }
}
async function main(){
  const urls=process.argv.slice(2)
  process.stdin.on('data',()=>{stopped=true;browser?.close().catch(()=>{})})
  process.stdin.on('end',()=>{stopped=true;browser?.close().catch(()=>{})})
  try{
    browser=await chromium.launch({channel:'chrome',headless:false})
    const ctx=await browser.newContext({locale:'ru-RU'})
    await Promise.all(urls.map((url,i)=>url==='-'?null:run(ctx,url,i,Number(process.env.CLIENT_LIMIT||50))))
  }catch{emit({error:'Не удалось запустить Chrome. Проверьте установку браузера.'})}
  finally{await browser?.close().catch(()=>{});process.stdin.pause()}
}
module.exports={details,links,run,advance}
if(require.main===module)main()

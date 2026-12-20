"""Поиск по части города и категории OpenStreetMap."""
import json, re
import identity as ident
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from http.client import HTTPException
from urllib.error import HTTPError

CATEGORIES={
 'Клининг':('клининг|клинингов|уборка помещений|cleaning|клин сервис','cleaning|cleaner|cleaning_services|office_cleaning'),
 'Грузоперевозки':('грузоперевоз|грузовые перевоз|транспортная компания|логистик|грузовое такси|перевозка грузов','logistics|transport|moving_company|freight_forwarding|courier'),
 'Автосервис':('автосервис|авторемонт|автотехцентр|автомастерская','car_repair'),
 'Автомойка':('автомойка|детейлинг','car_wash|car_detailing'),
 'Шиномонтаж':('шиномонтаж','tyres'),
 'Салон красоты':('салон красоты|студия красоты|ногтевая студия','beauty|hairdresser|nail_salon'),
 'Стоматология':('стоматолог|дентал','dentist|dental'),
 'Цветы':('цветы|флорист','florist'),
 'Кафе':('кафе|кофейня','cafe'),
 'Ремонт квартир':('ремонт квартир|ремонт помещений|отделка квартир','interior_decorator|painter|tiler'),
 'Кондиционеры':('кондиционер|климатические системы','hvac|air_conditioning'),
}
HOSTS=('maps.vk.com/osm/tools/overpass','overpass.private.coffee','overpass-api.de')
BOUNDS={'казань':'55.68,48.95,55.90,49.29',
        'уфа':'54.66,55.85,54.89,56.20',
        'самара':'53.10,50.02,53.35,50.35',
        'пермь':'57.88,55.94,58.16,56.50',
        'екатеринбург':'56.71,60.43,56.96,60.80'}
def pattern(s):
    return '|'.join(dict.fromkeys(x for term in s.split('|') for x in (term,term.capitalize(),term.upper())))
def quote(value):
    return json.dumps(value,ensure_ascii=False)
def query(city,service):
    if not city or not service or max(len(city),len(service))>85:
        raise ValueError('Укажите город и услугу длиной до 85 символов.')
    terms,tags=next((v for k,v in CATEGORIES.items() if k.casefold()==service.casefold()),
                    (re.sub(r'[^\w -]',' ',service.lower()).strip(),''))
    if not terms: raise ValueError('Укажите название услуги.')
    names=quote(pattern(terms))
    citypat=quote(city.title() if city.islower() or city.isupper() else city) if re.fullmatch(r'[\w -]+',city) else None
    if not citypat: raise ValueError('Город вводится отдельно, например Казань или Ростов-на-Дону.')
    extra=''.join(f'nwr(area.a)["{k}"~"^({tags})$"]["name"];' for k in ('office','shop','craft','amenity','healthcare','industrial','service')) if tags else ''
    if city.casefold() in BOUNDS:
        prefix=''
        zone='('+BOUNDS[city.casefold()]+')'
    else:
        prefix=f'node["place"~"^(city|town)$"]["name"={citypat}]->.centre;.centre out count;'
        zone='(around.centre:14000)'
    body=f'(nwr(area.a)["name"~{names},i][!"highway"][!"place"][!"boundary"][!"public_transport"][!"railway"];{extra});out tags 2000;'
    if service.casefold()=='клининг':
        body='(nwr(area.a)["name"~"клининг|Клининг|cleaning",i];nwr(area.a)["office"="cleaning"];);out tags 2000;'
    return '[out:json][timeout:25];'+prefix+body.replace('(area.a)',zone)

def fetch(city,service,stop,report):
    body=query(city,service).encode()
    errors=[]
    attempts=[(HOSTS[0],True)]+[(host,False) for host in HOSTS]
    for i,(host,via_get) in enumerate(attempts,1):
        if stop.is_set(): return []
        report(f'{city} • {service} — попытка {i} из {len(attempts)}, ожидаю ответ…')
        url='https://'+host+'/api/interpreter'
        if via_get: url+='?'+urlencode({'data':body})
        req=Request(url,data=None if via_get else body,
                    headers={'Content-Type':'text/plain','User-Agent':'ClientFinderDesktop/2.0'})
        try:
            with urlopen(req,timeout=20) as response:
                data=json.load(response)
            if data.get('remark') or 'elements' not in data: raise OSError('incomplete')
            if not isinstance(data['elements'],list): raise OSError('format')
            if city.casefold() in BOUNDS: return data['elements']
            count,*items=data['elements']
            if count.get('type')!='count': raise OSError('format')
        except HTTPError as ex:
            if ex.code==429: raise ValueError('Лимит запросов. Повторите поиск позже.') from None
            errors.append(str(ex.code))
            continue
        except (OSError,ValueError,KeyError,HTTPException,TypeError,AttributeError) as ex:
            errors.append(type(ex).__name__)
            continue
        if not int(count['tags']['total']): raise ValueError('Центр города не найден. Проверьте написание города.')
        if int(count['tags']['total'])>1: raise ValueError('Несколько одноимённых городов. Уточните место через импорт.')
        return items
    raise ValueError('OSM недоступен. Для ручной проверки нажмите «2ГИС + Яндекс Карты».')

def record(city,item):
    t=item['tags']
    def first(*keys):
        return next((t[k].strip() for k in keys if t.get(k)),'')
    address=first('addr:full') or ', '.join(filter(None,[first('addr:street','addr:place'),first('addr:housenumber')]))
    chat=ident.join([ident.contact_value(first('contact:telegram','telegram'),'telegram'),ident.contact_value(first('contact:vk','contact:vkontakte','vk'),'vk'),first('contact:email','email'),first('contact:whatsapp')])
    url=f"https://www.openstreetmap.org/{item['type']}/{item['id']}"
    return [first('name:ru','name'),first('addr:city') or city,address,first('contact:phone','phone','mobile'),
            first('contact:website','website','url'),chat,url]

/* Leaflet 1.9.4. Location is requested only in the listing editor or by a map button. */
'use strict';
document.addEventListener('DOMContentLoaded', () => {
 if (!window.L) { document.querySelectorAll('[data-map-status]').forEach(el => el.textContent='Карта не загрузилась. Адрес можно указать текстом.'); return; }
 const center=[69.349,88.201];
 const makeMap=(root) => { const map=L.map(root.querySelector('[data-map-canvas]'),{scrollWheelZoom:false}).setView(center,12); map.attributionControl.setPrefix(false); const tiles=L.tileLayer(root.dataset.tileUrl,{maxZoom:19,attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">Участники OpenStreetMap</a>'});tiles.on('tileloadstart',event=>{const size=tiles.getTileSize();event.tile.width=size.x;event.tile.height=size.y;});tiles.addTo(map); return map; };
 const locate = (status, done, current = () => true) => {
   if (!navigator.geolocation) {
     status.textContent = 'Геолокация недоступна. Поставьте точку вручную.';
     return;
   }
   status.textContent = 'Определяем местоположение…';
   navigator.geolocation.getCurrentPosition(pos => done(pos.coords), () => {
     if (!current()) return;
     status.textContent = status.dataset.pointSelected === 'true'
       ? 'Не удалось обновить местоположение. Выбранная точка сохранена.'
       : 'Местоположение не получено. Укажите адрес или поставьте точку вручную.';
   }, {enableHighAccuracy:true, timeout:15000, maximumAge:0});
 };
 document.querySelectorAll('[data-location-picker]').forEach(root=>{
  const map = makeMap(root);
  const form = root.closest('form');
  const status = root.querySelector('[data-map-status]');
  const results = root.querySelector('[data-address-results]');
  const find = form.querySelector('[data-address-find]');
  const {latitude: lat, longitude: lon, location_accuracy: accuracy,
         pickup_address: address, district} = form.elements;
  const areas = JSON.parse(document.getElementById('map-district-areas').textContent);
  const names = {talnakh:'Талнах', kayerkan:'Кайеркан', oganer:'Оганер'};
  const distance = (p, y, x) => Math.hypot(
    (p.lat - y) * 111320, (p.lng - x) * 111320 * Math.cos(p.lat * Math.PI / 180)
  );
  function districtAt(p) {
    let best = Infinity, value = '';
    for (const area of areas) {
      const d = distance(p, area.latitude, area.longitude);
      if (d <= area.radius_km * 1000 && d < best) {
        best = d;
        value = area.value;
      }
    }
    return value;
  }

  // Пишем одинаково «ул. Комсомольская, д. 49 б» и «комсомольская49б».
  const normalize = text => text.toLowerCase().replaceAll('ё', 'е')
    .replace(/(^|[\s,.])(?:г|город|норильск|улица|ул|дом|д|проспект|пр-т|пр-кт|район)(?=[\s,.]|\d|$)/gu, ' ')
    .replace(/[\s,.№-]/gu, '');
  const index = fetch(root.dataset.addressBook || '/static/maps/norilsk.json')
    .then(response => response.json())
    .then(data => data.points.map(([street, house, latitude, longitude]) => {
      const area = names[districtAt({lat:latitude, lng:longitude})];
      const prefix = area ? 'Норильск, ' + area : 'Норильск';
      const key = normalize(street + ' ' + house);
      return {latitude, longitude, key, areaKey:area ? normalize(area) + key : key,
              street:prefix + ', ' + street, label:prefix + ', ' + street + ', ' + house};
    })).catch(() => null);

  function matches(rows, query) {
    const key = normalize(query);
    if (!rows || key.length < 2) return [];
    const found = rows.filter(r => r.key.startsWith(key) || r.areaKey.startsWith(key));
    const exact = found.filter(r => r.key === key || r.areaKey === key);
    const sorted = exact.length ? exact : found.sort((a,b) => a.label.localeCompare(b.label,'ru',{numeric:true}));
    return [...new Map(sorted.map(row => [row.label, row])).values()].slice(0,6);
  }

  let marker, circle, revision = 0, pending, manual = false, completeTimer;
  function nextAction() {
    clearTimeout(completeTimer);
    pending?.abort();
    pending = null;
    results.replaceChildren();
    return ++revision;
  }

  async function fillAddress(p, version) {
    const rows = await index;
    if (version !== revision) return;
    let nearest, meters = Infinity;
    for (const row of rows || []) {
      const d = distance(p, row.latitude, row.longitude);
      if (d < meters) { nearest = row; meters = d; }
    }
    if (meters <= 120) {
      address.value = nearest.label;
      status.textContent += ' Подставлен ближайший дом. Проверьте номер.';
    } else if (meters <= 300) {
      address.value = nearest.street;
      status.textContent += ' Найдена ближайшая улица. Уточните адрес.';
    } else {
      status.textContent += ' Адрес рядом не найден. Можно вписать его вручную.';
    }
  }

  function setPoint(point, source, precision = null, label = '') {
    const version = nextAction();
    manual = source === 'map' || source === 'saved';
    if (marker) marker.setLatLng(point);
    else {
      marker = L.marker(point, {draggable:true}).addTo(map);
      marker.on('dragstart', nextAction);
      marker.on('dragend', () => setPoint(marker.getLatLng(), 'map'));
    }
    const p = marker.getLatLng();
    const area = districtAt(p);
    if (area || district.dataset.autoDetected === 'true') {
      district.value = area;
      district.dataset.autoDetected = String(Boolean(area));
    }
    lat.value = p.lat.toFixed(6);
    lon.value = p.lng.toFixed(6);
    accuracy.value = precision ? Math.ceil(precision) : '';
    status.dataset.pointSelected = 'true';
    if (circle) map.removeLayer(circle);
    circle = precision ? L.circle(point,{radius:precision,color:'#5276a3',weight:1,fillOpacity:.08}).addTo(map) : null;
    if (source !== 'map') {
      if (precision > 100) map.fitBounds(circle.getBounds(),{maxZoom:17,padding:[20,20]});
      else map.setView(point,17);
    }
    status.textContent = precision ? 'Погрешность около ' + Math.ceil(precision) + ' м.' : 'Точка выбрана.';
    if (precision > 100) status.textContent += ' Для вещи на улице уточните точку вручную.';
    address.value = label;
    if (!label) fillAddress(p, version);
  }

  function useLocation() {
    const version = nextAction();
    locate(status, coords => {
      if (version === revision) setPoint([coords.latitude, coords.longitude], 'gps', coords.accuracy);
    }, () => version === revision);
  }
  map.on('click', event => setPoint(event.latlng, 'map'));
  root.querySelector('[data-locate]').addEventListener('click', useLocation);

  function choose(row) {
    setPoint([row.latitude,row.longitude], 'search', null, row.label);
    status.textContent = 'Адрес найден. При необходимости передвиньте метку.';
  }
  function showOptions(rows) {
    results.replaceChildren();
    for (const row of rows) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'address-result';
      button.textContent = row.label;
      button.addEventListener('click', () => choose(row));
      results.append(button);
    }
  }
  function exactHouse(rows, query) {
    const key = normalize(query);
    return rows.length === 1 && (rows[0].key === key || rows[0].areaKey === key);
  }

  address.addEventListener('input', async event => {
    const version = nextAction();
    // Корректировка подписи вручную поставленной точки не сдвигает её.
    if (marker && !manual) {
      map.removeLayer(marker);
      if (circle) map.removeLayer(circle);
      marker = circle = null;
      lat.value = lon.value = accuracy.value = '';
      status.dataset.pointSelected = 'false';
    }
    status.textContent = manual ? 'Метка сохранена. Нажмите «Найти», чтобы переместить её по адресу.' :
      'Выберите адрес из списка или нажмите «Найти».';
    const rows = await index;
    if (version !== revision) return;
    const typed = address.value;
    const options = matches(rows, typed);
    showOptions(options);
    if (!event?.isComposing && exactHouse(options, typed)) {
      // Не заменяем «4» на полный адрес, пока человек дописывает «49Б».
      completeTimer = setTimeout(() => {
        if (version === revision && address.value === typed) choose(options[0]);
      }, 650);
    }
  });

  async function search() {
    const version = nextAction();
    const q = address.value.trim();
    if (q.length < 3) { status.textContent = 'Введите улицу и номер дома.'; return; }
    status.textContent = 'Ищем адрес…';
    const local = matches(await index, q);
    if (version !== revision) return;
    if (exactHouse(local, q)) {
      choose(local[0]);
      return;
    }
    if (local.length) {
      showOptions(local);
      status.textContent = 'Выберите дом из списка.';
      return;
    }
    pending = new AbortController();
    try {
      const response = await fetch(root.dataset.searchUrl + '?q=' + encodeURIComponent(q),
        {signal:pending.signal, headers:{Accept:'application/json'}});
      const data = await response.json();
      if (version !== revision) return;
      if (!response.ok) {
        status.textContent = data.error || 'Поиск недоступен. Поставьте метку вручную.';
        return;
      }
      if (data.results.length === 1) { choose(data.results[0]); return; }
      showOptions(data.results);
      status.textContent = data.results.length ? 'Выберите адрес из списка.' :
        'Адрес не найден. Проверьте номер дома или поставьте метку.';
    } catch (error) {
      if (version === revision) status.textContent = 'Не удалось найти адрес. Проверьте написание или поставьте метку.';
    }
  }
  find.addEventListener('click', search);
  address.addEventListener('change', async () => {
    const version = revision;
    const typed = address.value;
    const options = matches(await index, typed);
    if (version === revision && address.value === typed && exactHouse(options, typed)) choose(options[0]);
  });
  address.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.isComposing) { event.preventDefault(); search(); }
    if (event.key === 'Escape') nextAction();
  });
  if (lat.value && lon.value) {
    setPoint([Number(lat.value),Number(lon.value)], 'saved', Number(accuracy.value), address.value);
  } else if (root.dataset.editing !== 'true' && !address.value) {
    useLocation();
  } else {
    status.textContent = 'Нажмите «Найти» или поставьте метку вручную.';
  }
  const kind=form.elements.placement;let conditionTouched=false;form.elements.condition?.addEventListener('change',()=>{conditionTouched=true;}); const update=()=>{const street=kind.value==='street';if(street && !conditionTouched && root.dataset.editing!=='true')form.elements.condition.value='unknown';['donor_name','contact_phone'].forEach(name=>{const field=form.elements[name];field.closest('.field').hidden=street;field.disabled=street;field.required=!street && name==='contact_phone';});const photo=form.elements.photo;if(photo)photo.required=street&&root.dataset.hasPhoto!=='true';};if(kind){kind.addEventListener('change',update);update();}
 });
 document.querySelectorAll('[data-public-map]').forEach(root=>{
  const map=makeMap(root),status=root.querySelector('[data-map-status]'),layer=L.layerGroup().addTo(map);let timer,controller;
  const load=async()=>{if(controller)controller.abort();controller=new AbortController();const b=map.getBounds(),params=new URLSearchParams({bounds:[b.getWest(),b.getSouth(),b.getEast(),b.getNorth()].join(',')});const filter=new URLSearchParams(location.search);for(const key of ['category','placement'])if(filter.has(key))params.set(key,filter.get(key));try{const response=await fetch(root.dataset.markersUrl+'?'+params,{signal:controller.signal});if(!response.ok)throw new Error();const data=await response.json();layer.clearLayers();data.items.forEach(item=>{const node=document.createElement('div'),title=document.createElement('strong'),p=document.createElement('p'),link=document.createElement('a');title.textContent=item.title;p.textContent=(item.placement==='street'?'На улице · ':'У владельца · ')+item.place;link.href=item.url;link.textContent='Открыть вещь';node.append(title,p,link);const icon=L.divIcon({className:'thing-marker '+(item.placement==='street'?'thing-marker-street':'thing-marker-home'),html:'<span aria-hidden="true"></span>',iconSize:[28,36],iconAnchor:[14,36]});L.marker([item.latitude,item.longitude],{icon}).addTo(layer).bindPopup(node);if(item.approximate)L.circle([item.latitude,item.longitude],{radius:120,color:'#596dac',weight:1,fillOpacity:.06}).addTo(layer);});status.textContent=data.items.length?`В этой области: ${data.items.length}${data.items.length===data.limit?' (приблизьте карту, чтобы увидеть остальные)':''}. У владельца показано примерное место.`:'В этой области нет свежих меток. Объявления без координат можно посмотреть в списке ниже.';}catch(error){if(error.name!=='AbortError')status.textContent='Не удалось загрузить метки. Вещи можно посмотреть в списке.';}};
  map.on('moveend',()=>{clearTimeout(timer);timer=setTimeout(load,250);});setInterval(()=>{if(!document.hidden)load();},60000);root.querySelector('[data-locate]').addEventListener('click',()=>locate(status,c=>map.setView([c.latitude,c.longitude],15)));load();
 });
 document.querySelectorAll('[data-item-map]').forEach(root=>{const data=JSON.parse(document.getElementById('item-map-data').textContent),map=makeMap(root);map.setView([data.latitude,data.longitude],data.approximate?14:17);L.marker([data.latitude,data.longitude]).addTo(map);if(data.approximate)L.circle([data.latitude,data.longitude],{radius:120}).addTo(map);});
});

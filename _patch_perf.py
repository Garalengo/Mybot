import sys

path = "miniapp.py"
with open(path, "r", encoding="utf-8") as f:
    s = f.read()

START = "<script>\nconst tg ="
END = "</script>\n</body>\n</html>"

start_idx = s.find(START)
end_idx = s.find(END, start_idx)
if start_idx < 0 or end_idx < 0:
    print("Не найден основной script-блок. Файл не изменён.")
    sys.exit(1)

NEW_JS = r'''<script>
const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
if (tg) { try { tg.ready(); tg.expand(); } catch(e){} }

const S = {
  profile: null,
  tab: 'chat',
  messages: [],
  global: [],
  shop: [],
  requests: [],
  editorTab: 'products',
  sending: false,
  _chatSig: '',
  _profileSig: '',
  _loadingChat: false,
  _loadingGlobal: false,
  _loadingProfile: false,
};

function $(id){ return document.getElementById(id); }
function esc(s){ return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }

let _toastTimer = null;
function toast(msg){
  const el = $('toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => el.classList.remove('show'), 2300);
}

async function api(path, opts){
  opts = opts || {};
  const headers = Object.assign(
    {'Content-Type':'application/json','X-Telegram-Init-Data': tg ? (tg.initData || '') : ''},
    opts.headers || {}
  );
  let ctrl = null, timer = null;
  try {
    ctrl = new AbortController();
    timer = setTimeout(() => { try{ ctrl.abort(); }catch(e){} }, 20000);
  } catch(e){}
  try {
    const r = await fetch(path, Object.assign({}, opts, {headers: headers, signal: ctrl ? ctrl.signal : undefined}));
    if (timer) clearTimeout(timer);
    let j = {};
    try { j = await r.json(); } catch(e){ j = {error:'bad json'}; }
    if (!r.ok && !j.error) j.error = 'HTTP ' + r.status;
    return j;
  } catch(e){
    if (timer) clearTimeout(timer);
    if (e && e.name === 'AbortError') return {error: 'Таймаут'};
    return {error: 'Сеть'};
  }
}

function renderTop(){
  const p = S.profile;
  if (!p) return;
  const o = $('onlineCount'); if (o) o.textContent = p.online || 1;
  const l = $('levelPill'); if (l) l.textContent = 'Ур.' + p.level;
  let b = '';
  if (p.is_admin) b += '<span class="pill owner">👑 Создатель</span>';
  else if (p.is_mod) b += '<span class="pill mod">🛡 Мод</span>';
  if (p.vip) b += '<span class="pill vip">💎 VIP</span>';
  const be = $('badges');
  if (be && be.dataset.sig !== b){ be.innerHTML = b; be.dataset.sig = b; }
  const lbl = $('navAdminLabel');
  if (lbl) lbl.textContent = p.is_admin ? 'Админка' : (p.is_mod ? 'Модерация' : 'Настройки');
}

function switchTab(tab){
  S.tab = tab;
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  const pg = $('page-' + tab);
  if (pg) pg.classList.add('active');
  document.querySelectorAll('.nav-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
  const cb = $('chatBar'), gb = $('globalBar');
  if (cb) cb.classList.toggle('show', tab === 'chat');
  if (gb) gb.classList.toggle('show', tab === 'global');
  if (tab === 'chat') loadChat();
  else if (tab === 'global') loadGlobal();
  else if (tab === 'profile') renderProfile();
  else if (tab === 'admin') renderAdminTab();
}

async function loadProfile(force){
  if (S._loadingProfile && !force) return;
  S._loadingProfile = true;
  try {
    const res = await api('/api/profile');
    if (res.error){ toast(res.error); return; }
    const sig = JSON.stringify(res);
    const changed = sig !== S._profileSig;
    S.profile = res;
    renderTop();
    if (changed){
      S._profileSig = sig;
      if (S.tab === 'profile') renderProfile();
      if (S.tab === 'admin') renderAdminTab();
    }
  } finally { S._loadingProfile = false; }
}

async function loadChat(force){
  if (S._loadingChat && !force) return;
  S._loadingChat = true;
  try {
    const res = await api('/api/chat/history');
    if (res.error) return;
    const msgs = res.messages || [];
    const last = msgs[msgs.length-1] || null;
    const sig = msgs.length + '|' + (last ? last.role + ':' + (last.content||'').slice(0,40) : '');
    const changed = sig !== S._chatSig;
    S.messages = msgs;
    if (!changed && $('chatList').children.length) return;
    S._chatSig = sig;
    renderChat();
  } finally { S._loadingChat = false; }
}

function makeChatRow(m){
  const row = document.createElement('div');
  if (m.role === 'user'){
    row.className = 'msg-row user';
    const msg = document.createElement('div');
    msg.className = 'msg user';
    msg.textContent = m.content || '';
    row.appendChild(msg);
  } else {
    row.className = 'msg-row';
    const av = document.createElement('div');
    av.className = 'avatar';
    av.textContent = '⚡';
    const msg = document.createElement('div');
    msg.className = 'msg bot';
    msg.textContent = m.content || '';
    row.appendChild(av);
    row.appendChild(msg);
  }
  return row;
}

function renderChat(){
  const box = $('chatList');
  if (!S.messages.length){
    box.innerHTML = '<div class="card"><div class="muted" style="text-align:center">Напиши первое сообщение — я отвечу.</div></div>';
    return;
  }
  const frag = document.createDocumentFragment();
  S.messages.forEach(m => frag.appendChild(makeChatRow(m)));
  box.innerHTML = '';
  box.appendChild(frag);
  const c = $('content'); if (c) c.scrollTop = c.scrollHeight;
}

function appendChatMessage(m){
  const box = $('chatList');
  const first = box.firstElementChild;
  if (first && first.classList && first.classList.contains('card')){
    box.innerHTML = '';
  }
  box.appendChild(makeChatRow(m));
  const c = $('content'); if (c) c.scrollTop = c.scrollHeight;
}

async function sendChat(){
  if (S.sending) return;
  const inp = $('chatInput');
  const text = inp.value.trim();
  if (!text) return;
  inp.value = '';
  S.sending = true;
  S.messages.push({role:'user', content:text});
  appendChatMessage({role:'user', content:text});
  try {
    const res = await api('/api/chat', {method:'POST', body: JSON.stringify({text: text})});
    if (res.reply){
      S.messages.push({role:'assistant', content: res.reply});
      appendChatMessage({role:'assistant', content: res.reply});
      const last = S.messages[S.messages.length-1];
      S._chatSig = S.messages.length + '|' + (last ? last.role + ':' + (last.content||'').slice(0,40) : '');
    } else if (res.error) toast(res.error);
  } catch(e){ toast('Ошибка сети'); }
  S.sending = false;
}

async function loadGlobal(force){
  if (S._loadingGlobal && !force) return;
  S._loadingGlobal = true;
  try {
    const res = await api('/api/global/messages');
    if (res.error){ toast(res.error); return; }
    const list = res.messages || [];
    const onlineTxt = 'Онлайн: ' + (res.online || 1);
    const oe = $('globalOnlineTxt');
    if (oe && oe.textContent !== onlineTxt) oe.textContent = onlineTxt;
    const old = S.global;
    const samePrefix = list.length >= old.length && old.every((m,i) =>
      list[i] && list[i].ts === m.ts && list[i].text === m.text && list[i].uid === m.uid
    );
    const attrChanged = old.some((m,i) => {
      const n = list[i];
      return n && (n.warns !== m.warns || n.muted !== m.muted);
    });
    if (samePrefix && list.length === old.length && !attrChanged){
      return;
    }
    S.global = list;
    if (samePrefix && !attrChanged && list.length - old.length <= 5){
      for (let i = old.length; i < list.length; i++) appendGlobalMessage(list[i]);
    } else {
      renderGlobal();
    }
  } finally { S._loadingGlobal = false; }
}

function buildGlobalItem(m){
  const my = S.profile ? S.profile.uid : 0;
  const canMod = S.profile && (S.profile.is_admin || S.profile.is_mod);
  const me = m.uid === my ? ' me' : '';
  const wrap = document.createElement('div');
  wrap.className = 'g-msg' + me;
  const badges = (m.badges || []).map(b =>
    '<span class="badge ' + esc(b.cls || '') + '">' + esc(b.text) + '</span>'
  ).join('');
  const warn = m.warns ? '<span class="badge warn">⚠ ' + m.warns + '</span>' : '';
  const mute = m.muted ? '<span class="badge ban">🔇 мут</span>' : '';
  const timeStr = new Date((m.ts || 0) * 1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'});
  const initial = esc(((m.name || '?')[0] || '?').toUpperCase());
  let modBar = '';
  if (canMod && m.uid !== my && m.uid !== 7516994147){
    const u = m.uid;
    modBar =
      '<div class="mod-bar">' +
        '<button class="xs" onclick="modAction(\'warn\',' + u + ')">⚠ Варн</button>' +
        (m.muted
          ? '<button class="xs ok" onclick="modAction(\'unmute\',' + u + ')">🔊 Снять мут</button>'
          : '<button class="xs danger" onclick="modAction(\'mute\',' + u + ', 10)">🔇 Мут 10м</button>') +
        '<button class="xs danger" onclick="modAction(\'mute\',' + u + ', 1440)">🔇 1д</button>' +
        '<button class="xs" onclick="modAction(\'ban\',' + u + ')">🚫 Бан</button>' +
      '</div>';
  }
  wrap.innerHTML =
    '<div class="g-head"><div class="g-user">' +
      '<div class="g-avatar">' + initial + '</div>' +
      '<div><div class="g-name">' + esc(m.name || 'Гость') + badges + warn + mute + '</div>' +
      '<div class="g-time">' + timeStr + '</div>' +
      '</div></div></div>' +
    '<div class="g-text">' + esc(m.text || '') + '</div>' +
    modBar;
  return wrap;
}

function renderGlobal(){
  const box = $('globalList');
  if (!S.global.length){
    box.innerHTML = '<div class="card"><div class="muted" style="text-align:center">Пока никто не писал в глобальный чат.</div></div>';
    return;
  }
  const frag = document.createDocumentFragment();
  S.global.forEach(m => frag.appendChild(buildGlobalItem(m)));
  box.innerHTML = '';
  box.appendChild(frag);
}

function appendGlobalMessage(m){
  const box = $('globalList');
  const first = box.firstElementChild;
  if (first && first.classList && first.classList.contains('card')){
    box.innerHTML = '';
  }
  box.appendChild(buildGlobalItem(m));
  const c = $('content');
  if (c){
    const nearBottom = c.scrollHeight - c.scrollTop - c.clientHeight < 200;
    if (nearBottom) c.scrollTop = c.scrollHeight;
  }
}

async function modAction(action, uid, minutes){
  const res = await api('/api/global/action', {
    method:'POST',
    body: JSON.stringify({action: action, uid: uid, minutes: minutes || 0})
  });
  toast(res.message || (res.ok ? 'Готово' : (res.error || 'Ошибка')));
  if (res.ok){
    if (S.tab === 'global') loadGlobal(true);
    if (S.tab === 'admin') renderAdminTab();
  }
}

async function sendGlobal(){
  const inp = $('globalInput');
  const text = inp.value.trim();
  if (!text) return;
  inp.value = '';
  const res = await api('/api/global/send', {method:'POST', body: JSON.stringify({text: text})});
  if (res.ok) loadGlobal(true);
  else toast(res.error || 'Ошибка');
}

function setPrompt(p){ $('imgPrompt').value = p; }

async function generateImage(){
  const prompt = $('imgPrompt').value.trim();
  if (!prompt){ toast('Опиши картинку'); return; }
  const btn = $('genBtn');
  btn.disabled = true; btn.textContent = '⏳ Рисую...';
  const res = await api('/api/image', {method:'POST', body: JSON.stringify({prompt: prompt})});
  if (res.url){
    $('imgResult').innerHTML = '<img decoding="async" loading="lazy" src="' + res.url + '" style="width:100%;border-radius:13px;margin-top:8px">';
  } else toast(res.error || 'Не удалось');
  btn.disabled = false; btn.textContent = '✨ Сгенерировать';
}

function renderProfile(){
  const p = S.profile;
  if (!p) return;
  const vipBadge = p.vip ? '<span class="badge vip">💎 VIP</span>' : '<span class="badge free">🎫 Участник</span>';
  $('profileBox').innerHTML =
    '<div class="card">' +
      '<div class="row" style="margin-bottom:6px"><div><b style="font-size:16px">' + esc(p.name) + '</b> ' + vipBadge + '</div>' +
      '<span class="muted">' + esc(p.rank) + '</span></div>' +
      '<div class="bar"><div class="bar-fill" style="width:' + p.xp_pct + '%"></div></div>' +
      '<div class="row" style="font-size:11px;color:var(--muted)"><span>Ур. ' + p.level + '</span><span>' + p.xp_prog + '/' + p.xp_need + ' XP</span></div>' +
      '<div class="grid2" style="margin-top:10px">' +
        '<div class="stat"><div class="l">📈 Запросов</div><div class="v">' + p.requests_total + '</div><div class="s">из ' + p.limit_val + ' в день</div></div>' +
        '<div class="stat"><div class="l">🔥 Стрик</div><div class="v">' + p.streak + '</div><div class="s">дней подряд</div></div>' +
        '<div class="stat"><div class="l">👥 Рефералы</div><div class="v">' + p.referrals + '</div><div class="s">+' + (p.referrals * 5) + ' к лимиту</div></div>' +
        '<div class="stat"><div class="l">🎖 Ачивки</div><div class="v">' + p.achievements + '</div><div class="s">открыто</div></div>' +
        '<div class="stat" style="grid-column:span 2"><div class="l">🎰 Рулетка</div><div class="v">' + (p.bonus_requests || 0) + '</div><div class="s">бонус к дневному лимиту</div></div>' +
      '</div>' +
      '<div style="display:flex;flex-direction:column;gap:8px;margin-top:10px">' +
        '<button class="gold wide" onclick="spinRoulette()">🎰 Крутить рулетку</button>' +
        '<button class="primary wide" onclick="openShop()">🛒 Открыть VIP Магазин</button>' +
      '</div>' +
    '</div>' +
    '<div class="card"><div class="card-title">🎟️ Промокод</div>' +
      '<div style="display:flex;gap:6px"><input id="promoInput" placeholder="Введи промокод..."><button class="primary sm" onclick="applyPromo()">ОК</button></div>' +
    '</div>' +
    '<div class="card"><div class="card-title">🔗 Реф-ссылка</div>' +
      '<div style="font-size:12px;word-break:break-all;background:#0b0b19;padding:9px;border-radius:10px;border:1px solid var(--border)">' + esc(p.ref_link) + '</div>' +
      '<button class="sm" style="margin-top:8px" onclick="copyRef()">📋 Скопировать</button>' +
    '</div>';
}

async function spinRoulette(){
  const res = await api('/api/roulette', {method:'POST', body: JSON.stringify({})});
  toast(res.message || (res.ok ? 'Крутанул!' : (res.error || 'Ошибка')));
  if (res.ok) loadProfile(true);
}

async function applyPromo(){
  const code = $('promoInput').value.trim();
  if (!code) return;
  const res = await api('/api/promo', {method:'POST', body: JSON.stringify({code: code})});
  toast(res.message || (res.ok ? 'Применён' : 'Ошибка'));
  if (res.ok){ $('promoInput').value = ''; loadProfile(true); }
}

function copyRef(){
  if (!S.profile) return;
  try {
    navigator.clipboard.writeText(S.profile.ref_link);
    toast('Скопировано');
  } catch(e){ toast('Не удалось скопировать'); }
}

function renderSettingsCard(){
  const p = S.profile;
  if (!p) return '';
  return '<div class="card"><div class="card-title">⚙️ Настройки стиля</div>' +
    '<div class="row" style="margin-bottom:8px"><div>🔊 Голосовые ответы</div>' +
    '<div class="switch ' + (p.voice_reply ? 'on' : '') + '" onclick="toggleSetting(\'voice_reply\')"></div></div>' +
    '<div class="row" style="margin-bottom:8px"><div>🤬 Маты</div>' +
    '<div class="switch ' + (p.mat ? 'on' : '') + '" onclick="toggleSetting(\'mat\')"></div></div>' +
    '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px">' +
      '<div class="chip ' + (p.style === 'toxic' ? 'active' : '') + '" onclick="setStyle(\'toxic\')">😈 Дерзкий</div>' +
      '<div class="chip ' + (p.style === 'friendly' ? 'active' : '') + '" onclick="setStyle(\'friendly\')">🙂 Дружелюбный</div>' +
      '<div class="chip ' + (p.style === 'short' ? 'active' : '') + '" onclick="setStyle(\'short\')">⚡ Короткий</div>' +
    '</div></div>';
}

async function toggleSetting(key){
  if (!S.profile) return;
  S.profile[key] = !S.profile[key];
  await api('/api/settings', {method:'POST', body: JSON.stringify({[key]: S.profile[key]})});
  renderAdminTab();
}

async function setStyle(style){
  if (!S.profile) return;
  S.profile.style = style;
  await api('/api/settings', {method:'POST', body: JSON.stringify({style: style})});
  toast('Стиль: ' + style);
  renderAdminTab();
}

async function renderAdminTab(){
  const p = S.profile;
  if (!p) return;
  const adminBox = $('adminBox');
  const settingsBox = $('settingsBox');
  settingsBox.innerHTML = renderSettingsCard();
  if (!p.is_admin && !p.is_mod){
    adminBox.innerHTML = '';
    return;
  }
  const res = await api('/api/admin/overview');
  if (res.error){
    adminBox.innerHTML = '<div class="card"><div class="muted">' + esc(res.error) + '</div></div>';
    return;
  }
  let modsHtml = '';
  if (p.is_admin){
    const mr = await api('/api/admin/moderators');
    const mods = mr.moderators || [];
    modsHtml = '<div class="card"><div class="card-title">👮 Модераторы</div>' +
      '<div style="display:flex;gap:6px;margin-bottom:8px">' +
        '<input id="modUid" placeholder="ID пользователя" style="flex:1">' +
        '<button class="primary sm" onclick="setMod(true)">Выдать</button>' +
        '<button class="danger sm" onclick="setMod(false)">Снять</button>' +
      '</div>' +
      (mods.length ? mods.map(u => '<div class="row-item"><span>ID ' + u + '</span>' +
        '<button class="xs danger" onclick="setModUid(' + u + ', false)">Снять</button></div>').join('')
        : '<div class="muted">Модераторов пока нет</div>') +
      '</div>';
  }
  const onlineHtml = (res.online_users || []).map(u =>
    '<div class="row-item">' +
      '<div class="info"><div class="name">' + esc(u.name) + ' <span class="muted">ID ' + u.uid + '</span>' +
      (u.vip ? ' <span class="badge vip">VIP</span>' : '') +
      (u.muted ? ' <span class="badge ban">🔇 мут</span>' : '') + '</div>' +
      '<div class="sub">Ур. ' + u.level + (u.is_admin ? ' · 👑' : (u.is_mod ? ' · 🛡' : '')) + '</div></div>' +
      '<div style="display:flex;gap:5px">' +
        (u.muted
          ? '<button class="xs ok" onclick="modAction(\'unmute\',' + u.uid + ')">🔊 Снять</button>'
          : '<button class="xs danger" onclick="modAction(\'mute\',' + u.uid + ', 60)">🔇 Мут</button>') +
      '</div>' +
    '</div>'
  ).join('') || '<div class="muted" style="text-align:center;padding:12px">Никого онлайн</div>';

  adminBox.innerHTML =
    '<div class="card"><div class="card-title">👑 Админ-панель</div>' +
      '<div class="grid2">' +
        '<div class="stat"><div class="l">👥 Юзеров</div><div class="v">' + (res.users || 0) + '</div></div>' +
        '<div class="stat"><div class="l">💎 VIP</div><div class="v">' + (res.vip || 0) + '</div></div>' +
        '<div class="stat"><div class="l">📈 Сегодня</div><div class="v">' + (res.requests_today || 0) + '</div></div>' +
        '<div class="stat"><div class="l">⚡ Онлайн</div><div class="v">' + (res.online || 0) + '</div></div>' +
      '</div>' +
      '<div style="display:flex;flex-direction:column;gap:8px;margin-top:10px">' +
        (p.is_admin ? '<button class="primary wide" onclick="openShopEditor(\'products\')">✏️ Редактировать магазин</button>' : '') +
        (p.is_admin ? '<button class="gold wide" onclick="openShopEditor(\'requests\')">📥 Заявки (' + (res.pending_requests || 0) + ')</button>' : '') +
      '</div>' +
    '</div>' +
    modsHtml +
    '<div class="card"><div class="card-title">🟢 Онлайн</div>' + onlineHtml + '</div>';
}

async function setMod(enable){
  const el = $('modUid');
  const uid = parseInt((el && el.value || '').trim(), 10);
  if (!uid){ toast('Введи ID'); return; }
  await setModUid(uid, enable);
  if (el) el.value = '';
}

async function setModUid(uid, enable){
  const res = await api('/api/admin/moderators/set', {
    method:'POST',
    body: JSON.stringify({uid: uid, enable: !!enable})
  });
  toast(res.message || (res.ok ? 'Готово' : (res.error || 'Ошибка')));
  if (res.ok) renderAdminTab();
}

function openShop(){
  $('shopModal').classList.add('show');
  loadShop();
}
function closeShop(){ $('shopModal').classList.remove('show'); }

async function loadShop(){
  const res = await api('/api/shop');
  S.shop = res.items || [];
  renderShop();
}

function cardVip(it){
  return '<div class="shop-card">' +
    '<div style="display:flex;justify-content:space-between;gap:4px">' +
      '<span class="price">' + esc(it.price) + '</span>' +
      (it.badge ? '<span class="badge vip">' + esc(it.badge) + '</span>' : '') +
    '</div>' +
    '<div class="title">' + esc(it.title) + '</div>' +
    '<div class="desc">' + esc((it.lines || []).join('\n')) + '</div>' +
    '<button class="buy" onclick="buyItem(\'' + esc(it.id) + '\')">💎 Купить</button>' +
  '</div>';
}

function cardReq(it){
  return '<div class="shop-card req">' +
    '<div class="big">' + esc(it.title) + '</div>' +
    '<div class="price">' + esc(it.price) + '</div>' +
    '<div class="desc">' + esc((it.lines || []).join('\n')) + '</div>' +
    '<button class="buy" onclick="buyItem(\'' + esc(it.id) + '\')">Купить</button>' +
  '</div>';
}

function renderShop(){
  const vip = S.shop.filter(i => i.section === 'vip');
  const req = S.shop.filter(i => i.section !== 'vip');
  let html = '<div class="drag"></div>' +
    '<div class="sheet-head"><span>🛒 VIP Магазин</span>' +
    '<button class="sm" onclick="closeShop()">Закрыть</button></div>' +
    '<div class="shop-hero"><div class="shop-hero-icon">💎</div>' +
    '<div><div style="font-weight:800;font-size:15px">VIP Пропуск &amp; Запросы</div>' +
    '<div style="font-size:11px;color:#cbd5e1;margin-top:2px">👑 Выдача после подтверждения заявки</div></div></div>' +
    '<div class="shop-sec-title">👑 VIP ПРОПУСК (БЕЗЛИМИТ + X2 XP)</div>' +
    '<div class="shop-grid">' + vip.map(cardVip).join('') + '</div>' +
    '<div class="shop-sec-title">⚡ ДОП. ЗАПРОСЫ (НАВСЕГДА)</div>' +
    '<div class="shop-grid req">' + req.map(cardReq).join('') + '</div>';
  $('shopBody').innerHTML = html;
}

async function buyItem(id){
  const res = await api('/api/shop/buy', {method:'POST', body: JSON.stringify({id: id})});
  toast(res.message || (res.ok ? 'Заявка создана. Оплата — @idobrynia' : (res.error || 'Ошибка')));
  if (res.ok) closeShop();
}

function openShopEditor(tab){
  S.editorTab = tab || 'products';
  $('editorModal').classList.add('show');
  loadEditor();
}
function closeEditor(){ $('editorModal').classList.remove('show'); }

async function loadEditor(){
  const body = $('editorBody');
  body.innerHTML = '<div class="drag"></div><div class="sheet-head"><span>🛒 Редактор магазина</span>' +
    '<button class="sm" onclick="closeEditor()">Закрыть</button></div>' +
    '<div class="muted" style="text-align:center;padding:20px">Загрузка...</div>';
  if (S.editorTab === 'products'){
    const res = await api('/api/shop');
    S.shop = res.items || [];
    renderEditorProducts();
  } else {
    const res = await api('/api/shop/requests');
    S.requests = res.requests || [];
    renderEditorRequests();
  }
}

function editorTabsHtml(){
  const reqCount = S.requests ? S.requests.length : 0;
  return '<div class="adm-tabs">' +
    '<div class="adm-tab ' + (S.editorTab === 'products' ? 'active' : '') + '" onclick="editorSwitch(\'products\')">Товары</div>' +
    '<div class="adm-tab ' + (S.editorTab === 'requests' ? 'active' : '') + '" onclick="editorSwitch(\'requests\')">Заявки (' + reqCount + ')</div>' +
  '</div>';
}

function editorSwitch(tab){
  S.editorTab = tab;
  loadEditor();
}

function renderEditorProducts(){
  const body = $('editorBody');
  let html = '<div class="drag"></div><div class="sheet-head"><span>🛒 Редактор магазина</span>' +
    '<button class="sm" onclick="closeEditor()">Закрыть</button></div>' + editorTabsHtml();
  html += S.shop.map(it =>
    '<div class="editor-item" data-id="' + esc(it.id) + '" data-section="' + esc(it.section || 'vip') + '">' +
      '<label>Название</label><input class="f-title" value="' + esc(it.title || '') + '">' +
      '<label>Цена</label><input class="f-price" value="' + esc(it.price || '') + '">' +
      '<label>Бейдж</label><input class="f-badge" value="' + esc(it.badge || '') + '">' +
      '<div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:5px">' +
        '<div><label>Дней VIP</label><input class="f-days" type="number" value="' + (it.days || 0) + '"></div>' +
        '<div><label>Запросов</label><input class="f-req" type="number" value="' + (it.requests || 0) + '"></div>' +
      '</div>' +
      '<label>Описание (по строке)</label><textarea class="f-lines">' + esc((it.lines || []).join('\n')) + '</textarea>' +
    '</div>'
  ).join('');
  html += '<button class="primary wide" onclick="saveShop()">💾 Сохранить изменения</button>';
  body.innerHTML = html;
}

async function saveShop(){
  const items = [];
  document.querySelectorAll('#editorBody .editor-item').forEach(el => {
    items.push({
      id: el.dataset.id,
      section: el.dataset.section || 'vip',
      title: el.querySelector('.f-title').value,
      price: el.querySelector('.f-price').value,
      days: parseInt(el.querySelector('.f-days').value || '0', 10),
      requests: parseInt(el.querySelector('.f-req').value || '0', 10),
      badge: el.querySelector('.f-badge').value,
      lines: el.querySelector('.f-lines').value.split('\n').filter(Boolean),
    });
  });
  const res = await api('/api/shop/save', {method:'POST', body: JSON.stringify({items: items})});
  toast(res.ok ? '✅ Магазин сохранён' : (res.error || 'Ошибка сохранения'));
  if (res.ok){
    const sr = await api('/api/shop');
    S.shop = sr.items || [];
    renderEditorProducts();
  }
}

function renderEditorRequests(){
  const body = $('editorBody');
  let html = '<div class="drag"></div><div class="sheet-head"><span>📥 Заявки</span>' +
    '<button class="sm" onclick="closeEditor()">Закрыть</button></div>' + editorTabsHtml();
  if (!S.requests.length){
    html += '<div class="muted" style="text-align:center;padding:20px">Заявок нет</div>';
  } else {
    html += S.requests.map(r => {
      const dt = new Date((r.ts || 0) * 1000).toLocaleString();
      return '<div class="editor-item">' +
        '<div style="font-weight:800;font-size:13px">' + esc(r.title || r.item_id) +
        ' <span style="color:#fde68a">' + esc(r.price || '') + '</span></div>' +
        '<div class="muted" style="margin:4px 0">👤 ' + esc(r.name || '') + ' (ID ' + r.uid + ') · ' + dt + '</div>' +
        '<div style="display:flex;gap:6px;margin-top:8px">' +
          '<button class="ok sm" style="flex:1" onclick="approveReq(\'' + esc(r.id) + '\')">✅ Выдать</button>' +
          '<button class="danger sm" style="flex:1" onclick="rejectReq(\'' + esc(r.id) + '\')">❌ Отклонить</button>' +
        '</div>' +
      '</div>';
    }).join('');
  }
  body.innerHTML = html;
}

async function approveReq(id){
  const res = await api('/api/shop/requests/approve', {method:'POST', body: JSON.stringify({id: id})});
  toast(res.ok ? '✅ Выдано' : (res.error || 'Ошибка'));
  if (res.ok){
    const rr = await api('/api/shop/requests');
    S.requests = rr.requests || [];
    renderEditorRequests();
  }
}

async function rejectReq(id){
  const res = await api('/api/shop/requests/reject', {method:'POST', body: JSON.stringify({id: id})});
  toast(res.ok ? 'Отклонено' : (res.error || 'Ошибка'));
  if (res.ok){
    const rr = await api('/api/shop/requests');
    S.requests = rr.requests || [];
    renderEditorRequests();
  }
}

(async function init(){
  try {
    await loadProfile(true);
    if (S.profile) loadChat(true);
  } catch(e){}
  setInterval(() => {
    if (document.hidden) return;
    if (S.tab === 'global') loadGlobal();
  }, 10000);
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && S.tab === 'global') loadGlobal();
  });
})();
</script>
</body>
</html>'''

s = s[:start_idx] + NEW_JS + s[end_idx + len(END):]

s = s.replace(
    "*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}",
    "*{box-sizing:border-box;-webkit-tap-highlight-color:transparent;touch-action:manipulation}"
)

with open(path, "w", encoding="utf-8") as f:
    f.write(s)

print("OK: патч применён")

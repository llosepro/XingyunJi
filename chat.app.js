/* ============================================================
 * 星云纪 前端逻辑（MySQL 持久化版）
 * 会话 / 消息 / 长期记忆 / 每任务专属性格 均经 FastAPI 落库。
 * 由 chat.html 直接加载。
 * ============================================================ */

const chat = document.getElementById('chat');
const input = document.getElementById('input');
const sendBtn = document.getElementById('send');
const summaryBox = document.getElementById('summary-box');

// 经 http(s) 打开（含手机访问 http://电脑IP:8888）时用当前主机同源地址；
// 双击本地文件(file://)打开时回退到本机后端端口。
const API_BASE = (location.protocol === 'http:' || location.protocol === 'https:')
  ? location.origin
  : 'http://localhost:8888';

// 让移动端安全区（底部手势条）生效
// 设置移动端的显示宽度，让窄屏设备使用相应布局。
(function patchViewport() {
  let m = document.querySelector('meta[name="viewport"]');
  if (!m) {
    m = document.createElement('meta');
    m.name = 'viewport';
    document.head.appendChild(m);
  }
  m.setAttribute('content',
    'width=device-width, initial-scale=1.0, maximum-scale=1.0, viewport-fit=cover');
})();

let mode = 'auto';
let sending = false;

// ============ 业务数据保存在 MySQL，localStorage 仅用于兼容旧版迁移 ============
// 把当前任务编号写到网址片段，方便刷新后重新打开；不会把聊天正文写进网址。
function rememberTask(id) {
  try {
    window.history.replaceState(null, '', id ? '#task=' + encodeURIComponent(id) : '#');
  } catch (err) { console.warn('无法更新当前任务地址', err); }
}
const CONV_KEY = 'hasaki_conversations_v1';       // 旧版 localStorage 数据（迁移用，保留不删）
const MIG_KEY = 'hasaki_migrated_db_v1';          // 迁移完成标记
const OLD_HIST_KEY = 'ai_history';
const OLD_SUM_KEY = 'ai_summary';

let conversations = [];
let currentId = null;
let history = [];        // 当前会话的问答对 [{user, ai}]
let summary = '';        // 当前会话长期记忆
let personaNote = '';    // 当前任务专属性格（后端按 conv_id 注入）

// 在浏览器生成临时会话编号，创建和发送时使用同一个编号。
function uid() {
  return 'c_' + Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
}

// 从第一条消息提取短标题，便于在侧栏识别任务。
function titleFrom(text) {
  const t = String(text || '').replace(/\s+/g, ' ').trim();
  if (!t) return '新工作任务';
  return t.length > 24 ? t.slice(0, 24) + '…' : t;
}

// 按当前编号查找任务，避免修改其他会话。
function currentConv() {
  return conversations.find(c => c.id === currentId) || null;
}

// 统一 fetch JSON 封装
// 统一发送普通 JSON 请求，解析错误说明；流式问答另用 send。
async function api(path, options = {}) {
  const opts = Object.assign({ headers: {} }, options);
  if (opts.body && typeof opts.body !== 'string') {
    opts.body = JSON.stringify(opts.body);
  }
  if (opts.body) opts.headers['Content-Type'] = 'application/json; charset=utf-8';
  const resp = await fetch(API_BASE + path, opts);
  if (!resp.ok) {
    let detail = '';
    try { detail = (await resp.json()).detail || ''; } catch (e) { /* 非 JSON 错误页 */ }
    throw new Error('HTTP ' + resp.status + (detail ? ' ' + String(detail).slice(0, 160) : ''));
  }
  if (resp.status === 204) return null;
  return resp.json();
}

// 后端分行消息（user/assistant 各一行）配对成 {user, ai} 轮次
// 数据库按角色逐条存储，页面把相邻提问和回答配成一轮并保留模型名。
function pairMessages(msgs) {
  const pairs = [];
  let open = null;
  (msgs || []).forEach(m => {
    const content = m.content || '';
    if (m.role === 'user') {
      open = { user: content, ai: '', created_at: m.created_at };
      pairs.push(open);
    } else {
      if (!open || open.ai) {
        open = { user: '', ai: content };
        pairs.push(open);
      } else {
        open.ai = content;
      }
      open.model = m.model || null;
    }
  });
  return pairs;
}

// ============ 旧 localStorage 数据一次性迁移到 MySQL（幂等） ============
// 仅读取旧浏览器记录进行迁移，后端确认成功后才标记已完成。
async function migrateLocalIfNeeded() {
  let storage;
  try {
    storage = window.localStorage;
    if (storage.getItem(MIG_KEY) === '1') return;
  } catch { return; } // 禁用浏览器存储时仍然正常访问 MySQL
  const raw = storage.getItem(CONV_KEY);
  const list = JSON.parse(raw || '[]');
  if (!Array.isArray(list)) throw new Error('旧会话格式错误');
  if (!list.length) {
    const history = JSON.parse(storage.getItem(OLD_HIST_KEY) || '[]');
    const summary = storage.getItem(OLD_SUM_KEY) || '';
    if (!Array.isArray(history)) throw new Error('旧消息格式错误');
    if (!history.length && !summary) return;
    list.push({title: history.length ? titleFrom(history[0].user) : '长期记忆', history, summary});
  }
  // 没有 ID 的旧版会话在网络中断后仍以同一 ID 重试。
  const pending = MIG_KEY + '_pending';
  const ids = JSON.parse(storage.getItem(pending) || '{}');
  const payload = list.map((c, i) => {
    if (c.history != null && !Array.isArray(c.history)) throw new Error('旧消息格式错误');
    return {
      id: c.id || (ids[i] ||= uid()), title: c.title || '新工作任务',
      summary: c.summary || '', persona_note: c.persona_note || c.personaNote || '',
      created_at: c.createdAt || c.created_at || Date.now(),
      updated_at: c.updatedAt || c.updated_at || Date.now(), history: c.history || []
    };
  });
  if (Object.keys(ids).length) storage.setItem(pending, JSON.stringify(ids));
  const result = await api('/api/conversations/import', {
    method: 'POST', body: {conversations: payload}
  });
  if (!result.ok || result.conversations !== payload.length) throw new Error('迁移未确认');
  storage.setItem(MIG_KEY, '1');
  storage.removeItem(pending);
}

// ============ 会话列表 ============
// 仅加载侧栏所需的任务列表，打开任务时再取完整消息。
async function loadConversations() {
  const data = await api('/api/conversations');
  conversations = Array.isArray(data.conversations) ? data.conversations : [];
}

// 旧链接无效时，选取最近更新的任务。
function pickLatestId() {
  if (!conversations.length) return null;
  return [...conversations].sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0))[0].id;
}

// 按最后活动时间整理和展示任务，突出当前打开的会话。
function renderSidebar() {
  const box = document.getElementById('conv-list');
  if (!box) return;
  box.innerHTML = '';

  if (!conversations.length) {
    const empty = document.createElement('div');
    empty.className = 'sidebar-empty';
    empty.textContent = '还没有历史任务';
    box.appendChild(empty);
    return;
  }

  const dayStart = t => { const d = new Date(t); d.setHours(0, 0, 0, 0); return d.getTime(); };
  const today = dayStart(Date.now());
  const yesterday = today - 86400000;
  let lastLabel = '';

  const sorted = [...conversations].sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
  sorted.forEach(c => {
    const ts = c.updated_at || Date.now();
    const label = ts >= today ? '今天' : (ts >= yesterday ? '昨天' : '更早');
    if (label !== lastLabel) {
      const g = document.createElement('div');
      g.className = 'conv-group-label';
      g.textContent = label;
      box.appendChild(g);
      lastLabel = label;
    }

    const item = document.createElement('div');
    item.className = 'conv-item' + (c.id === currentId ? ' active' : '');
    item.dataset.id = c.id;
    item.onclick = () => switchConversation(c.id);

    const title = document.createElement('span');
    title.className = 'conv-title';
    title.textContent = c.title || '新工作任务';
    title.title = c.title || '新工作任务';

    const actions = document.createElement('span');
    actions.className = 'conv-actions';

    const btnRename = document.createElement('button');
    btnRename.className = 'conv-act';
    btnRename.textContent = '改名';
    btnRename.title = '重命名';
    btnRename.onclick = (e) => { e.stopPropagation(); startRename(c.id); };

    const btnDelete = document.createElement('button');
    btnDelete.className = 'conv-act';
    btnDelete.textContent = '删除';
    btnDelete.title = '删除该任务';
    btnDelete.onclick = (e) => { e.stopPropagation(); deleteConversation(c.id); };

    actions.appendChild(btnRename);
    actions.appendChild(btnDelete);
    item.appendChild(title);
    item.appendChild(actions);
    box.appendChild(item);
  });
}

// 把任务标题临时换成输入框，提交后同步后端。
function startRename(id) {
  const item = document.querySelector('.conv-item[data-id="' + id + '"]');
  const c = conversations.find(x => x.id === id);
  if (!item || !c) return;
  const titleEl = item.querySelector('.conv-title');
  const edit = document.createElement('input');
  edit.className = 'conv-edit-input';
  edit.value = (c.title === '新工作任务') ? '' : (c.title || '');
  edit.placeholder = '任务名称';
  titleEl.replaceWith(edit);
  edit.focus();
  edit.select();

  let done = false;
  // 统一处理按键和失焦产生的编辑结果。
  const finish = async (save) => {
    if (done) return;
    done = true;
    if (save) {
      const v = edit.value.trim();
      const oldTitle = c.title;
      const next = v || (history.length ? titleFrom(history[0].user) : '新工作任务');
      c.title = next;
      renderSidebar();
      try {
        await api('/api/conversations/' + encodeURIComponent(id), {
          method: 'PATCH',
          body: { title: next }
        });
      } catch (e) {
        c.title = oldTitle;
        renderSidebar();
        toast('改名失败：' + e.message);
      }
    } else {
      renderSidebar();
    }
  };
  edit.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); finish(true); }
    else if (e.key === 'Escape') { finish(false); }
  });
  edit.addEventListener('blur', () => finish(true));
}

// 删除整个任务，若删除的是当前任务则切换到其他任务。
async function deleteConversation(id) {
  if (sending) { toast('云云正在回复中，请稍候再删除任务'); return; }
  const c = conversations.find(x => x.id === id);
  if (!c) return;
  if (!confirm('确定删除任务「' + (c.title || '新工作任务') + '」吗？\n该任务的对话、记忆和专属性格会从数据库永久删除，且无法恢复。')) return;

  clearReflectTimer();
  const wasCurrent = (id === currentId);
  try {
    await api('/api/conversations/' + encodeURIComponent(id), { method: 'DELETE' });
  } catch (e) {
    toast('删除失败：' + e.message);
    return;
  }
  conversations = conversations.filter(x => x.id !== id);

  if (wasCurrent) {
    if (conversations.length) {
      await openConversation(pickLatestId());
    } else {
      await createAndOpenNew();
    }
  }
  renderSidebar();
}

// 切换任务前处理尚未提交的记忆整理请求。
async function switchConversation(id) {
  if (id === currentId) { closeSidebar(); return; }
  if (sending) { toast('云云正在回复中，请稍候再切换任务'); return; }
  flushReflect(); // 切走前把该任务待整理的记忆/性格立即提交
  closeSidebar();
  await openConversation(id);
  input.focus();
}

// 建立新任务；当前已经是空白任务时避免重复创建。
async function newTask() {
  if (sending) { toast('云云正在回复中，请稍候再新建任务'); return; }
  // 当前已经是没有内容的新任务时，不重复创建空条目
  if (currentId && history.length === 0 && !summary) {
    loadCurrentIntoView();
    closeSidebar();
    input.focus();
    return;
  }
  flushReflect();
  await createAndOpenNew();
  closeSidebar();
  input.focus();
}

// 在窄屏上切换任务侧栏的显示状态。
function toggleSidebar() { document.body.classList.toggle('sidebar-open'); }
// 关闭覆盖在聊天区上的侧栏。
function closeSidebar() { document.body.classList.remove('sidebar-open'); }

// 打开某个会话：拉取会话信息 + 全量消息并重建视图
// 按编号读取会话；晚到的旧响应不能覆盖刚切换的新页面。
async function openConversation(id) {
  currentId = id;
  rememberTask(id);

  history = [];
  summary = '';
  personaNote = '';
  loadCurrentIntoView();

  if (!id) { renderSidebar(); return; }

  try {
    const data = await api('/api/conversations/' + encodeURIComponent(id));
    if (id !== currentId) return;
    summary = data.conversation.summary || '';
    personaNote = data.conversation.persona_note || '';
    history = pairMessages(data.messages);
    const c = conversations.find(x => x.id === id);
    if (c) {
      c.title = data.conversation.title;
      c.summary = summary;
      c.persona_note = personaNote;
      c.updated_at = data.conversation.updated_at;
    }
    loadCurrentIntoView();
    setMood(data.mood, history.at(-1)?.created_at);
    renderSidebar();
  } catch (e) {
    if (id !== currentId) return;
    summary = '';
    personaNote = '';
    loadCurrentIntoView();
    toast('加载任务记录失败：' + e.message);
  }
}

// 先准备空白任务的界面，再向后端登记会话。
async function createAndOpenNew() {
  const now = Date.now();
  const n = {
    id: uid(), title: '新工作任务', summary: '', persona_note: '',
    created_at: now, updated_at: now
  };
  conversations.unshift(n);
  currentId = n.id;
  rememberTask(n.id);
  history = [];
  summary = '';
  personaNote = '';
  try {
    await api('/api/conversations', {
      method: 'POST',
      body: {
        id: n.id, title: n.title,
        created_at: n.created_at, updated_at: n.updated_at
      }
    });
  } catch (e) {
    console.warn('会话创建落库失败（回答仍可继续，稍后会兜底创建）：', e);
  }
  loadCurrentIntoView();
  renderSidebar();
}

// 根据当前 history/summary/persona 重建聊天区
// 用当前会话的消息重建页面，空会话显示问候语。
function loadCurrentIntoView() {
  chat.querySelectorAll('.msg, .empty').forEach(n => n.remove());
  renderMemoryBox();
  setMood(null);

  if (history.length) {
    history.forEach(h => {
      if (h.user) addMsg('user', h.user);
      if (h.ai) addMsg('assistant', h.ai, h.model);
    });
    chat.scrollTop = chat.scrollHeight;
  } else {
    const div = document.createElement('div');
    div.className = 'empty';
    div.id = 'empty-state';
    div.appendChild(ui('welcome').content.cloneNode(true));
    chat.appendChild(div);
  }
}

// 显示任务摘要和专属风格，输出前转义文本。
function renderMemoryBox() {
  if (!summaryBox) return;
  const parts = [];
  if (summary) {
    parts.push('<div class="mem-line"><strong>📋 长期记忆</strong><div class="mem-text">'
      + escapeHtml(summary) + '</div></div>');
  }
  if (personaNote) {
    parts.push('<div class="persona-line"><strong>🎭 本任务专属风格</strong><div class="mem-text">'
      + escapeHtml(personaNote) + '</div></div>');
  }
  if (parts.length) {
    summaryBox.innerHTML = parts.join('');
    summaryBox.style.display = 'block';
  } else {
    summaryBox.innerHTML = '';
    summaryBox.style.display = 'none';
  }
}

// 保存本轮要使用的模型模式，同时切换选中样式。
function switchMode(m) {
  if (sending) return toast('请在回答结束后切换模式');
  mode = m;
  activity();
  document.querySelectorAll('.model-switch button').forEach(b => b.classList.remove('active'));
  const btn = document.getElementById('btn-' + m);
  if (btn) btn.classList.add('active');
}

// 心情由后端按当前任务还原。空任务和长时间无交互时恢复平静。
const ui = id => document.getElementById(id);
let moodTimer;
function setMood(value, stamp = Date.now()) {
  clearTimeout(moodTimer);
  const remaining = Number(stamp) + 1800000 - Date.now();
  const mood = value && remaining > 0 ? value : '平静';
  const tag = ui('mood');
  tag.textContent = mood;
  tag.dataset.tone = mood.includes('委屈') ? 'blue' : /开心|雀跃/.test(mood) ? 'warm' : '';
  if (mood !== '平静') moodTimer = setTimeout(() => setMood(null), Math.min(remaining,1800000));
}

function activity(text = '') {
  const hint = {auto:'自动选择模型', local:'深度思考模式', rag:'优先检索本地知识库'};
  ui('activity').textContent = text || hint[mode];
  ui('activity').classList.toggle('busy', !!text);
}

// 展示实际收到的事件，历史消息缺少过程记录时只显示已保存的模型名。
function showSteps(bubble, steps, elapsed) {
  if (!steps.length) return;
  const box = document.createElement('details');
  box.className = 'steps';
  const head = document.createElement('summary');
  head.textContent = '处理过程 · ' + elapsed + ' 秒';
  const list = document.createElement('ol');
  for (const step of steps) {
    const li = document.createElement('li');
    li.textContent = step;
    list.appendChild(li);
  }
  box.append(head, list);
  bubble.appendChild(box);
}

// 分页独立保存，避免修改当前任务时覆盖其他设备的全局设置。
const settings = ui('settings');
let memoryPage = 'task', snapshot, reading = false, editingId, original;
function values() {
  return memoryPage === 'global' ? {
    name:ui('pref-name').value.trim(), tone:ui('pref-tone').value,
    ending:ui('pref-ending').value.trim(), each:ui('pref-each').checked
  } : {summary:ui('task-summary').value.trim(), persona_note:ui('task-note').value.trim()};
}
function dirty() { return original && JSON.stringify(values()) !== original; }
function allowDiscard() { return !dirty() || confirm('放弃尚未保存的修改？'); }
function busyPanel(busy) {
  reading = busy;
  settings.querySelectorAll('button, fieldset').forEach(el => el.disabled = busy && el.id !== 'close-memory');
}
async function readPanel(page) {
  if (reading || !allowDiscard()) return;
  memoryPage = page;
  original = '';
  snapshot = null;
  const global = page === 'global';
  ui('task-tab').setAttribute('aria-pressed', String(!global));
  ui('global-tab').setAttribute('aria-pressed', String(global));
  ui('task-panel').hidden = global;
  ui('global-panel').hidden = !global;
  ui('memory-form').reset();
  busyPanel(true);
  ui('memory-status').textContent = '正在读取…';
  try {
    const data = await api(global ? '/api/preferences' : '/api/conversations/' + encodeURIComponent(editingId));
    if (global) {
      ui('pref-name').value = data.name || '';
      ui('pref-tone').value = data.tone || '';
      ui('pref-ending').value = data.ending || '';
      ui('pref-each').checked = !!data.each;
    } else {
      ui('task-summary').value = data.conversation.summary || '';
      ui('task-note').value = data.conversation.persona_note || '';
    }
    snapshot = data;
    original = JSON.stringify(values());
    ui('memory-status').textContent = '';
  } catch (err) {
    ui('memory-status').textContent = '读取失败，' + err.message;
  } finally {
    busyPanel(false);
    if (!snapshot) ui('save-memory').disabled = ui('reset-fields').disabled = true;
  }
}
ui('open-memory').onclick = () => {
  if (sending || reading || !currentId) return toast('请等当前操作完成后再打开设置');
  editingId = currentId;
  original = '';
  settings.showModal();
  readPanel('task');
};
ui('global-tab').onclick = () => readPanel('global');
ui('task-tab').onclick = () => readPanel('task');
ui('close-memory').onclick = () => {if (allowDiscard()) settings.close();};
settings.oncancel = e => { if (!allowDiscard()) e.preventDefault(); };
ui('reset-fields').onclick = () => {
  ui('memory-form').reset();
  ui('memory-status').textContent = '保存后才会清空本页设置。';
};
ui('memory-form').onsubmit = async e => {
  e.preventDefault();
  if (!snapshot || reading) return;
  if (!dirty()) return settings.close();
  const body = values();
  busyPanel(true);
  ui('memory-status').textContent = '正在保存…';
  try {
    if (memoryPage === 'global') {
      await api('/api/preferences', {method:'PUT',body});
    } else {
      body.expected_updated_at = snapshot.conversation.updated_at;
      const data = await api('/api/conversations/' + encodeURIComponent(editingId),{method:'PATCH',body});
      if (currentId === editingId) {
        summary = data.conversation.summary || '';
        personaNote = data.conversation.persona_note || '';
        Object.assign(currentConv() || {},data.conversation);
        renderMemoryBox();
      }
    }
    original = '';
    settings.close();
    toast('设置已保存，下次提问时生效');
  } catch(err) {
    ui('memory-status').textContent = '保存失败，' + err.message;
  } finally {busyPanel(false);}
};
input.oninput = () => {
  input.style.height = 'auto';
  input.style.height = input.scrollHeight + 'px';
};
chat.addEventListener('click', e => {
  const choice = e.target.closest('[data-prompt]');
  if (choice) {
    input.value = choice.dataset.prompt;
    input.oninput();
    input.focus();
  }
});

// 清除当前任务的问答和摘要，保留已设置的相处方式。
async function clearChat() {
  if (sending) { toast('云云正在回复中，请稍候再清空'); return; }
  if (!history.length && !summary) return toast('当前任务已是空白');
  if (!confirm('清空当前任务的聊天记录和摘要？专属风格与全局偏好会保留。')) return;
  const cid = currentId;
  clearReflectTimer();
  try {
    sending = true;
    const data = await api('/api/conversations/' + encodeURIComponent(cid) + '/clear', {method:'POST'});
    if (currentId !== cid) return;
    history = [];
    summary = '';
    personaNote = data.conversation.persona_note || '';
    Object.assign(currentConv() || {},data.conversation);
    loadCurrentIntoView();
    renderSidebar();
  } catch(e) { toast('未能清空，记录已保留。' + e.message); }
  finally { sending = false; }
}

// 在气泡底部显示实际生成模型，旧记录缺少模型时不猜测。
function showReplyModel(bubble, model, metrics) {
  if (!model) return;
  const label = document.createElement('div');
  label.className = 'reply-model';
  label.textContent = ({
    'deepseek-r1:7b': 'DeepSeek-R1 · 7B',
    'qwen2.5:3b': 'Qwen2.5 · 3B'
  })[model] || model;
  if (metrics?.speed) label.textContent += ' · ' + metrics.speed + ' tokens/s';
  label.title = '本条回复使用的模型';
  bubble.appendChild(label);
}

// 创建头像和消息气泡，返回气泡节点供后续流式更新。
function addMsg(role, text, model = null) {
  chat.querySelectorAll('.empty').forEach(n => n.remove());
  const div = document.createElement('div');
  div.className = 'msg ' + role;
  const avatar = document.createElement('div');
  avatar.className = 'avatar';
  avatar.textContent = role === 'user' ? '我' : '云';
  const bubble = document.createElement('div');
  bubble.className = 'bubble';
  if (role === 'assistant') {
    const content = document.createElement('div');
    content.className = 'answer-text';
    content.innerHTML = renderMarkdown(text);
    bubble.appendChild(content);
  }
  else bubble.textContent = text;
  if (role === "assistant") showReplyModel(bubble, model);
  div.appendChild(avatar);
  div.appendChild(bubble);
  chat.appendChild(div);
  chat.scrollTop = chat.scrollHeight;
  return bubble;
}

// 轻量 Markdown 渲染：先转义 HTML 防注入，再处理代码块/行内代码/加粗/标题/列表
// 对特殊字符进行转义，防止普通文本被当作标签渲染。
function escapeHtml(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}
// 处理一行内的强调和代码标记。
function inlineMd(s) {
  return s
    .replace(/`([^`\n]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
}
// 区分代码块和普通段落，生成聊天气泡内的格式化内容。
function renderMarkdown(text) {
  if (!text) return '';
  // 只渲染后端附加的来源区，正文中的任意 HTML 保持转义。
  const marker = '\n\n参考来源（搜索摘要）\n';
  const splitAt = String(text).lastIndexOf(marker);
  const footer = splitAt < 0 ? '' : String(text).slice(splitAt + marker.length);
  const sources = renderSearchSources(footer);
  const mainText = sources ? String(text).slice(0, splitAt) : String(text);
  const segments = mainText.split('```');
  let html = '';
  segments.forEach((seg, i) => {
    if (i % 2 === 1) {
      const code = seg.replace(/^[a-zA-Z0-9_+-]*\r?\n/, '');
      html += '<pre class="md-pre"><code>' + escapeHtml(code) + '</code></pre>';
      return;
    }
    const lines = escapeHtml(seg).split('\n');
    const out = [];
    for (const line of lines) {
      let m;
      if ((m = line.match(/^\s{0,3}#{1,4}\s+(.*)$/))) {
        out.push('<div class="md-h">' + inlineMd(m[1]) + '</div>');
      } else if ((m = line.match(/^\s*[-*+]\s+(.*)$/))) {
        out.push('<div class="md-li">• ' + inlineMd(m[1]) + '</div>');
      } else if ((m = line.match(/^\s*(\d+)[.、)]\s+(.*)$/))) {
        out.push('<div class="md-li">' + m[1] + '. ' + inlineMd(m[2]) + '</div>');
      } else {
        out.push(inlineMd(line));
      }
    }
    html += '<div class="md-p">' + out.join('<br>') + '</div>';
  });
  return html + sources;
}

function renderSearchSources(footer) {
  if (!footer) return '';
  const lines = footer.split('\n');
  if (lines.length % 2 || lines.length > 10) return '';
  const box = document.createElement('details');
  box.className = 'search-sources';
  const head = document.createElement('summary');
  head.textContent = '参考来源 · ' + lines.length / 2 + ' 条资料';
  box.appendChild(head);
  for (let i = 0; i < lines.length; i += 2) {
    if (!lines[i].startsWith('[' + (1 + i / 2) + '] ')) return '';
    let url;
    try { url = new URL(lines[i + 1]); } catch { return ''; }
    if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password) return '';
    const link = document.createElement('a');
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.href = url.href;
    link.textContent = lines[i] + ' · ' + url.hostname;
    box.appendChild(link);
  }
  return box.outerHTML;
}

// ============ 问答结束后异步整理“长期记忆 + 本任务性格” ============
let reflectTimer = null;
let reflectCid = null;
// 连续提问时推迟记忆整理，减少它与正在生成的回答争用模型。
function scheduleReflect(cid) {
  if (!cid) return;
  reflectCid = cid;
  clearTimeout(reflectTimer);
  // 连续对话时停顿 6 秒再整理，避免每轮都和回复抢算力
  reflectTimer = setTimeout(() => { reflectTimer = null; runReflect(cid); }, 6000);
}
// 立即处理尚未触发的定时任务，避免切换会话后遗漏更新。
function flushReflect() {
  if (reflectTimer) {
    clearTimeout(reflectTimer);
    reflectTimer = null;
    if (reflectCid) runReflect(reflectCid);
  }
}
// 取消待执行的记忆整理，避免清空任务后又发出旧请求。
function clearReflectTimer() {
  clearTimeout(reflectTimer);
  reflectTimer = null;
}
// 请求后端生成摘要与风格；只更新仍在查看的任务。
async function runReflect(cid) {
  try {
    const r = await api('/api/conversations/' + encodeURIComponent(cid) + '/reflect',
      { method: 'POST' });
    // 用户已切到别的任务时不覆盖当前视图；结果已在库里，下次打开可见
    if (cid !== currentId) return;
    if (r.summary) {
      summary = r.summary;
      const c = currentConv();
      if (c) c.summary = summary;
      renderMemoryBox();
    }
    if (r.persona_note) {
      personaNote = r.persona_note;
      const c = currentConv();
      if (c) c.persona_note = personaNote;
      renderMemoryBox();
    }
  } catch (e) {
    // 记忆整理失败不影响主对话
    console.warn('记忆整理失败：', e);
  }
}

// ============ 发送与 SSE 流式渲染 ============
// 日常助手主流程：取得问题、发送上下文、接收流式事件、更新当前会话。
async function send() {
  const text = input.value.trim();
  if (!text || sendBtn.disabled || sending) return;
  if (!currentId) { await createAndOpenNew(); }
  const cid = currentId;

  input.value = '';
  input.style.height = 'auto';
  const started = performance.now();
  const steps = [];
  activity('正在连接助手…');
  sendBtn.disabled = true;
  sending = true;

  // 首轮先乐观更新侧栏标题（后端在回答完成时也会按首问命名）
  if (history.length === 0) {
    const c0 = currentConv();
    if (c0 && (!c0.title || c0.title === '新工作任务')) {
      c0.title = titleFrom(text);
      renderSidebar();
    }
  }

  addMsg('user', text);
  const aiBubble = addMsg('assistant', '正在思考…');
  aiBubble.classList.add('loading');

  let statusEl = null, thinkBox = null, thinkContent = null, answerEl = null;
  let answerBuf = '';
  let followOutput = true;
  const trackScroll = () => {
    followOutput = chat.scrollHeight - chat.clientHeight - chat.scrollTop < 90;
  };
  chat.addEventListener('scroll', trackScroll);
  const scroll = () => { if (followOutput) chat.scrollTop = chat.scrollHeight; };
  const clearLoading = () => {
    if (!aiBubble.classList.contains('loading')) return;
    aiBubble.classList.remove('loading');
    aiBubble.replaceChildren();
  };

  // 在还没有正文时显示进度，例如检索资料或切换模型。
  const showStatus = (s) => {
    if (s && steps.at(-1) !== s) steps.push(s);
    activity(s);
    if (answerEl) return;
    clearLoading();
    if (!statusEl) {
      aiBubble.textContent = '';
      statusEl = document.createElement('div');
      statusEl.className = 'status-line';
      aiBubble.appendChild(statusEl);
    }
    statusEl.textContent = s;
    scroll();
  };

  // 首次收到思考片段时创建折叠区域，后续内容追加到同一个节点。
  const ensureThink = () => {
    if (thinkBox) return;
    activity('模型正在思考…');
    clearLoading();
    if (statusEl) { statusEl.remove(); statusEl = null; }
    thinkBox = document.createElement('details');
    thinkBox.className = 'think-box';
    thinkBox.open = true;
    const sum = document.createElement('summary');
    sum.textContent = '💭 思考过程';
    thinkContent = document.createElement('div');
    thinkContent.className = 'think-content';
    thinkBox.appendChild(sum);
    thinkBox.appendChild(thinkContent);
    aiBubble.appendChild(thinkBox);
    scroll();
  };

  // 建立正式回答容器，移除等待提示并折叠思考区域。
  const ensureAnswer = () => {
    if (answerEl) return answerEl;
    activity('正在生成回答…');
    clearLoading();
    if (statusEl) { statusEl.remove(); statusEl = null; }
    if (thinkBox) thinkBox.open = false;
    answerEl = document.createElement('div');
    answerEl.className = 'answer-text streaming';
    aiBubble.appendChild(answerEl);
    return answerEl;
  };

  const payload = {
    mode, question: text, conv_id: cid, summary, persona_note: personaNote,
    history: history.slice(-6).map(({user, ai, model, created_at}) => ({user, ai, model, created_at}))
  };

  try {
    // 发送到 fastapi_server.py 的日常问答接口。
    const resp = await fetch(API_BASE + '/api/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });

    if (!resp.ok || !resp.body) {
      const detail = await resp.text().catch(() => '');
      throw new Error('代理服务异常（HTTP ' + resp.status + '），请用桌面“AI助手启动”脚本重启。' + detail.slice(0, 120));
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';
    let metrics = null, doneAnswer = null, replyModel = null, usedTool = null, replyMood = null;

    while (true) {
      // 从网络读取字节块，缓冲到完整的 SSE 帧后再解析事件。
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r/g, '');

      let sep;
      while ((sep = buffer.indexOf('\n\n')) >= 0) {
        const rawEvent = buffer.slice(0, sep);
        buffer = buffer.slice(sep + 2);
        const dataLine = rawEvent.split('\n').find(l => l.startsWith('data:'));
        if (!dataLine) continue;

        let evt;
        try { evt = JSON.parse(dataLine.slice(5).trim()); }
        catch (e) { continue; }

        if (evt.type === 'status') {
          showStatus(evt.content || '');
        } else if (evt.type === 'thinking') {
          ensureThink();
          thinkContent.textContent += evt.content || '';
          scroll();
        } else if (evt.type === 'token') {
          const el = ensureAnswer();
          answerBuf += evt.content || '';
          el.innerHTML = renderMarkdown(answerBuf);
          scroll();
        } else if (evt.type === 'done') {
          doneAnswer = evt.answer || '';
          usedTool = evt.tool;
          replyMood = evt.mood;
          replyModel = evt.model || null;
          metrics = evt.performance;
          if (evt.saved === false && doneAnswer) toast('本轮未保存到数据库，刷新后可能丢失');
          if (typeof evt.persona_note === 'string') {
            personaNote = evt.persona_note;
            const c = currentConv();
            if (c) c.persona_note = personaNote;
            renderMemoryBox();
          }
        } else if (evt.type === 'error') {
          throw new Error(evt.message || '生成失败');
        }
      }
    }

    if (doneAnswer === null) throw new Error('回复未完成，请重试');
    const finalAnswer = doneAnswer.trim();
    clearLoading();

    if (finalAnswer) {
      const el = ensureAnswer();
      el.classList.remove('streaming');
      el.innerHTML = renderMarkdown(finalAnswer);
      if (thinkBox) thinkBox.open = false;

      // 内存里保留本轮用于后续 prompt；权威记录已由后端在 done 前落库
      // 使用后端返回的执行结果显示工具，不根据模型正文猜测。
      if (usedTool && usedTool.label) {
        const badge = document.createElement('div');
        badge.className = 'reply-model';
        badge.textContent = usedTool.name === 'planner' ? (usedTool.ok ? '分步任务 · 本轮已完成' : '分步任务 · 已暂停') : usedTool.attempts
          ? '联网搜索 ' + usedTool.attempts + ' 次 · ' + usedTool.sources + ' 条资料'
            + (usedTool.articles ? ' · 已读 ' + usedTool.articles + ' 篇正文' : '')
            + (usedTool.providers?.length ? ' · ' + usedTool.providers.join(' / ') : '')
          : usedTool.label + (usedTool.ok ? ' · 已调用' : ' · 未取得结果');
        aiBubble.appendChild(badge);
      }
      if (replyMood && replyMood !== '平静') {
        aiBubble.title = '云云的心情 · ' + replyMood;
      }
      setMood(replyMood);
      showReplyModel(aiBubble, replyModel, metrics);
      showSteps(aiBubble, steps, ((performance.now()-started)/1000).toFixed(1));
      scroll();
      // 记录回答所用模型，让“继续”等简短追问可以沿用上一轮选择。
      history.push({ user: text, ai: finalAnswer, model: replyModel, created_at: Date.now() });
      const c = currentConv();
      if (c) {
        c.updated_at = Date.now();
        if ((!c.title || c.title === '新工作任务') && history.length === 1) {
          c.title = titleFrom(text);
        }
      }
      renderSidebar();
      scheduleReflect(cid);
    } else {
      if (thinkBox) thinkBox.open = true;
      const el = ensureAnswer();
      el.classList.remove('streaming');
      el.textContent = '（模型没有返回正式回答，可展开上方“思考过程”查看，或重试一次）';
    }
  } catch (e) {
    clearLoading();
    if (answerEl) {
      answerEl.classList.remove('streaming');
      const err = document.createElement('div');
      err.style.color = '#d4380d';
      err.textContent = '[连接中断：' + e.message + ']';
      answerEl.appendChild(err);
    } else {
      aiBubble.textContent = '出错了：' + e.message;
    }
  } finally {
    sending = false;
    chat.removeEventListener("scroll", trackScroll);
    sendBtn.disabled = false;
    activity();
    input.focus();
  }
}

sendBtn.addEventListener('click', send);
input.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
});

// ============ 轻提示 ============
let toastTimer = null;
// 短暂显示操作提示，不把提示当作 AI 回答保存。
function toast(msg) {
  let el = document.getElementById('xyj-toast');
  if (!el) {
    el = document.createElement('div');
    el.id = 'xyj-toast';
    el.className = 'xyj-toast';
    document.body.appendChild(el);
  }
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2600);
}

// ============ 移动端 / 窄屏适配 + 记忆块样式（注入，避免改动超长 logo 行） ============
// 为移动端和流式回复补充页面样式。
(function injectStyle() {
  const css = `
  html, body { overflow-x: hidden; max-width: 100%; }
  .main { min-width: 0; max-width: 100%; }
  .search-sources { margin-top: 12px; border-top: 1px solid #dedbea; padding-top: 9px; font-size: 13px; }
  .search-sources summary { cursor: pointer; color: #66518e; }
  .search-sources a { display: block; padding: 5px 0; color: #3958ad; overflow-wrap: anywhere; }
  .reply-model { margin-top: 7px; color: #706781; font-size: 11px; line-height: 1.35;
    letter-spacing: .02em; user-select: none; }
  header { max-width: 100%; }
  header h1 { white-space: nowrap; flex-shrink: 0; }
  #chat { overflow-x: hidden; }
  .empty h2, .empty p { white-space: normal; overflow-wrap: anywhere; word-break: break-word; }
  #input-wrap { min-width: 0; }
  #input { min-width: 0; }
  #send { flex-shrink: 0; }
  .summary-box .mem-line + .mem-line { margin-top: 7px; padding-top: 7px; border-top: 1px dashed #b7eb8f; }
  .summary-box .persona-line strong { color: #722ed1; }
  .summary-box .persona-line .mem-text { color: #5b3a9e; }
  .summary-box .mem-text { white-space: pre-wrap; word-break: break-word; margin-top: 3px; line-height: 1.55; }
  .xyj-toast { position: fixed; left: 50%; bottom: calc(86px + env(safe-area-inset-bottom)); transform: translateX(-50%) translateY(8px);
    background: rgba(20,20,28,.82); color: #fff; font-size: 13px; line-height: 1.5; padding: 9px 16px; border-radius: 18px;
    z-index: 999; opacity: 0; transition: opacity .2s, transform .2s; pointer-events: none; max-width: 88vw; text-align: center; }
  .xyj-toast.show { opacity: 1; transform: translateX(-50%) translateY(0); }
  .db-warn { background: #fff2f0 !important; border-color: #ffccc7 !important; color: #cf1322 !important; }
  @media (max-width: 860px) {
    body, .sidebar, .main { height: 100dvh; }
    header { flex-wrap: wrap; gap: 8px 10px; padding: 10px 12px; }
    header .logo { width: 32px; height: 32px; }
    header h1 { font-size: 16px; }
    .model-switch { order: 3; width: 100%; max-width: 100%; min-width: 0; margin-left: 0;
      flex-wrap: nowrap; overflow-x: auto;
      -webkit-overflow-scrolling: touch; scrollbar-width: none; padding-bottom: 2px; }
    .model-switch::-webkit-scrollbar { display: none; }
    .model-switch button { flex: 0 0 auto; padding: 7px 12px; font-size: 13px; white-space: nowrap; }
    #chat { padding: 12px 12px 8px; }
    .empty { margin-top: 34px; padding: 0 6px; }
    .empty h2 { font-size: 19px; line-height: 1.45; }
    .empty p { font-size: 13.5px; line-height: 1.65; }
    .msg { gap: 8px; margin-bottom: 14px; }
    .avatar { width: 30px; height: 30px; font-size: 12px; }
    .bubble { max-width: 88%; font-size: 14.5px; padding: 10px 13px; }
    #input-area { padding: 10px 12px calc(10px + env(safe-area-inset-bottom)); }
    #input { font-size: 16px; padding: 11px 13px; }
    #send { padding: 11px 18px; }
    .sidebar { width: min(82vw, 300px); }
    .summary-box { font-size: 12.5px; padding: 8px 11px; margin-bottom: 8px; }
  }`;
  const st = document.createElement('style');
  st.textContent = css;
  document.head.appendChild(st);

  const foot = document.querySelector('.sidebar-foot');
  if (foot) foot.textContent = '任务与记忆保存在本机数据库';
})();

// ============ 启动：迁移旧数据 → 拉列表 → 打开上次任务 ============
// 启动顺序为迁移旧记录、加载任务列表、恢复当前任务或创建新任务。
(async function init() {
  try {
    try {
      await migrateLocalIfNeeded();
    } catch (error) {
      console.warn('旧记录迁移未完成', error);
      toast('旧记录迁移未完成，原记录已保留。仍可使用数据库会话。');
    }
    await loadConversations();

    let cur = new URLSearchParams(location.hash.slice(1)).get('task');
    if (!cur || !conversations.some(c => c.id === cur)) cur = pickLatestId();

    if (cur) {
      currentId = cur;
      await openConversation(cur);
    } else {
      await createAndOpenNew();
    }
    renderSidebar();
  } catch (e) {
    console.error('初始化数据库会话失败：', e);
    // 数据库不可用时的最小可用降级：本次内存会话仍可聊天，刷新后不保留
    currentId = uid();
    history = [];
    summary = '';
    personaNote = '';
    loadCurrentIntoView();
    renderSidebar();
    if (summaryBox) {
      summaryBox.classList.add('db-warn');
      summaryBox.style.display = 'block';
      summaryBox.innerHTML = '<strong>⚠ 数据库未连接</strong><div class="mem-text">'
        + '当前可以对话，但任务记录和记忆暂时无法保存（' + escapeHtml(e.message)
        + '）。请确认 MySQL 与后端已启动后刷新页面。</div>';
    }
    toast('数据库连接失败，历史暂不保存');
  }
})();


// 硬件数据只在本机管理面板打开时读取。刷新状态保留尚未保存的选项。
(() => {
  const panel = ui('modelPanel');
  const el = key => ui('mm-' + key);
  const keys = ['fast','deep','context','keep'];
  let recommendation, timer, busy = false;
  const set = settings => keys.forEach(k => { el(k).value = settings[k]; });
  const selected = () => ({fast:el('fast').value, deep:el('deep').value,
    context:Number(el('context').value), keep:el('keep').value});
  async function request(body) {
    const r = await fetch(API_BASE + '/api/models', body ?
      {method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)} : {cache:'no-store'});
    const data = await r.json();
    if (!r.ok) throw Error(data.detail || '读取失败');
    return data;
  }
  function render(data, initial) {
    const hw = data.hardware;
    const cards = hw.cards.map(c => c.name + ' · 显存 ' + c.used + ' / ' + c.total + ' MiB');
    el('hw').textContent = [hw.cpu + ' · ' + hw.threads + ' 线程',
      hw.ram ? '内存可用 ' + hw.free + ' / ' + hw.ram + ' GiB' : '内存信息不可用',
      ...(cards.length ? cards : ['未读到 NVIDIA 显存信息'])].join('\n');
    el('running').textContent = '已加载 · ' + (data.running.map(r => r.name +
      (r.vram == null ? '' : '（显存 ' + Math.round(r.vram/1048576) + ' MiB）') +
      (r.context ? ' · 上下文 ' + r.context : '')).join('\n') || '暂无');
    const prev = initial ? data.settings : selected();
    for (const k of ['fast','deep']) {
      el(k).replaceChildren(...data.installed.map(x => new Option(x.name + ' · ' +
        (x.size/1073741824).toFixed(1) + ' GiB', x.name)));
      if (!data.installed.some(x => x.name === prev[k])) {
        el(k).prepend(new Option('未安装 · ' + (prev[k] || '请选择'), ''));
        prev[k] = '';
      }
    }
    set(prev);
    const rec = recommendation = data.recommended;
    el('apply').disabled = !rec;
    el('tip').textContent = rec ? '建议日常用 ' + rec.fast + '，深度用 ' + rec.deep +
      '，上下文 ' + rec.context + '。' + (rec.tight ? '日常模型也可能超出预算。' : '') +
      (rec.mixed ? '深度模型可能需要借用系统内存。' : '') + '按文件大小估算。' : '请先在 Ollama 安装聊天模型。';
    el('data').hidden = false;
  }
  async function refresh(initial=false) {
    if (busy || !panel.open) return;
    busy = true;
    try {
      const data = await request();
      if (!panel.open) return;
      render(data, initial || el('data').hidden);
      el('status').textContent = '每 10 秒刷新 · ' + new Date().toLocaleTimeString();
      el('save').disabled = !recommendation;
    } catch(e) {
      el('status').textContent = e.message;
      el('save').disabled = true;
    } finally { busy = false; }
  }
  ui('btn-models').onclick = () => {
    if (!['localhost','127.0.0.1','[::1]'].includes(location.hostname))
      return toast('请在运行星云纪的电脑上打开 http://127.0.0.1:8888 管理模型');
    panel.showModal();
    el('data').hidden = true;
    el('save').disabled = true;
    el('status').textContent = '正在读取本机资源和 Ollama 状态…';
    refresh(true);
    timer = setInterval(() => refresh(),10000);
  };
  panel.onclose = () => clearInterval(timer);
  el('close').onclick = () => panel.close();
  el('refresh').onclick = () => refresh();
  el('apply').onclick = () => set(recommendation);
  el('save').onclick = async () => {
    if (busy) return toast('正在刷新，请稍后保存');
    const cfg = selected();
    if (!cfg.fast || !cfg.deep) return toast('请选择两个可用的模型，可选同一个');
    busy = true;
    el('save').disabled = true;
    try {
      await request(cfg);
      panel.close();
      toast('已保存，下一轮对话生效');
    } catch(e) { el('status').textContent = e.message; }
    finally { busy = false; el('save').disabled = false; }
  };
})();

import { createCanvas, CanvasError, joinSession } from '@microsoft/copilot-sdk/extension';
import declaration from './extension.json' with { type: 'json' };
import http from 'node:http';
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';

const DIR = path.dirname(fileURLToPath(import.meta.url));
const COPILOT_HOME = process.env.COPILOT_HOME?.trim() || path.join(os.homedir(), '.copilot');
const DATA_DIR = path.join(COPILOT_HOME, 'extension-data', 'echo-notch-roadmap');
const servers = new Map();
const states = new Map();

const initialSections = [
  { id: 'A', name: 'الأساسيات اللي بتمنع الاستعمال', items: [
    ['A1','Installer واحد (setup.exe)','AppData واختصار Start، بلا admin.'],
    ['A2','Single instance و autostart','نسخة واحدة، تشغيل مع الدخول، والـ hotkey شغال.'],
    ['A3','Auto-update من GitHub','يقرا releases ويحدّث نفسه بدون تسجيل دخول.'],
    ['A4','Doctor command','أمر واحد يكتب تقرير كامل، وزرار Copy.'],
    ['A5','Watchdog و log rotation','يرجّع الـ Python لو مات، ويلفّ اللوجات.'],
    ['A6','Multi-monitor و DPI','تختار الشاشة، ويتذكر مكانه، ويحترم الـ taskbar.'],
    ['A7','Settings export و import','تصدير واستيراد و reset في ملف واحد.'],
    ['A8','ميزانية الأداء','idle تحت 1% CPU وتحت 80MB RAM.']
  ] },
  { id: 'B', name: 'ميزات Echo 2.6 اللي تتنقل', items: [
    ['B1','Notification centre (MSIX)','يعرض ويقفل ويرد، وقواعد لكل تطبيق و DND.'],
    ['B2','System controls','Wi-Fi وBluetooth والبريتنس والصوت.'],
    ['B3','Echo chat','شات بمزوّدين وذاكرة محادثة و/search.'],
    ['B4','Learning brain','mock provider ومحرك الـ 24 بُعد شغالين.'],
    ['B5','Voice','vosk يحوّل الكلام لنص، و wake word يفتح.'],
    ['B6','Camera senses','OpenCV تشتغل وتقرا وجودك وحركتك.'],
    ['B7','Workshop','diff وموافقة و rollback، والـ core سليم.'],
    ['B8','Import و export للبيانات','تنقل skills وثيمات وذاكرة في ملف واحد.'],
    ['B9','Extra media readers','VLC وAIMP وWinamp وMPC-HC.'],
    ['B10','Theme gallery','12+ ثيم، منهم card-style.']
  ] },
  { id: 'C', name: 'مهارات جديدة تتبني', items: [
    ['C1','notifications','تغذي الـ notification centre وتدّيها أفعالها.'],
    ['C2','Clipboard history','يخزّن اللي نسخته، بحث وتثبيت.'],
    ['C3','Quick search (Ctrl+K)','Ctrl+K يفتح تطبيقات وملفات ويفتح النتيجة.'],
    ['C4','Multiple timers و alarms','أكتر من مؤقت ومنبّه بصوت، كل واحد باسمه.'],
    ['C5','Volume mixer','صوت كل تطبيق لوحده.'],
    ['C6','Weather و تقويم اليوم','الجو ومواعيد النهاردة على طول.'],
    ['C7','Focus mode و Pomodoro','Focus وPomodoro يقفلوا الإشعارات.'],
    ['C8','File drop','تسقط ملف: copy path، compress، OCR.'],
    ['C9','System monitor','CPU وGPU وRAM وبطارية وشبكة، حي.'],
    ['C10','Notes بالبحث و Markdown','ملاحظات ببحث وMarkdown، مش سطر كليبورد.'],
    ['C11','Screenshot و OCR','تصوير جزء من الشاشة وسحب النص.'],
    ['C12','Translator','يترجم المحدد أو الكليبورد من النوتش.'],
    ['C13','Battery health','صحة البطارية وتبديل power profile.']
  ] },
  { id: 'D', name: 'منصة المهارات', items: [
    ['D1','Manifest schema','permissions و trust tiers موقّعة/غير موقّعة.'],
    ['D2','Skill template و generator','أمر واحد يعمل skill فاضية جاهزة.'],
    ['D3','تثبيت skill من zip','تثبيت skill من zip جوه التطبيق.'],
    ['D4','Skill API','notify وstorage وhttp وtimers.'],
    ['D5','Timeouts و hot reload','اللي يعلّق ما يقفلش النوتش، وتحديث بلا restart.'],
    ['D6','Docs و مثال كامل','توثيق للـ API وskill كاملة كمرجع.']
  ] },
  { id: 'E', name: 'إنها تبقى حيّة', items: [
    ['E1','عيون حية','تتبع المؤشر، ترمش، تنام، وتصحي.'],
    ['E2','States','idle وplaying وnotified وfocus: لون وحركة.'],
    ['E3','أصوات هادية','أصوات اختيارية، مقفولة افتراضيًا.'],
    ['E4','Context awareness','وقت اليوم والبطارية والتطبيق اللي قدامك.'],
    ['E5','Morph بين التابات','morph للشكل بين التابات، مش cross-fade.']
  ] },
  { id: 'F', name: 'الجودة', items: [
    ['F1','Tests','golden frames للشكل فوق الاختبارات الموجودة.'],
    ['F2','CI','Actions تبني وتختبر وتعمل release.'],
    ['F3','Changelog و versioning','رقم نسخة لكل بناء (لسه 1.7.0) و changelog.'],
    ['F4','Local crash report','الكراش يتكتب محليًا وزرار يبعته.']
  ] }
];

function createInitialState(workspacePath) {
  return {
    format: 'echo-notch-roadmap',
    version: 1,
    workspacePath: workspacePath || '',
    inspectedVersion: 'echonotch_2.7.1',
    skills: ['media', 'system', 'timer', 'note'],
    themes: 8,
    sections: initialSections.map(section => ({
      ...section,
      items: section.items.map(([id, title, description]) => ({ id, title, description, done: false, added: false }))
    }))
  };
}

function validateState(value) {
  return value && value.format === 'echo-notch-roadmap' && value.version === 1 &&
    Array.isArray(value.sections) && value.sections.every(section =>
      typeof section.id === 'string' && typeof section.name === 'string' &&
      Array.isArray(section.items) && section.items.every(item =>
        typeof item.id === 'string' && typeof item.title === 'string' &&
        typeof item.done === 'boolean' && typeof item.description === 'string'));
}

function domainKey(workspacePath) {
  const identity = workspacePath?.trim() || 'echonotch_2.7.1';
  return crypto.createHash('sha256').update(identity).digest('hex').slice(0, 32);
}

async function readState(workspacePath) {
  const key = domainKey(workspacePath);
  if (states.has(key)) return states.get(key);
  await fsp.mkdir(DATA_DIR, { recursive: true });
  const file = path.join(DATA_DIR, `${key}.json`);
  try {
    const state = JSON.parse(await fsp.readFile(file, 'utf8'));
    if (!validateState(state)) throw new Error('invalid state');
    states.set(key, state);
    return state;
  } catch (error) {
    if (error.code === 'ENOENT') {
      const state = createInitialState(workspacePath);
      states.set(key, state);
      await writeState(workspacePath, state);
      return state;
    }
    throw new CanvasError('roadmap_storage_error', 'لم يتمكن التطبيق من قراءة بيانات الخريطة: ' + error.message);
  }
}

async function writeState(workspacePath, state) {
  if (!validateState(state)) throw new CanvasError('invalid_roadmap_state', 'بنية بيانات الخريطة غير صالحة.');
  await fsp.mkdir(DATA_DIR, { recursive: true });
  const file = path.join(DATA_DIR, `${domainKey(workspacePath)}.json`);
  const temp = path.join(DATA_DIR, `.${domainKey(workspacePath)}-${process.pid}-${crypto.randomUUID()}.tmp`);
  await fsp.writeFile(temp, JSON.stringify(state, null, 2), 'utf8');
  await fsp.rename(temp, file);
  states.set(domainKey(workspacePath), state);
}

async function readJson(req) {
  let body = '';
  for await (const chunk of req) body += chunk;
  if (!body) return {};
  try { return JSON.parse(body); } catch { throw new CanvasError('invalid_json', 'بيانات الطلب غير صالحة.'); }
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, char => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' })[char]);
}

async function startServer(instanceId, workspacePath) {
  const state = await readState(workspacePath);
  const server = http.createServer(async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    try {
      const url = new URL(req.url, 'http://127.0.0.1');
      if (url.pathname === '/' || url.pathname === '/index.html') {
        res.setHeader('Content-Type', 'text/html; charset=utf-8');
        const html = await fsp.readFile(path.join(DIR, 'roadmap.html'), 'utf8');
        res.end(html);
      } else if (url.pathname === '/app.js') {
        res.setHeader('Content-Type', 'application/javascript; charset=utf-8');
        res.end(await fsp.readFile(path.join(DIR, 'roadmap.js'), 'utf8'));
      } else if (url.pathname === '/api/state' && req.method === 'GET') {
        res.setHeader('Content-Type', 'application/json; charset=utf-8');
        res.end(JSON.stringify(await readState(workspacePath)));
      } else if (url.pathname === '/api/item' && req.method === 'POST') {
        const input = await readJson(req);
        if (typeof input.itemId !== 'string' || typeof input.done !== 'boolean') throw new CanvasError('invalid_item', 'بيانات العنصر غير صالحة.');
        const current = await readState(workspacePath);
        let found = false;
        for (const section of current.sections) for (const item of section.items) if (item.id === input.itemId) {
          item.done = input.done;
          found = true;
        }
        if (!found) throw new CanvasError('item_not_found', 'العنصر المطلوب غير موجود.');
        await writeState(workspacePath, current);
        res.setHeader('Content-Type', 'application/json');
        res.end(JSON.stringify(current));
      } else if (url.pathname === '/api/add' && req.method === 'POST') {
        const input = await readJson(req);
        if (typeof input.section !== 'string' || typeof input.title !== 'string' || !input.title.trim()) throw new CanvasError('invalid_item', 'اكتب عنوان العنصر واختر القسم.');
        const current = await readState(workspacePath);
        const section = current.sections.find(candidate => candidate.id === input.section);
        if (!section) throw new CanvasError('section_not_found', 'القسم غير موجود.');
        const count = section.items.filter(item => item.added).length + 1;
        section.items.push({ id: `${section.id}X${count}`, title: input.title.trim(), description: '', done: false, added: true });
        await writeState(workspacePath, current);
        res.setHeader('Content-Type', 'application/json');
        res.end(JSON.stringify(current));
      } else if (url.pathname === '/api/reset' && req.method === 'POST') {
        const current = await readState(workspacePath);
        for (const section of current.sections) for (const item of section.items) item.done = false;
        await writeState(workspacePath, current);
        res.setHeader('Content-Type', 'application/json');
        res.end(JSON.stringify(current));
      } else {
        res.statusCode = 404;
        res.end('Not found');
      }
    } catch (error) {
      res.statusCode = error instanceof CanvasError ? 400 : 500;
      res.setHeader('Content-Type', 'application/json');
      res.end(JSON.stringify({ error: error.message || 'Server error' }));
    }
  });
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  const address = server.address();
  const url = `http://127.0.0.1:${address.port}/`;
  servers.set(instanceId, { server, workspacePath, url });
  void state;
  return url;
}

const actionHandlers = {
  set_item_done: async ({ instanceId, input }) => {
    const live = servers.get(instanceId);
    if (!live) throw new CanvasError('canvas_not_open', 'افتح اللوحة أولًا.');
    const current = await readState(live.workspacePath);
    let found = false;
    for (const section of current.sections) for (const item of section.items) if (item.id === input.itemId) {
      item.done = input.done;
      found = true;
    }
    if (!found) throw new CanvasError('item_not_found', 'العنصر المطلوب غير موجود.');
    await writeState(live.workspacePath, current);
    return current;
  },
  add_item: async ({ instanceId, input }) => {
    const live = servers.get(instanceId);
    if (!live) throw new CanvasError('canvas_not_open', 'افتح اللوحة أولًا.');
    if (!input.title?.trim()) throw new CanvasError('invalid_item', 'اكتب عنوان العنصر.');
    const current = await readState(live.workspacePath);
    const section = current.sections.find(candidate => candidate.id === input.section);
    if (!section) throw new CanvasError('section_not_found', 'القسم غير موجود.');
    section.items.push({ id: `${section.id}X${Date.now()}`, title: input.title.trim(), description: '', done: false, added: true });
    await writeState(live.workspacePath, current);
    return current;
  },
  reset_progress: async ({ instanceId }) => {
    const live = servers.get(instanceId);
    if (!live) throw new CanvasError('canvas_not_open', 'افتح اللوحة أولًا.');
    const current = await readState(live.workspacePath);
    for (const section of current.sections) for (const item of section.items) item.done = false;
    await writeState(live.workspacePath, current);
    return current;
  }
};

await joinSession({
  canvases: { definitions: declaration.canvases.map(canvas => createCanvas({
    ...canvas,
    actions: canvas.actions.map(action => ({
      ...action,
      handler: actionHandlers[action.name]
    })),
    open: async ({ instanceId, input }) => {
      const workspacePath = typeof input?.workspacePath === 'string'
        ? input.workspacePath
        : 'D:\\python\\projects\\echo_notch\\echonotch_2.7.1';
      const live = servers.get(instanceId);
      if (live) return live.url;
      return await startServer(instanceId, workspacePath);
    },
    onClose: async ({ instanceId }) => {
      const live = servers.get(instanceId);
      if (live) {
        await new Promise(resolve => live.server.close(resolve));
        servers.delete(instanceId);
      }
    }
  })) }
});

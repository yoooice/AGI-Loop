/**
 * agiloop 的独立小服务：不依赖 DSH 进程，起一个端口就能看面板。
 * 与 plugin/index.js 同一套路由与数据源。
 *
 *   node serve.mjs [--port 5942]
 *
 * 配置走环境变量：AGILOOP_ROOT / AGILOOP_BASE / AGILOOP_PY
 */

import fs from 'node:fs'
import path from 'node:path'
import http from 'node:http'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const SELF = path.dirname(fileURLToPath(import.meta.url))
const ROOT = process.env.AGILOOP_ROOT || SELF
const BASE = process.env.AGILOOP_BASE || ROOT
const PY = process.env.AGILOOP_PY || (process.platform === 'win32' ? 'python' : 'python3')

const PAGE = path.join(ROOT, 'prototype', 'app.html')
const ASSETS = path.join(ROOT, 'prototype', 'assets')
const MODULES = path.join(BASE, 'loop', 'modules.json')
const EMPTY_MODULES = {
  updated: '',
  note: '装配页的插槽状态。core 关着时七层都不跑；on=false 的层，run.py 不跑它名下的任务。',
  modules: {
    core: { name: 'AGI-Core', kind: '核心', on: false, tasks: [] },
    brain: { name: '记忆', kind: '认知层', on: true, tasks: ['goal-sync'] },
    ear: { name: '听觉神经', kind: '感知层', on: true, tasks: ['brief'] },
    eye: { name: '视觉神经', kind: '判断层', on: true, tasks: ['forecast-sync'] },
    mouth: { name: '表达', kind: '表达层', on: false, tasks: [] },
    heart: { name: '情绪', kind: '状态层', on: true, tasks: ['pulse'] },
    hand: { name: '执行', kind: '执行层', on: true, tasks: ['plan-check'] },
    tail: { name: '拓展插槽', kind: '冻结层', on: false, tasks: [] },
  },
}

const REGISTRY = path.join(BASE, 'loop', 'plugins.json')

/** 推断兜底：文件名里出现这些词就归到对应层（结果 confirmed:false，面板黄灯，确认后才进链路） */
const INFER = [
  [/pulse|heart|mood/, 'heart'],
  [/brief|listen|wake|voice/, 'ear'],
  [/forecast|bet|visual|nerve/, 'eye'],
  [/sign|purpose|think|gaps|goal|memory/, 'brain'],
  [/plan|check|hand/, 'hand'],
  [/reflex|tail/, 'tail'],
  [/mouth|speak|reply/, 'mouth'],
]

/** 每层的落盘记录：只读这些文件，读不到就报「这一层没有记录」，不补假数据 */
const SLOT_LOGS = {
  brain: ['loop/goal/goals.jsonl', 'loop/gaps/gaps.jsonl', 'loop/think/thinking.jsonl', 'loop/purpose/purpose.jsonl'],
  ear: [],
  eye: ['loop/forecast/forecast.jsonl'],
  mouth: ['loop/sign/sign.jsonl'],
  heart: ['loop/pulse/events.jsonl'],
  hand: ['loop/plan/deadlines.json'],
  tail: [],
}

function recTime(o) {
  if (!o || typeof o !== 'object') return null
  for (const k of ['ts', 'at', 'time', 'created', 'created_at', 'updated', 'when', 'date']) {
    const v = o[k]
    if (v === undefined || v === null || v === '') continue
    if (typeof v === 'number') return v > 1e12 ? v : v * 1000
    const t = Date.parse(String(v))
    if (!Number.isNaN(t)) return t
  }
  return null
}

function recText(o) {
  if (!o || typeof o !== 'object') return String(o ?? '').slice(0, 90)
  if (o.payload && typeof o.payload.text === 'string' && o.payload.text.trim()) {
    return o.payload.text.trim().replace(/\s+/g, ' ').slice(0, 90)
  }
  for (const k of ['text', 'summary', 'title', 'claim', 'intent', 'object', 'probe', 'expect', 'q', 'why', 'label', 'name', 'note', 'desc', 'what', 'tail']) {
    const v = o[k]
    if (typeof v === 'string' && v.trim()) return v.trim().replace(/\s+/g, ' ').slice(0, 90)
  }
  return JSON.stringify(o).slice(0, 90)
}

function readRecords(file) {
  let raw
  try { raw = fs.readFileSync(file, 'utf8') } catch { return [] }
  const out = []
  if (file.endsWith('.jsonl')) {
    for (const line of raw.split('\n')) {
      const s = line.trim()
      if (!s) continue
      try { out.push(JSON.parse(s)) } catch { /* 坏行跳过 */ }
    }
  } else {
    try {
      const j = JSON.parse(raw)
      if (Array.isArray(j)) j.forEach((v) => out.push(v))
      else if (Array.isArray(j.items)) j.items.forEach((v) => out.push(v))
      else if (Array.isArray(j.records)) j.records.forEach((v) => out.push(v))
      else out.push(j)
    } catch { /* 读不了就当没记录 */ }
  }
  return out
}

/** 「多久以前」的粗粒度文本（服务端生成，前端不再算一遍） */
function agoText(ms) {
  if (!ms) return '—'
  const s = Math.max(0, (Date.now() - ms) / 1000)
  if (s < 90) return '刚刚'
  if (s < 3600) return `${Math.round(s / 60)} 分钟前`
  if (s < 86400) return `${Math.round(s / 3600)} 小时前`
  return `${Math.round(s / 86400)} 天前`
}

function newest(arr) {
  return arr.filter((x) => recTime(x)).sort((a, b) => recTime(b) - recTime(a))[0] || null
}

/** 七层各自的视图：每层关心的事不一样，不套同一张模板 */
function layerView(id) {
  const read = (rel) => readRecords(path.join(BASE, rel))
  if (id === 'brain') {
    const activeRows = read('loop/goal/goals.jsonl').filter((g) => g.status === 'active')
    const goalById = new Map(); activeRows.forEach((g) => goalById.set(g.id, g))
    const goals = [...goalById.values()]
    const gaps = read('loop/gaps/gaps.jsonl').filter((g) => g.status === 'open')
    const think = newest(read('loop/think/thinking.jsonl'))
    const purpose = newest(read('loop/purpose/purpose.jsonl'))
    const dims = Object.entries((purpose && purpose.dims) || {})
    const stripBom = (t) => String(t).replace(/^\uFEFF/, '')
    let dirMap = {}
    let dirDefs = []
    try { dirMap = JSON.parse(stripBom(fs.readFileSync(path.join(BASE, 'loop/goal/directions.json'), 'utf8'))).goals || {} } catch {}
    try { dirDefs = JSON.parse(stripBom(fs.readFileSync(path.join(BASE, 'loop/direction.json'), 'utf8'))).directions || [] } catch {}
    return [
      { type: 'kv', title: '现在', sub: 'MEMORY', rows: [
        ['活跃目标', `${goals.length} 条`],
        ['目标挂向', dirDefs.map((d) => `${d.id} ×${goals.filter((g) => (dirMap[g.id] || {}).d === d.id).length}`).join(' · ') || '未挂'],
        ['落差', `${gaps.length} 条 open`],
        ['上次思考', think ? agoText(recTime(think)) : '还没跑过'],
        ['目的向量', purpose ? `抽于 ${agoText(recTime(purpose))}` : '还没抽过'],
      ] },
      { type: 'bars', title: '目的向量', sub: 'PURPOSE', items: dims.map(([k, v]) => ({
        k, v: v && v.target ? Math.min(100, (v.value / v.target) * 100) : 0,
        note: v ? `${v.value}/${v.target}` : '',
      })) },
      { type: 'list', title: '在追的目标', sub: `${goals.length} 条`, items: goals.slice(0, 6).map((g) => {
        const seen = Number(g.last_seen) || recTime(g) || 0
        const quiet = seen ? Math.floor((Date.now() - seen) / 86400000) : 0
        const d = (dirMap[g.id] || {}).d
        return {
          tag: `${g.domain || '目标'}${d ? ' · ' + d : ''}`, text: g.intent || g.object || g.id,
          when: (seen ? agoText(seen) : '') + (quiet >= 3 ? ` · ${quiet} 天无动静` : ''),
        }
      }) },
      { type: 'list', title: '服务的方向', sub: 'DIRECTION', items: dirDefs.map((d) => {
        const n = goals.filter((g) => (dirMap[g.id] || {}).d === d.id).length
        const t = d.to || ''
        return { tag: d.id, text: t.length > 24 ? t.slice(0, 24) + '…' : t, when: n ? `${n} 个目标` : '暂无目标' }
      }) },
      { type: 'list', title: '最近的落差', sub: 'GAPS', items: gaps.slice(-2).reverse().map((g) => ({
        tag: g.id || 'gaps', text: g.missing || g.want || '', when: g.at || '',
      })) },
      { type: 'list', title: '最近的思考', sub: 'THINK', items: read('loop/think/thinking.jsonl').slice(-2).reverse().map((t) => ({
        tag: t.mode || 'think', text: t.ask || '', when: agoText(recTime(t)),
      })) },
    ]
  }
  if (id === 'ear') {
    const events = read('loop/pulse/events.jsonl').filter((e) => e.payload && typeof e.payload.text === 'string')
    const today = new Date(); today.setHours(0, 0, 0, 0)
    const todayN = events.filter((e) => recTime(e) >= today.getTime()).length
    const fresh = events.filter((e) => Date.now() - recTime(e) <= 5 * 60 * 1000)
    const wakes = read('voice/wakes.jsonl')
    const wakesToday = wakes.filter((w) => recTime(w) >= today.getTime()).length
    const older = events.filter((e) => Date.now() - recTime(e) > 5 * 60 * 1000).slice(-8).reverse()
    return [
      { type: 'kv', title: '听觉', sub: 'HEARING', rows: [
        ['今天听到', `${todayN} 条`],
        ['最近 5 分钟', `${fresh.length} 条`],
        ['最近一条', events.length ? agoText(recTime(newest(events))) : '—'],
        ['语音唤醒', `今天 ${wakesToday} 次`],
        ['自己的记录', '没有（brief 只读不写）'],
      ] },
      fresh.length ? { type: 'list', title: '最近听到', sub: `${fresh.length} 条 · 5 分钟内`, items: fresh.slice().reverse().map((e) => ({
        tag: e.kind || 'contact', text: e.payload.text, when: agoText(recTime(e)),
      })) } : null,
      { type: 'list', title: '更早听到', sub: `${events.length} 条`, items: older.map((e) => ({
        tag: e.kind || 'contact', text: e.payload.text, when: agoText(recTime(e)),
      })) },
    ].filter(Boolean)
  }
  if (id === 'eye') {
    const bets = read('loop/forecast/forecast.jsonl')
    const open = bets.filter((b) => b.verdict === 'open')
    const overdue = open.filter((b) => b.checkby && Date.parse(b.checkby) < Date.now())
    let st = null
    try { st = JSON.parse(fs.readFileSync(path.join(BASE, 'eye', 'state.json'), 'utf8')) } catch { st = null }
    const lastOk = st && st.last_ok ? (st.last_ok > 1e12 ? st.last_ok : st.last_ok * 1000) : null
    let watch = null
    try { watch = JSON.parse(fs.readFileSync(path.join(BASE, 'eye', 'watch.json'), 'utf8')) } catch { watch = null }
    const settled = bets.filter((b) => b.verdict === 'hit' || b.verdict === 'miss')
    const hit = settled.filter((b) => b.verdict === 'hit').length
    return [
      { type: 'kv', title: '押注', sub: 'BETS', rows: [
        ['在账', `${open.length} 条`],
        ['到期未结', `${overdue.length} 条`],
        ['押中 / 已结算', `${hit} / ${settled.length}`],
        ['最近到期', open.length ? agoText(Date.parse(open.slice().sort((a, b) => Date.parse(a.checkby) - Date.parse(b.checkby))[0].checkby)) : '—'],
        ['视觉神经', st ? (st.online ? '在线' : `离线（fails ${st.fails || 0}）`) : '没状态文件'],
      ] },
      watch ? { type: 'kv', title: '看一眼', sub: 'LOOK', rows: [
        ['上次看', watch.last_look_at ? agoText(Date.parse(watch.last_look_at.replace(' ', 'T'))) : '还没看过'],
        ['现在在等', String(watch.waiting_for || '—')],
        ['近一小时', `${watch.looks_last_hour ?? 0} / ${watch.max_per_hour ?? 0}`],
        ['门槛', `画面 ${watch.act_min} · 场景 ${watch.scene_min}`],
        ['上次理由', watch.last && watch.last.reason ? String(watch.last.reason) : '—'],
      ] } : null,      { type: 'list', title: '还没结算的', sub: `${open.length} 条`, items: open.slice(0, 4).map((b) => ({
        tag: b.id || 'bet', text: b.claim,
        when: b.checkby ? '到 ' + String(b.checkby).slice(5, 16).replace('T', ' ') : '',
        sub: [b.expect ? `验：${String(b.expect).slice(0, 60)}` : ''].filter(Boolean).join(''),
      })) },
      st ? { type: 'kv', title: '视觉', sub: 'EYE', rows: [
        ['上次成功', lastOk ? agoText(lastOk) : '—'],
        ['采样', `${st.frames ?? 0} 帧 · ${st.fps_now ?? 0} fps`],
        ['目标', String(st.url || '').replace(/^https?:\/\//, '').split('/')[0]],
      ] } : null,

    ].filter(Boolean)
  }
  if (id === 'mouth') {
    const signs = read('loop/sign/sign.jsonl')
    const pass = signs.filter((s) => s.verdict === 'pass').length
    const fail = signs.filter((s) => s.verdict && s.verdict !== 'pass').length
    let pending = []
    try {
      const p = process.env.AGILOOP_PENDING || path.join(BASE, 'loop', 'sign', 'pending.jsonl')
      pending = fs.readFileSync(p, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l))
    } catch { pending = [] }
    return [
      { type: 'kv', title: '签字', sub: 'SIGN', rows: [
        ['待签自述', `${pending.length} 条`],
        ['签过', `${signs.length} 条`],
        ['通过 / 不过', `${pass} / ${fail}`],
        ['最近一次', signs.length ? agoText(recTime(newest(signs))) : '—'],
      ] },
      { type: 'list', title: '待签', sub: 'PENDING', items: pending.slice(-3).reverse().map((p) => ({
        tag: 'awaits', text: String(p.t || p.text || '').slice(0, 90),
        when: typeof p.at === 'number' ? agoText(p.at) : String(p.at || ''),
      })) },
      { type: 'list', title: '最近的签字', sub: `${signs.length} 条`, items: signs.slice(-4).reverse().map((s) => ({
        tag: s.verdict || 'sign', text: s.claim || '', when: s.at ? agoText(Date.parse(s.at)) : '',
      })) },
    ]
  }
  if (id === 'hand') {
    let dl = { items: [] }
    try { dl = JSON.parse(fs.readFileSync(path.join(BASE, 'loop', 'plan', 'deadlines.json'), 'utf8')) } catch { dl = { items: [] } }
    const items = Array.isArray(dl.items) ? dl.items : []
    const today = new Date(); today.setHours(0, 0, 0, 0)
    const open = items.filter((x) => !x.done)
    const overdue = open.filter((x) => x.due && Date.parse(x.due) < today.getTime())
    const soon = open.filter((x) => x.due && Date.parse(x.due) >= today.getTime() && Date.parse(x.due) <= today.getTime() + 7 * 86400000)
    return [
      { type: 'kv', title: '计划', sub: 'PLAN', rows: [
        ['逾期', `${overdue.length} 条`],
        ['7 天内到期', `${soon.length} 条`],
        ['已完成', `${items.length - open.length} 条`],
        ['总条目', `${items.length} 条`],
      ] },
      { type: 'list', title: '排期', sub: 'DEADLINES', items: items.slice(0, 6).map((x) => {
        let when = '没定日子'
        if (x.due) {
          const d = Math.round((Date.parse(x.due) - today.getTime()) / 86400000)
          when = d < 0 ? `逾期 ${-d} 天` : d === 0 ? '今天' : d === 1 ? '明天' : `${d} 天后`
        }
        return { tag: x.kind || 'plan', text: (x.done ? '✓ ' : '') + (x.item || x.id), when: x.done ? 'done' : when }
      }) },
    ]
  }
  if (id === 'tail') {
    let frozen = []
    try {
      frozen = fs.readdirSync(path.join(BASE, 'loop', 'reflex', 'frozen'))
        .filter((f) => !f.startsWith('.') && !f.startsWith('_') && f !== '__pycache__' && f !== 'history')
    } catch { frozen = [] }
    return [
      { type: 'kv', title: '反射', sub: 'REFLEX', rows: [
        ['调用方', '没有（run.py 里未挂）'],
        ['冻结表', `${frozen.length} 条`],
        ['状态文件', 'window.state.json'],
      ] },
      { type: 'list', title: '冻结动作', sub: 'FROZEN', items: frozen.slice(0, 6).map((f) => ({ tag: 'frozen', text: f, when: '' })) },
      { type: 'kv', title: '说明', sub: 'NOTE', rows: [['这一层', '只认冻结的模式，不调模型；接上要先有人调用它']] },
    ]
  }
  return []
}

function loadRegistry() {
  try {
    const j = JSON.parse(fs.readFileSync(REGISTRY, 'utf8'))
    if (j && Array.isArray(j.plugins)) return j
  } catch { /* 没有就新建 */ }
  return {
    updated: '',
    note: '插槽插件的权威登记表。confirmed:false 的是按文件名推断出来的，面板里黄灯，点确认后才算数。',
    plugins: [],
  }
}

function saveRegistry(reg) {
  reg.updated = new Date().toISOString()
  fs.writeFileSync(REGISTRY, JSON.stringify(reg, null, 2), 'utf8')
}

function walkFiles(dir, depth, out) {
  if (depth > 2) return
  let ents
  try { ents = fs.readdirSync(dir, { withFileTypes: true }) } catch { return }
  for (const e of ents) {
    if (e.name === '__pycache__' || e.name === '.git' || e.name === 'node_modules') continue
    const file = path.join(dir, e.name)
    if (e.isDirectory()) { walkFiles(file, depth + 1, out); continue }
    out.push(file)
  }
}

/** 显式声明：脚本头的 # plugin / # layer / # name，或包目录 package.json 的 agiloop 字段 */
function readDeclarations() {
  const out = []
  const files = []
  walkFiles(path.join(BASE, 'loop'), 0, files)
  const seenPkg = new Set()
  for (const file of files) {
    const dir = path.dirname(file)
    if (path.basename(file) === 'package.json' && !seenPkg.has(dir)) {
      seenPkg.add(dir)
      let pkg = null
      try { pkg = JSON.parse(fs.readFileSync(file, 'utf8')) } catch { pkg = null }
      const ag = pkg && (pkg.agiloop || (pkg.dsh && pkg.dsh.agiloop))
      if (ag && ag.layer) {
        out.push({
          id: ag.id || pkg.name || path.basename(dir),
          layer: ag.layer,
          name: ag.name || pkg.name || path.basename(dir),
          entry: path.relative(BASE, file).replace(/\\/g, '/'),
          source: 'package',
        })
      }
      continue
    }
    if (!/\.(py|mjs|js)$/.test(file)) continue
    let head = ''
    try { head = fs.readFileSync(file, 'utf8').slice(0, 2000) } catch { continue }
    const id = (head.match(/^#\s*plugin:\s*([\w.-]+)/m) || [])[1]
    const layer = (head.match(/^#\s*layer:\s*([a-z-]+)/m) || [])[1]
    if (!id || !layer) continue
    const nice = (head.match(/^#\s*name:\s*(.+)$/m) || [])[1] || id
    const dimsRaw = (head.match(/^#\s*dims:[ \t]*(.*)$/m) || [])[1] || ''
    const dims = dimsRaw.split(',').map((s) => s.trim()).filter(Boolean)
    out.push({ id, layer, name: nice.trim(), entry: path.relative(BASE, file).replace(/\\/g, '/'), source: 'header', dims })
  }
  return out
}

/** 推断兜底：没声明、但文件名像某个层的脚本，登记成 confirmed:false */
function inferLoose(reg) {
  const knownIds = new Set(reg.plugins.map((p) => p.id))
  const knownEntries = new Set(reg.plugins.map((p) => p.entry))
  const files = []
  walkFiles(path.join(BASE, 'loop'), 0, files)
  let added = 0
  for (const file of files) {
    if (!file.endsWith('.py')) continue
    const base = path.basename(file, '.py')
    if (/^(_|__|test_|conftest)/.test(base)) continue
    const rel = path.relative(BASE, file).replace(/\\/g, '/')
    if (knownEntries.has(rel) || knownIds.has(base)) continue
    const hit = INFER.find(([re]) => re.test(base))
    if (!hit) continue
    reg.plugins.push({ id: base, layer: hit[1], name: base, entry: rel, source: 'inferred', confirmed: false })
    knownIds.add(base)
    knownEntries.add(rel)
    added++
  }
  return added
}

/** 登记表 + 扫描合并：声明式的一律 confirmed；推断出来的等确认 */
function discover() {
  const reg = loadRegistry()
  const byId = new Map(reg.plugins.map((p) => [p.id, p]))
  let dirty = false
  for (const d of readDeclarations()) {
    const cur = byId.get(d.id)
    if (!cur) {
      const e = { id: d.id, layer: d.layer, name: d.name, entry: d.entry, source: d.source, confirmed: true }
      if (d.dims && d.dims.length) e.dims = d.dims
      reg.plugins.push(e)
      byId.set(d.id, e)
      dirty = true
    } else if (cur.entry !== d.entry || cur.layer !== d.layer || cur.name !== d.name
      || String((cur.dims || []).join(',')) !== String((d.dims || []).join(','))) {
      Object.assign(cur, { layer: d.layer, name: d.name, entry: d.entry, source: d.source })
      if (d.dims && d.dims.length) cur.dims = d.dims
      dirty = true
    }
  }
  if (inferLoose(reg)) dirty = true
  if (dirty) saveRegistry(reg)
  return reg
}

/** 插槽视图：每层已装哪些插件（存 modules.json 的 modules[id].plugins） */
function slotList(store, reg) {
  return Object.keys(store.modules)
    .filter((id) => id !== 'core')
    .map((id) => {
      const m = store.modules[id]
      const plugins = Array.isArray(m.plugins) ? m.plugins : []
      const pending = reg.plugins
        .filter((p) => !p.confirmed && p.layer === id)
        .map((p) => ({ id: p.id, name: p.name, source: p.source }))
      return { id, name: m.name, kind: m.kind, on: !!m.on, plugins, pending }
    })
}

function readModules() {
  try {
    const store = JSON.parse(fs.readFileSync(MODULES, 'utf8'))
    if (store && store.modules && Object.keys(store.modules).length) return store
  } catch { /* 文件不在或坏了，退回默认值 */ }
  return JSON.parse(JSON.stringify(EMPTY_MODULES))
}

const argv = process.argv.slice(2)
const portArg = argv.indexOf('--port')
const PORT = Number(portArg >= 0 ? argv[portArg + 1] : (process.env.AGILOOP_PORT || 5942))

let cache = { at: 0, live: null }

function liveState() {
  const now = Date.now()
  if (cache.live && now - cache.at < 15000) return cache.live
  const script = path.join(ROOT, 'dashboard', 'build_app.py')
  if (!fs.existsSync(script)) return null
  const r = spawnSync(PY, [script, '--check', '--base', BASE], {
    encoding: 'utf8',
    timeout: 25000,
    windowsHide: true,
    env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' },
  })
  let live = null
  try { live = JSON.parse(r.stdout) } catch { live = null }
  cache = { at: now, live }
  return live
}

function send(res, status, body, headers = {}) {
  res.writeHead(status, {
    'cache-control': 'no-store',
    // 面板在 DSH 页面里嵌的是 iframe，健康检查走跨源 fetch，需要放行。
    'access-control-allow-origin': '*',
    ...headers,
  })
  res.end(body)
}

function sendJson(res, status, body) {
  send(res, status, JSON.stringify(body), { 'content-type': 'application/json; charset=utf-8' })
}

function handle(req, res) {
  const url = new URL(req.url, `http://127.0.0.1:${PORT}`)
  const p = decodeURIComponent(url.pathname)

  if (p === '/' ) {
    res.writeHead(302, { location: '/agiloop/' })
    return res.end()
  }

  // 尾斜杠是必需的：页面里 assets/... 是相对路径
  if (p === '/agiloop') {
    res.writeHead(302, { location: '/agiloop/' + (url.search || '') })
    return res.end()
  }

  if (p === '/agiloop/' || p === '/agiloop/index.html') {
    if (!fs.existsSync(PAGE)) return send(res, 404, 'page not found')
    const html = fs.readFileSync(PAGE, 'utf8')
    return send(res, 200, html, { 'content-type': 'text/html; charset=utf-8' })
  }

  if (p.startsWith('/agiloop/assets/')) {
    const file = path.basename(p.slice('/agiloop/assets/'.length))
    const target = path.join(ASSETS, file)
    if (!target.startsWith(ASSETS) || !fs.existsSync(target)) return send(res, 404, 'not found')
    const ext = path.extname(file).toLowerCase()
    const type = ext === '.jpg' || ext === '.jpeg' ? 'image/jpeg'
      : ext === '.svg' ? 'image/svg+xml'
      : ext === '.webp' ? 'image/webp'
      : 'image/png'
    return send(res, 200, fs.readFileSync(target), { 'content-type': type, 'cache-control': 'public, max-age=3600' })
  }

  if (p === '/api/agiloop/state' && req.method === 'GET') {
    const live = liveState()
    if (!live) return sendJson(res, 200, { ok: false, error: 'build_app.py 没跑通（看 AGILOOP_PY / AGILOOP_ROOT）' })
    return sendJson(res, 200, { ok: true, live })
  }

  if (p === '/api/agiloop/modules' && req.method === 'GET') {
    const store = readModules()
    return sendJson(res, 200, { ok: true, on: Object.keys(store.modules).filter((id) => store.modules[id].on), store })
  }

  if (p === '/api/agiloop/slots' && req.method === 'GET') {
    const store = readModules()
    const reg = discover()
    return sendJson(res, 200, { ok: true, core: !!store.modules.core?.on, slots: slotList(store, reg) })
  }

  // 某个插槽里能装的本地插件：登记表 + 扫描合并，只给已确认的
  if (p === '/api/agiloop/plugins' && req.method === 'GET') {
    const layer = url.searchParams.get('layer') || ''
    const store = readModules()
    const reg = discover()
    const installed = new Set(Array.isArray(store.modules[layer]?.plugins) ? store.modules[layer].plugins : [])
    const all = reg.plugins.filter((x) => x.layer === layer && x.confirmed)
    return sendJson(res, 200, {
      ok: true,
      layer,
      plugins: all.map((x) => ({
        id: x.id, layer: x.layer, name: x.name, entry: x.entry,
        source: x.source, installed: installed.has(x.id),
      })),
    })
  }

  // 把推断出来的条目确认归层（黄灯变绿）
  if (p === '/api/agiloop/confirm' && req.method === 'POST') {
    let raw = ''
    req.on('data', (c) => { raw += c })
    req.on('end', () => {
      let body = {}
      try { body = JSON.parse(raw || '{}') } catch { body = {} }
      const reg = discover()
      const item = reg.plugins.find((x) => x.id === body.plugin)
      if (!item) return sendJson(res, 404, { ok: false, error: '登记表里没有这个插件' })
      if (body.layer) item.layer = body.layer
      item.confirmed = true
      saveRegistry(reg)
      return sendJson(res, 200, { ok: true, plugin: item.id, layer: item.layer })
    })
    return
  }

  if ((p === '/api/agiloop/install' || p === '/api/agiloop/unplug') && req.method === 'POST') {
    let raw = ''
    req.on('data', (c) => { raw += c })
    req.on('end', () => {
      let body = {}
      try { body = JSON.parse(raw || '{}') } catch { body = {} }
      const layer = body.layer
      const plugin = body.plugin
      if (!layer || !plugin) return sendJson(res, 400, { ok: false, error: '缺 layer / plugin' })
      const store = readModules()
      const mod = store.modules[layer]
      if (!mod) return sendJson(res, 404, { ok: false, error: '没有这个插槽' })
      if (p === '/api/agiloop/install') {
        // 没确认归层的插件不进链路：先让面板把它列成待确认
        const reg = discover()
        const item = reg.plugins.find((x) => x.id === plugin)
        if (!item) return sendJson(res, 404, { ok: false, error: '本地没找到这个插件（先放进 loop/ 再点 + 搜）' })
        if (!item.confirmed) return sendJson(res, 409, { ok: false, error: '这个插件是推断归层的，先确认' })
        if (item.layer !== layer) return sendJson(res, 409, { ok: false, error: `它归在 ${item.layer} 层，不在 ${layer}` })
      }
      const list = Array.isArray(mod.plugins) ? mod.plugins.slice() : []
      if (p === '/api/agiloop/install') {
        if (!list.includes(plugin)) list.push(plugin)
      } else {
        const i = list.indexOf(plugin)
        if (i >= 0) list.splice(i, 1)
      }
      mod.plugins = list
      mod.on = list.length > 0
      store.updated = new Date().toISOString()
      fs.writeFileSync(MODULES, JSON.stringify(store, null, 2), 'utf8')
      return sendJson(res, 200, { ok: true, layer, plugins: list })
    })
    return
  }

  if (p === '/api/agiloop/toggle' && req.method === 'POST') {
    let raw = ''
    req.on('data', (c) => { raw += c })
    req.on('end', () => {
      let body = {}
      try { body = JSON.parse(raw || '{}') } catch { body = {} }
      if (!body.id) return sendJson(res, 400, { ok: false, error: '缺 id' })
      const store = readModules()
      if (!store.modules[body.id]) return sendJson(res, 404, { ok: false, error: '没有这个模块' })
      store.modules[body.id].on = !!body.on
      store.updated = new Date().toISOString()
      fs.writeFileSync(MODULES, JSON.stringify(store, null, 2), 'utf8')
      return sendJson(res, 200, { ok: true, id: body.id, on: !!body.on })
    })
    return
  }

  // 每层自己的视图（结构各层不同，由 layerView 生成）
  if (p === '/api/agiloop/layer' && req.method === 'GET') {
    const id = url.searchParams.get('id') || ''
    try {
      return sendJson(res, 200, { ok: true, id, blocks: layerView(id) })
    } catch (error) {
      return sendJson(res, 500, { ok: false, error: String(error && error.message || error) })
    }
  }

  // 情绪层：按「已装插件各自声明了哪些维度」来决定面板列什么（插件头 # dims:）
  if (p === '/api/agiloop/heart' && req.method === 'GET') {
    const store = readModules()
    const reg = discover()
    const installed = Array.isArray(store.modules.heart?.plugins) ? store.modules.heart.plugins : []
    let mood = null
    try { mood = JSON.parse(fs.readFileSync(path.join(BASE, 'loop', 'mood', 'mood.json'), 'utf8')) } catch { mood = null }
    const values = (mood && mood.v) || {}
    const tiers = (mood && mood.tiers) || {}
    const pulseEvents = readRecords(path.join(BASE, 'loop', 'pulse', 'events.jsonl'))
    const pulseToday = new Date(); pulseToday.setHours(0, 0, 0, 0)
    const pulseN = pulseEvents.filter((e) => recTime(e) >= pulseToday.getTime()).length
    const pulseLast = pulseEvents.filter((e) => recTime(e) > 0).sort((a, b) => recTime(b) - recTime(a))[0]
    const HEART_LABELS = {
      joy: '愉悦', closeness: '亲近', calm: '安心', wonder: '惊奇',
      energy: '精力', stress: '压力', bored: '无聊',
    }
    // 双极轴：50 是中点，两端相反（与 loop/mood/mood.py 的 EMO 定义一致）
    const HEART_AXIS = {
      joy: ['开心', '生气'], closeness: ['亲近', '疏远'],
      calm: ['踏实', '担心'], wonder: ['惊奇', '平淡'],
    }
    const groups = installed.map((pid) => {
      const item = reg.plugins.find((x) => x.id === pid) || {}
      const dims = Array.isArray(item.dims) ? item.dims : []
      let stats = null
      if (pid === 'pulse') {
        stats = [['今日事件', `${pulseN} 条`], ['最近一条', pulseLast ? agoText(recTime(pulseLast)) : '还没有记录']]
      }
      return {
        plugin: pid,
        name: item.name || pid,
        stats,
        dims: dims.map((k) => ({
          k,
          label: HEART_LABELS[k] || k,
          axis: HEART_AXIS[k] || null,
          v: Number(values[k]) || 0,
          tier: typeof tiers[k] === 'string' ? tiers[k] : '',
          known: Object.prototype.hasOwnProperty.call(values, k),
        })),
      }
    })
    return sendJson(res, 200, {
      ok: true,
      at: mood && mood.at ? new Date(mood.at * 1000).toISOString() : null,
      line: (mood && mood.line) || '',
      groups,
    })
  }

  // 情绪层旧接口：mood.json 的全量维度（保留给直接调试用）
  if (p === '/api/agiloop/mood' && req.method === 'GET') {
    let mood = null
    try { mood = JSON.parse(fs.readFileSync(path.join(BASE, 'loop', 'mood', 'mood.json'), 'utf8')) } catch { mood = null }
    if (!mood || !mood.v) return sendJson(res, 200, { ok: false, error: '读不到 loop/mood/mood.json' })
    const tiers = mood.tiers || {}
    const dims = Object.keys(mood.v).map((k) => ({
      k,
      v: Number(mood.v[k]) || 0,
      tier: typeof tiers[k] === 'string' ? tiers[k] : '',
      enabled: Array.isArray(mood.enabled) && mood.enabled.includes(k),
    }))
    return sendJson(res, 200, {
      ok: true, at: mood.at ? new Date(mood.at * 1000).toISOString() : null,
      line: mood.line || '', dims,
    })
  }

  // 某个插槽的细节数据：最近事件 + 近 7 天计数（都从各层自己的落盘文件读，不编）
  if (p === '/api/agiloop/slot' && req.method === 'GET') {
    const id = url.searchParams.get('id') || ''
    const files = SLOT_LOGS[id] || []
    const now = Date.now()
    const recs = []
    for (const rel of files) {
      for (const o of readRecords(path.join(BASE, rel))) {
        recs.push({ t: recTime(o), text: recText(o), file: rel, kind: (o && typeof o.kind === 'string') ? o.kind : '' })
      }
    }
    const withT = recs.filter((r) => r.t && r.t <= now + 60_000).sort((a, b) => b.t - a.t)
    const days = []
    for (let i = 6; i >= 0; i--) {
      const d = new Date(now - i * 86_400_000)
      days.push({ key: `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`, d: `${d.getMonth() + 1}/${d.getDate()}`, n: 0 })
    }
    const byKey = new Map(days.map((x) => [x.key, x]))
    for (const r of withT) {
      const d = new Date(r.t)
      const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
      const hit = byKey.get(key)
      if (hit) hit.n++
    }
    return sendJson(res, 200, {
      ok: true,
      id,
      sources: files.length,
      total: withT.length,
      last: withT[0]?.t || null,
      events: withT.slice(0, 6).map((r) => ({ at: new Date(r.t).toISOString(), text: r.text, file: r.file, kind: r.kind })),
      daily: days,
    })
  }

  send(res, 404, 'not found')
}

const server = http.createServer((req, res) => {
  try { handle(req, res) } catch (error) {
    send(res, 500, String(error?.stack || error))
  }
})

server.listen(PORT, '127.0.0.1', () => {
  console.log(`[agiloop] http://127.0.0.1:${PORT}/agiloop/  root=${ROOT} base=${BASE}`)
})




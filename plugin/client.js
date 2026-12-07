/**
 * dsh-agiloop — 浏览器半。
 *
 * 左侧栏一级入口「AGI-LOOP」+ 主面板：内嵌本地面板服务（serve.mjs，默认 5942）。
 * 面板本身是独立页面，这里只负责入口、健康检查与退路（系统浏览器打开）。
 *
 * 普通脚本、无构建：React 来自页面的模块表。
 * SPDX-License-Identifier: MIT
 */

window.__ModuleLoader__.load({
  id: 'dsh-agiloop',
  factory(require) {
    const React = require('react')
    const h = React.createElement
    const { useEffect, useRef, useState } = React

    const PANEL = 'agiloop'
    const PORT = 5942
    const ORIGIN = `http://127.0.0.1:${PORT}`
    const PAGE = `${ORIGIN}/agiloop/`

    const CSS = `
      .al-root { display: flex; flex-direction: column; height: 100%; min-height: 0; background: #07090c; }
      .al-frame { flex: 1; height: 100%; width: 100%; border: 0; display: block; background: #07090c; }
      .al-foot { display: flex; align-items: center; gap: 10px; padding: 6px 12px;
        font-size: 11.5px; color: var(--dsw-alias-text-secondary, #9aa3ad);
        border-top: 1px solid rgba(128, 128, 128, .18); }
      .al-dot { width: 7px; height: 7px; border-radius: 50%; background: #4caf7d; flex: none; }
      .al-dot.down { background: #d2574e; }
      .al-dot.check { background: #c8962f; }
      .al-foot a { color: inherit; text-decoration: none; border-bottom: 1px dotted currentColor; opacity: .85; }
      .al-foot a:hover { opacity: 1; }
      .al-spacer { flex: 1; }
      .al-btn { border: 1px solid rgba(128, 128, 128, .4); background: rgba(128, 128, 128, .1);
        color: inherit; font: inherit; padding: 3px 9px; border-radius: 6px; cursor: pointer; }
      .al-wrap { flex: 1; min-height: 0; position: relative; display: flex; flex-direction: column; }
      .al-hint { position: absolute; inset: 0; display: flex; flex-direction: column;
        align-items: center; justify-content: center; gap: 8px; text-align: center;
        font-size: 12.5px; color: #9aa3ad; padding: 24px; }
      .al-hint b { color: #e6e9ec; font-size: 14px; font-weight: 600; }
    `

    function Icon() {
      return h('svg', { viewBox: '0 0 24 24', width: 16, height: 16, fill: 'none',
        stroke: 'currentColor', strokeWidth: 1.7, 'aria-hidden': true },
      h('path', { d: 'M20 12a8 8 0 1 1-2.3-5.6' }),
      h('path', { d: 'M20 4v4.5h-4.5' }))
    }

    function Panel() {
      const [phase, setPhase] = useState('check')
      const [tick, setTick] = useState(0)
      const alive = useRef(true)

      useEffect(() => () => { alive.current = false }, [])

      useEffect(() => {
        let timer
        const check = async () => {
          setPhase('check')
          const ctl = new AbortController()
          timer = setTimeout(() => ctl.abort(), 2500)
          try {
            const r = await fetch(`${ORIGIN}/api/agiloop/state`, { signal: ctl.signal, cache: 'no-store' })
            if (!alive.current) return
            setPhase(r.ok ? 'ok' : 'down')
          } catch {
            if (alive.current) setPhase('down')
          } finally {
            clearTimeout(timer)
          }
        }
        void check()
        return () => { clearTimeout(timer) }
      }, [tick])

      const dot = phase === 'ok' ? 'al-dot' : phase === 'check' ? 'al-dot check' : 'al-dot down'
      const text = phase === 'ok' ? '面板服务正常 · 5942'
        : phase === 'check' ? '正在连接面板服务 · 5942'
        : '面板服务没响应 · 先跑 agi-loop\\start-panel.ps1'

      return h('div', { className: 'al-root' },
        h('style', null, CSS),
        phase === 'down'
          ? h('div', { className: 'al-wrap' },
            h('div', { className: 'al-hint' },
              h('b', null, '面板服务没起来'),
              h('div', null, `127.0.0.1:${PORT} 连不上。`),
              h('div', null, '也可以在仓库目录手动跑：'),
              h('div', { style: { fontFamily: 'Consolas, monospace', fontSize: '11.5px' } },
                'node serve.mjs --port 5942')))
          : h('div', { className: 'al-wrap' },
            h('iframe', {
              className: 'al-frame',
              key: `frame-${tick}`,
              src: PAGE,
              title: 'AGI-LOOP',
              allow: 'same-origin',
              referrerPolicy: 'no-referrer',
            })),
        h('div', { className: 'al-foot' },
          h('span', { className: dot }),
          h('span', null, text),
          h('span', { className: 'al-spacer' }),
          h('a', { href: PAGE, target: '_blank', rel: 'noreferrer' }, '在系统浏览器打开'),
          h('button', { className: 'al-btn', onClick: () => setTick((n) => n + 1) }, '重试')))
    }

    return {
      inject: ['slots'],
      apply(ctx) {
        try {
          ctx.slots.inject('main', () => ctx.slots.register({ name: 'main', key: PANEL }, Panel))
        } catch (e) { console.error('[agiloop] main slot failed', e) }
        try {
          ctx.slots.inject('sidebar.panellist', () => ctx.slots.register({
            name: 'sidebar.panellist', id: PANEL, order: 45, label: () => 'AGI-LOOP',
          }, Icon))
        } catch (e) { console.error('[agiloop] sidebar slot failed', e) }
      },
    }
  },
})

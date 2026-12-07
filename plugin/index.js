/**
 * dsh-agiloop — AGI-LOOP 的宿主半。
 *
 * 只做一件事：保证本地面板服务（serve.mjs，默认 5942）活着。
 * 页面与数据都在那个进程里，浏览器半通过 iframe 显示它。
 *
 * 配置走环境变量：
 *   AGILOOP_ROOT  AGI-LOOP 仓库根（默认 ~/AGI-Loop）
 *   AGILOOP_BASE  数据根，含 loop/（默认同 AGILOOP_ROOT）
 *   AGILOOP_PORT  端口（默认 5942）
 *
 * SPDX-License-Identifier: MIT
 */

import net from 'node:net'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { spawn } from 'node:child_process'

export const name = 'dsh-agiloop'
export const inject = []

// AGI-LOOP 仓库的位置：默认 ~/AGI-Loop，可用 AGILOOP_ROOT 覆盖。
// 数据根（含 loop/）默认与仓库同级，可用 AGILOOP_BASE 覆盖。
const ROOT = process.env.AGILOOP_ROOT || path.join(os.homedir(), 'AGI-Loop')
const BASE = process.env.AGILOOP_BASE || ROOT
const PORT = Number(process.env.AGILOOP_PORT || 5942)
const SERVE = path.join(ROOT, 'serve.mjs')

function listening(port, host = '127.0.0.1') {
  return new Promise((resolve) => {
    const socket = net.connect({ host, port })
    const done = (value) => {
      socket.removeAllListeners()
      socket.destroy()
      resolve(value)
    }
    socket.setTimeout(600)
    socket.once('connect', () => done(true))
    socket.once('timeout', () => done(false))
    socket.once('error', () => done(false))
  })
}

function launch() {
  if (!fs.existsSync(SERVE)) {
    console.error(`[agiloop] 找不到 ${SERVE}：请把 AGILOOP_ROOT 指向 AGI-LOOP 仓库目录`)
    return null
  }
  const child = spawn(process.execPath, [SERVE, '--port', String(PORT)], {
    cwd: ROOT,
    detached: true,
    stdio: 'ignore',
    windowsHide: true,
    env: {
      ...process.env,
      // DSH 的 process.execPath 是 Electron 主程序；带这个变量才当 node 用。
      ELECTRON_RUN_AS_NODE: '1',
      AGILOOP_ROOT: ROOT,
      AGILOOP_BASE: BASE,
    },
  })
  child.once('error', (error) => {
    console.error(`[agiloop] 启动面板服务失败：${error?.message || error}`)
  })
  child.unref()
  return child
}

async function ensure() {
  if (await listening(PORT)) return 'running'
  launch()
  // 给进程一点时间起监听，失败不在启动路径上阻塞 DSH。
  for (let i = 0; i < 10; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 200))
    if (await listening(PORT)) return 'started'
  }
  return 'pending'
}

export function apply(ctx) {
  ctx.effect(() => {
    let stopped = false
    void ensure().then((state) => {
      if (!stopped) console.log(`[agiloop] 面板服务 ${PORT}: ${state}`)
    }).catch((error) => {
      console.error(`[agiloop] 确保面板服务失败：${error?.message || error}`)
    })

    const timer = setInterval(() => {
      if (!stopped) void ensure().catch(() => {})
    }, 120_000)
    timer.unref?.()

    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, 'agiloop: ensure panel service')
}

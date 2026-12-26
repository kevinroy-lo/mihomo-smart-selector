import fs from 'node:fs/promises'
import { existsSync } from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import net from 'node:net'
import { spawn, execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { once } from 'node:events'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../../', import.meta.url))
const fixtureToken = 'browser-lan-test-value'
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
async function freePort() {
  const socket = net.createServer()
  await new Promise((resolve) => socket.listen(0, '127.0.0.1', resolve))
  const port = socket.address().port
  await new Promise((resolve) => socket.close(resolve))
  return port
}

async function seedStewardFeed(feedDir) {
  await fs.mkdir(path.join(feedDir, 'managed'), { recursive: true, mode: 0o700 })
  const sourceDocument = JSON.stringify({
    sources: [
      {
        id: 'source-demo-001',
        name: '演示主订阅',
        url: 'https://feeds.example.com/demo.yaml',
        enabled: true,
      },
    ],
    required: ['ALL'],
  })
  const sourceRaw = sourceDocument + '\n'
  await fs.writeFile(path.join(feedDir, 'managed/sources.json'), sourceRaw, { mode: 0o600 })
  const sourceRevision = createHash('sha256').update(sourceRaw).digest('hex')
  await fs.writeFile(
    path.join(feedDir, 'summary.json'),
    JSON.stringify({
      Revision: sourceRevision,
      Rows: {
        'source-demo-001': {
          At: Math.floor(Date.now() / 1000) - 60,
          Next: Math.floor(Date.now() / 1000) + 300,
          Until: Math.floor(Date.now() / 1000) + 300,
          Errors: 0,
          Candidates: 12,
          Healthy: 8,
          Refresh: 1,
        },
      },
    }),
    { mode: 0o600 },
  )
  const now = Math.floor(Date.now() / 1000)
  await fs.writeFile(
    path.join(feedDir, 'pool.json'),
    JSON.stringify({
      at: now,
      total: 2,
      nodes: [
        {
          id: 'abcdef0123456789',
          name: 'JP-Tokyo-01',
          source: '演示主订阅',
          region: 'JP',
          protocol: 'vless',
          score: 96.5,
          delay_ms: 82,
          success_rate: 0.998,
          policies: ['ALL', 'AI', 'JP'],
          last_probe: now - 45,
        },
        {
          id: '1234567890abcdef',
          name: 'HK-Central-02',
          source: '演示主订阅',
          region: 'HK',
          protocol: 'vmess',
          score: 91.2,
          delay_ms: 126,
          success_rate: 0.992,
          policies: ['ALL', 'HK'],
          last_probe: now - 45,
        },
      ],
    }),
    { mode: 0o600 },
  )
  await fs.writeFile(
    path.join(feedDir, 'current.json'),
    JSON.stringify({
      at: now,
      expires: now + 600,
      counts: { ALL: 2, AI: 1, JP: 1, HK: 1 },
      total: 2,
      cooling: 0,
      openbox: 'proxies:\n  - name: JP-Tokyo-01\n    type: vless\n',
      sr: 'vmess://e2e-placeholder-node',
    }),
    { mode: 0o600 },
  )
  const publication = {
    at: now,
    expires: now + 600,
    counts: { ALL: 2, AI: 1, JP: 1, HK: 1 },
    total: 2,
  }
  await fs.writeFile(
    path.join(feedDir, 'publication.json'),
    JSON.stringify({
      ...publication,
      revision: createHash('sha256').update(JSON.stringify(publication)).digest('hex'),
    }),
    { mode: 0o600 },
  )
  await fs.writeFile(
    path.join(feedDir, 'openbox.key'),
    'e2e-openbox-key-012345678901234567890123',
    {
      mode: 0o600,
    },
  )
  await fs.writeFile(path.join(feedDir, 'sr.key'), 'e2e-sr-key-0123456789012345678901234567', {
    mode: 0o600,
  })
}

export default async function setup() {
  const run = await fs.mkdtemp(path.join(os.tmpdir(), 'mss-browser-fixture-'))
  const feedDir = path.join(run, 'feed')
  const children = [],
    logs = []
  async function cleanup() {
    for (const child of children.reverse()) {
      if (child.exitCode !== null || child.signalCode !== null) continue
      const exited = once(child, 'exit')
      child.kill()
      const stopped = await Promise.race([exited.then(() => true), wait(5000).then(() => false)])
      if (!stopped) {
        child.kill('SIGKILL')
        await exited
      }
    }
    const target = path.resolve(run)
    if (
      path.dirname(target) !== path.resolve(os.tmpdir()) ||
      !path.basename(target).startsWith('mss-browser-fixture-')
    )
      throw new Error('Unexpected fixture directory')
    await fs.rm(target, { recursive: true, force: true })
  }
  try {
    const ext = process.platform === 'win32' ? '.exe' : ''
    const portable = path.join(root, '.tools/go/bin/go' + ext)
    const go = process.env.MSS_GO || (existsSync(portable) ? portable : 'go')
    for (const name of ['mihomo-mock', 'mihomo-smart-selector']) {
      execFileSync(go, ['build', '-o', path.join(run, name + ext), './cmd/' + name], {
        cwd: root,
        stdio: 'pipe',
        windowsHide: true,
      })
    }
    // Seed freshness-sensitive documents after compilation, not before it.
    await seedStewardFeed(feedDir)
    const appPort = await freePort()
    let mockPort = await freePort()
    while (mockPort === appPort) mockPort = await freePort()
    const config = (await fs.readFile(path.join(root, 'config.dev.example.yaml'), 'utf8'))
      .replace('127.0.0.1:8788', '127.0.0.1:' + appPort + '\n  api_token_env: MSS_E2E_API_TOKEN')
      .replace('127.0.0.1:9090', '127.0.0.1:' + mockPort)
      .replace(
        'data/dev-selector.db',
        JSON.stringify(path.join(run, 'selector.db').replaceAll('\\', '/')),
      )
    await fs.writeFile(path.join(run, 'config.yaml'), config)
    const env = { ...process.env, MSS_E2E_API_TOKEN: fixtureToken, STEWARD_FEED_DIR: feedDir }
    delete env.MIHOMO_SECRET
    function launch(name, args) {
      const child = spawn(path.join(run, name + ext), args, {
        cwd: root,
        env,
        windowsHide: true,
        stdio: ['ignore', 'ignore', 'pipe'],
      })
      child.stderr.on('data', (data) => logs.push(data.toString()))
      child.on('error', (error) => logs.push(error.message))
      children.push(child)
    }
    launch('mihomo-mock', [
      '-listen',
      '127.0.0.1:' + mockPort,
      '-delay-ms',
      '80',
      '-extra-groups',
      '2',
    ])
    launch('mihomo-smart-selector', ['-config', path.join(run, 'config.yaml')])
    const url = 'http://127.0.0.1:' + appPort
    for (let attempt = 0; attempt < 100; attempt++) {
      if (children.some((child) => child.exitCode !== null)) throw new Error(logs.join('\n'))
      try {
        if ((await fetch(url + '/api/v1/health', { signal: AbortSignal.timeout(1000) })).ok) {
          process.env.MSS_E2E_BASE_URL = url
          process.env.MSS_E2E_TOKEN = fixtureToken
          process.env.MSS_E2E_FEED_DIR = feedDir
          console.log('Local E2E service: ' + url)
          return cleanup
        }
      } catch {
        /* The isolated service is still starting. */
      }
      await wait(100)
    }
    throw new Error('Fixture did not start: ' + logs.join('\n'))
  } catch (error) {
    await cleanup()
    throw error
  }
}

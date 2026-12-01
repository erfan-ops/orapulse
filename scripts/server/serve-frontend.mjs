#!/usr/bin/env node
// Minimal dependency-free static server for frontend/dist with SPA fallback.
// Configure with ORAPULSE_FRONTEND_HOST (default 0.0.0.0) and
// ORAPULSE_FRONTEND_PORT (default 5173).

import { createReadStream, existsSync } from 'node:fs'
import { stat } from 'node:fs/promises'
import { createServer } from 'node:http'
import { extname, join, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'

const REPO_ROOT = resolve(fileURLToPath(new URL('../..', import.meta.url)))
const DIST_DIR = resolve(REPO_ROOT, 'frontend', 'dist')

const HOST = process.env.ORAPULSE_FRONTEND_HOST ?? '0.0.0.0'
const PORT_RAW = process.env.ORAPULSE_FRONTEND_PORT ?? '5173'
const PORT = Number(PORT_RAW)

const MIME_TYPES = new Map([
  ['.css', 'text/css; charset=utf-8'],
  ['.gif', 'image/gif'],
  ['.html', 'text/html; charset=utf-8'],
  ['.ico', 'image/x-icon'],
  ['.jpeg', 'image/jpeg'],
  ['.jpg', 'image/jpeg'],
  ['.js', 'text/javascript; charset=utf-8'],
  ['.json', 'application/json; charset=utf-8'],
  ['.map', 'application/json; charset=utf-8'],
  ['.png', 'image/png'],
  ['.svg', 'image/svg+xml'],
  ['.ttf', 'font/ttf'],
  ['.txt', 'text/plain; charset=utf-8'],
  ['.webp', 'image/webp'],
  ['.woff', 'font/woff'],
  ['.woff2', 'font/woff2'],
])

const BASE_HEADERS = {
  'X-Content-Type-Options': 'nosniff',
  'X-Frame-Options': 'DENY',
  'Referrer-Policy': 'no-referrer',
  'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
}

if (!Number.isInteger(PORT) || PORT < 1 || PORT > 65535) {
  console.error(`Invalid ORAPULSE_FRONTEND_PORT: ${PORT_RAW}`)
  process.exit(2)
}

if (!existsSync(join(DIST_DIR, 'index.html'))) {
  console.error(`Frontend build not found at ${DIST_DIR}. Build it on the workstation and redeploy.`)
  process.exit(1)
}

async function statFile(path) {
  try {
    return await stat(path)
  } catch (error) {
    if (error.code === 'ENOENT' || error.code === 'ENOTDIR') return null
    throw error
  }
}

async function pickFile(pathname) {
  let decoded
  try {
    decoded = decodeURIComponent(pathname)
  } catch {
    return null
  }
  if (decoded.includes('\0')) return null

  const candidate = resolve(DIST_DIR, `.${decoded}`)
  if (candidate !== DIST_DIR && !candidate.startsWith(DIST_DIR + sep)) return null

  let filePath = candidate
  let info = await statFile(filePath)
  if (info?.isDirectory()) {
    filePath = join(filePath, 'index.html')
    info = await statFile(filePath)
  }
  if (info?.isFile()) return { filePath, info }

  // Unknown paths with an extension (assets, maps, icons) are real 404s; extensionless
  // paths are React Router routes and fall back to the SPA shell.
  if (decoded.startsWith('/assets/') || extname(decoded) !== '') return null

  const indexPath = join(DIST_DIR, 'index.html')
  const indexInfo = await statFile(indexPath)
  if (!indexInfo?.isFile()) return null
  return { filePath: indexPath, info: indexInfo }
}

function respondPlain(res, status, message, extraHeaders = {}) {
  const body = `${message}\n`
  res.writeHead(status, {
    ...BASE_HEADERS,
    ...extraHeaders,
    'Content-Type': 'text/plain; charset=utf-8',
    'Content-Length': Buffer.byteLength(body),
    'Cache-Control': 'no-store',
  })
  res.end(body)
}

const server = createServer(async (req, res) => {
  try {
    if (req.method !== 'GET' && req.method !== 'HEAD') {
      respondPlain(res, 405, 'Method not allowed', { Allow: 'GET, HEAD' })
      return
    }

    const { pathname } = new URL(req.url ?? '/', 'http://localhost')
    const picked = await pickFile(pathname)
    if (picked === null) {
      respondPlain(res, 404, 'Not found')
      return
    }

    const { filePath, info } = picked
    let cacheControl = 'public, max-age=3600'
    if (filePath.endsWith('.html')) {
      cacheControl = 'no-cache'
    } else if (filePath.startsWith(join(DIST_DIR, 'assets') + sep)) {
      cacheControl = 'public, max-age=31536000, immutable'
    }

    res.writeHead(200, {
      ...BASE_HEADERS,
      'Content-Type': MIME_TYPES.get(extname(filePath).toLowerCase()) ?? 'application/octet-stream',
      'Content-Length': info.size,
      'Last-Modified': info.mtime.toUTCString(),
      'Cache-Control': cacheControl,
    })

    if (req.method === 'HEAD') {
      res.end()
      return
    }

    const stream = createReadStream(filePath)
    stream.on('error', (error) => {
      console.error(`Failed to read ${filePath}: ${error.message}`)
      res.destroy()
    })
    stream.pipe(res)
  } catch (error) {
    console.error(`Request failed: ${error instanceof Error ? error.message : String(error)}`)
    if (res.headersSent) {
      res.destroy()
    } else {
      respondPlain(res, 500, 'Internal server error')
    }
  }
})

server.on('error', (error) => {
  if (error.code === 'EADDRINUSE') {
    console.error(`Port ${PORT} on ${HOST} is already in use.`)
  } else {
    console.error(`Frontend server failed: ${error.message}`)
  }
  process.exit(1)
})

server.listen(PORT, HOST, () => {
  console.log(`OraPulse frontend listening on http://${HOST}:${PORT} (serving ${DIST_DIR})`)
})

function shutdown(signal) {
  console.log(`Received ${signal}; shutting down the frontend server.`)
  server.close(() => process.exit(0))
  setTimeout(() => process.exit(0), 5000).unref()
}

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => shutdown(signal))
}

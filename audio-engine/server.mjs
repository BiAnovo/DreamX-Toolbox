import { createServer } from 'node:http'
import { randomBytes, randomUUID } from 'node:crypto'
import { spawn } from 'node:child_process'
import { basename, dirname, extname, isAbsolute, join, normalize, relative, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createReadStream, constants as fsConstants } from 'node:fs'
import { mkdir, readdir, stat, copyFile, access } from 'node:fs/promises'

const PORT = Number(process.env.WORKBENCH_RUNTIME_PORT || 4317)
const FFMPEG_COMMAND = process.env.WORKBENCH_FFMPEG_PATH || 'ffmpeg'
const RUNTIME_TOKEN = process.env.WORKBENCH_RUNTIME_TOKEN || randomBytes(24).toString('hex')
process.env.WORKBENCH_RUNTIME_TOKEN = RUNTIME_TOKEN
const AUDIO_EXTENSIONS = new Set(['wav', 'mp3', 'ogg', 'flac', 'aif', 'aiff', 'm4a', 'aac'])
const MAX_JSON_BODY_BYTES = Number(process.env.WORKBENCH_MAX_JSON_BODY_BYTES || 1024 * 1024)
const MAX_TRANSCODE_BODY_BYTES = Number(process.env.WORKBENCH_MAX_TRANSCODE_BODY_BYTES || 50 * 1024 * 1024)
const TRANSCODE_TIMEOUT_MS = Number(process.env.WORKBENCH_TRANSCODE_TIMEOUT_MS || 30000)
const EXPOSE_CLIENT_TOKEN = process.env.WORKBENCH_EXPOSE_CLIENT_TOKEN === '1'
const executions = new Map()
const authorizedSourcePaths = new Set()
const authorizedOutputRoots = new Set()
const SERVICE_DIR = dirname(fileURLToPath(import.meta.url))
const APP_ROOT_DIR = dirname(SERVICE_DIR)
const DIST_DIR = join(APP_ROOT_DIR, 'dist')
const PICKER_HELPER_PATH = join(SERVICE_DIR, 'picker-helper.ps1')
const MIME_BY_EXT = new Map([
  ['.html', 'text/html; charset=utf-8'],
  ['.js', 'text/javascript; charset=utf-8'],
  ['.css', 'text/css; charset=utf-8'],
  ['.json', 'application/json; charset=utf-8'],
  ['.svg', 'image/svg+xml'],
  ['.ico', 'image/x-icon'],
  ['.png', 'image/png'],
  ['.jpg', 'image/jpeg'],
  ['.jpeg', 'image/jpeg'],
  ['.webp', 'image/webp'],
  ['.woff', 'font/woff'],
  ['.woff2', 'font/woff2'],
  ['mp3', 'audio/mpeg'],
  ['wav', 'audio/wav'],
  ['ogg', 'audio/ogg'],
  ['flac', 'audio/flac'],
  ['aif', 'audio/aiff'],
  ['aiff', 'audio/aiff'],
  ['m4a', 'audio/mp4'],
  ['aac', 'audio/aac'],
])

function isAllowedCorsOrigin(origin) {
  if (!origin || origin === 'null' || origin === 'file://') return true

  try {
    const parsed = new URL(origin)
    return (
      parsed.protocol === 'http:' &&
      ['127.0.0.1', 'localhost', '[::1]'].includes(parsed.hostname)
    )
  } catch {
    return false
  }
}

function setCorsHeaders(res, req = null) {
  const origin = req?.headers?.origin
  if (!res.hasHeader('Access-Control-Allow-Origin')) {
    if (origin && isAllowedCorsOrigin(origin)) {
      res.setHeader('Access-Control-Allow-Origin', origin)
    }
  }
  res.setHeader('Vary', 'Origin')
  res.setHeader('Access-Control-Allow-Methods', 'GET,POST,OPTIONS')
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type, X-Workbench-Runtime-Token')
}

function sendJson(res, statusCode, payload) {
  res.statusCode = statusCode
  setCorsHeaders(res)
  res.setHeader('Content-Type', 'application/json; charset=utf-8')
  res.end(JSON.stringify(payload))
}

function isSameOriginRuntimeRequest(req) {
  const origin = req.headers.origin
  const host = req.headers.host
  if (!origin || !host) return false

  try {
    const parsed = new URL(origin)
    return parsed.host === host && ['127.0.0.1', 'localhost', '[::1]'].includes(parsed.hostname)
  } catch {
    return false
  }
}

function isAuthorizedRequest(req) {
  const headerToken = String(req.headers['x-workbench-runtime-token'] || '')
  if (headerToken === RUNTIME_TOKEN) return true

  try {
    const requestUrl = new URL(req.url || '/', `http://127.0.0.1:${PORT}`)
    if (requestUrl.searchParams.get('token') === RUNTIME_TOKEN) return true
  } catch {
    return false
  }

  // Same-origin requests from the runtime's own served UI are allowed so
  // browser share mode can work without exposing APIs to other local pages.
  return isSameOriginRuntimeRequest(req)
}

function isSupportedAudioPath(filePath) {
  return AUDIO_EXTENSIONS.has(extname(filePath).replace(/^\./, '').toLowerCase())
}

function sendAudioFile(res, filePath, ext) {
  setCorsHeaders(res)
  res.statusCode = 200
  res.setHeader('Content-Type', MIME_BY_EXT.get(ext) || 'application/octet-stream')
  res.setHeader('Cache-Control', 'no-store')
  const stream = createReadStream(filePath)
  stream.on('error', () => {
    if (!res.headersSent) {
      sendJson(res, 500, createErrorPayload('AUDIO_STREAM_FAILED', 'Failed to stream the audio file.'))
      return
    }
    res.destroy()
  })
  stream.pipe(res)
}

function sendTranscodedAudio(req, res, ffmpegArgs, pipeInput = null) {
  setCorsHeaders(res, req)
  const child = spawn(FFMPEG_COMMAND, ffmpegArgs, {
    windowsHide: true,
    stdio: pipeInput ? ['pipe', 'pipe', 'pipe'] : ['ignore', 'pipe', 'pipe'],
  })
  let stderr = ''
  let responseStarted = false
  let failed = false
  const timeout = setTimeout(() => {
    child.kill()
    fail('PLAY_TRANSCODE_TIMEOUT', 'Audio transcoding exceeded the runtime time limit.', {
      timeoutMs: TRANSCODE_TIMEOUT_MS,
    })
  }, TRANSCODE_TIMEOUT_MS)

  const fail = (code, message, details = null) => {
    clearTimeout(timeout)
    failed = true
    if (responseStarted) {
      res.destroy()
      return
    }
    sendJson(res, code === 'PLAY_TRANSCODE_UNAVAILABLE' ? 503 : 500, createErrorPayload(code, message, details))
  }

  child.stdout.on('data', (chunk) => {
    if (failed) return
    if (!responseStarted) {
      responseStarted = true
      res.statusCode = 200
      res.setHeader('Content-Type', 'audio/wav')
      res.setHeader('Cache-Control', 'no-store')
    }
    res.write(chunk)
  })

  child.stdout.on('end', () => {
    if (responseStarted && !res.destroyed) {
      res.end()
    }
  })

  child.stderr.setEncoding('utf8')
  child.stderr.on('data', (chunk) => {
    stderr += chunk
    if (stderr.length > 4000) stderr = stderr.slice(-4000)
  })

  child.on('error', (error) => {
    fail('PLAY_TRANSCODE_UNAVAILABLE', 'FFmpeg is not available for audio playback transcoding.', {
      message: error.message,
    })
  })

  child.on('exit', (code, signal) => {
    clearTimeout(timeout)
    if (failed) return
    if (code === 0) {
      if (!responseStarted) {
        fail('PLAY_TRANSCODE_FAILED', 'FFmpeg did not produce playable audio data.', {
          exitCode: code,
          signal,
          stderr: stderr.trim() || null,
        })
      }
      return
    }
    fail('PLAY_TRANSCODE_FAILED', 'Failed to transcode the audio file for playback.', {
      exitCode: code,
      signal,
      stderr: stderr.trim() || null,
    })
  })

  if (pipeInput) {
    let inputBytes = 0
    pipeInput.on('data', (chunk) => {
      inputBytes += Buffer.byteLength(chunk)
      if (inputBytes <= MAX_TRANSCODE_BODY_BYTES || failed) return
      child.kill()
      fail('PLAY_TRANSCODE_TOO_LARGE', 'The audio upload is too large to transcode.', {
        limitBytes: MAX_TRANSCODE_BODY_BYTES,
      })
    })
    pipeInput.on('error', (error) => {
      child.stdin.destroy(error)
    })
    pipeInput.pipe(child.stdin)
  }
}

function sendTranscodedAudioFile(req, res, filePath) {
  sendTranscodedAudio(req, res, [
    '-hide_banner',
    '-loglevel',
    'error',
    '-i',
    filePath,
    '-f',
    'wav',
    '-acodec',
    'pcm_s16le',
    'pipe:1',
  ])
}

function sendTranscodedAudioRequest(req, res) {
  if (!validateBodySize(req, res, MAX_TRANSCODE_BODY_BYTES, 'PLAY_TRANSCODE_TOO_LARGE')) return
  sendTranscodedAudio(req, res, [
    '-hide_banner',
    '-loglevel',
    'error',
    '-i',
    'pipe:0',
    '-f',
    'wav',
    '-acodec',
    'pcm_s16le',
    'pipe:1',
  ], req)
}

function sendStaticFile(res, filePath) {
  res.statusCode = 200
  res.setHeader('Cache-Control', 'no-store')
  res.setHeader('Content-Type', MIME_BY_EXT.get(extname(filePath).toLowerCase()) || 'application/octet-stream')
  const stream = createReadStream(filePath)
  stream.on('error', () => {
    if (!res.headersSent) {
      sendJson(res, 500, createErrorPayload('STATIC_STREAM_FAILED', 'Failed to stream the static asset.'))
      return
    }
    res.destroy()
  })
  stream.pipe(res)
}

async function parseJsonBody(req) {
  const chunks = []
  let totalBytes = 0
  for await (const chunk of req) {
    const buffer = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk)
    totalBytes += buffer.length
    if (totalBytes > MAX_JSON_BODY_BYTES) {
      throw createErrorPayload('REQUEST_BODY_TOO_LARGE', 'The request body is too large.', {
        limitBytes: MAX_JSON_BODY_BYTES,
      })
    }
    chunks.push(buffer)
  }
  const raw = Buffer.concat(chunks).toString('utf8').trim()
  if (!raw) return {}
  return JSON.parse(raw)
}

function createErrorPayload(code, message, details = null) {
  return {
    ok: false,
    error: {
      code,
      message,
      details,
    },
  }
}

function normalizeErrorPayload(payload, fallbackCode = 'DIRECTORY_PICK_FAILED', fallbackMessage = 'Unknown runtime error.') {
  if (payload?.ok === false && payload?.error) {
    return payload
  }

  if (payload?.code && payload?.message) {
    return createErrorPayload(payload.code, payload.message, payload.details ?? null)
  }

  return createErrorPayload(fallbackCode, fallbackMessage)
}

async function resolveStaticAsset(urlValue) {
  const origin = new URL(urlValue, `http://127.0.0.1:${PORT}`)
  const pathname = decodeURIComponent(origin.pathname || '/')
  const requestedPath = pathname === '/' ? '/index.html' : pathname
  const normalizedPath = normalize(requestedPath).replace(/^(\.\.(\/|\\|$))+/, '')
  const assetPath = resolve(DIST_DIR, `.${normalizedPath}`)

  if (!assetPath.startsWith(resolve(DIST_DIR))) {
    throw createErrorPayload('STATIC_NOT_FOUND', 'The requested asset path is invalid.')
  }

  try {
    const assetStat = await stat(assetPath)
    if (assetStat.isFile()) {
      return assetPath
    }
  } catch {
    if (!extname(pathname)) {
      return join(DIST_DIR, 'index.html')
    }
    throw createErrorPayload('STATIC_NOT_FOUND', 'The requested static asset was not found.')
  }

  if (!extname(pathname)) {
    return join(DIST_DIR, 'index.html')
  }

  throw createErrorPayload('STATIC_NOT_FOUND', 'The requested static asset was not found.')
}

let pickerHelper = null
let pickerHelperReady = null
let pickerRequestQueue = Promise.resolve()
let pickerPendingRequest = null
let shuttingDown = false

function shutdownServer(server, exitCode = 0) {
  if (shuttingDown) return
  shuttingDown = true
  stopPickerHelper()
  server.close(() => {
    process.exit(exitCode)
  })
  setTimeout(() => {
    process.exit(exitCode)
  }, 1000).unref()
}

function stopPickerHelper() {
  if (pickerPendingRequest) {
    pickerPendingRequest.reject(
      createErrorPayload('DIRECTORY_PICK_FAILED', 'The picker helper exited before completing the directory request.'),
    )
    pickerPendingRequest = null
  }

  if (pickerHelper && !pickerHelper.killed) {
    pickerHelper.kill()
  }

  pickerHelper = null
  pickerHelperReady = null
}

function startPickerHelper() {
  const child = spawn(
    'powershell',
    ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', PICKER_HELPER_PATH],
    {
      windowsHide: true,
      stdio: ['pipe', 'pipe', 'pipe'],
    },
  )

  child.stdout.setEncoding('utf8')
  child.stderr.setEncoding('utf8')

  let stdoutBuffer = ''
  let stderrBuffer = ''

  child.stdout.on('data', (chunk) => {
    stdoutBuffer += chunk

    while (true) {
      const newlineIndex = stdoutBuffer.indexOf('\n')
      if (newlineIndex < 0) break

      const line = stdoutBuffer.slice(0, newlineIndex).replace(/\r$/, '').trim()
      stdoutBuffer = stdoutBuffer.slice(newlineIndex + 1)
      if (!line) continue

      if (!pickerPendingRequest) continue

      try {
        const payload = JSON.parse(line)
        pickerPendingRequest.resolve(payload)
      } catch {
        pickerPendingRequest.reject(
          createErrorPayload('DIRECTORY_PICK_FAILED', 'The picker helper returned an invalid response.', {
            line,
          }),
        )
      } finally {
        pickerPendingRequest = null
      }
    }
  })

  child.stderr.on('data', (chunk) => {
    stderrBuffer += chunk
  })

  child.on('error', (error) => {
    if (pickerPendingRequest) {
      pickerPendingRequest.reject(
        createErrorPayload('DIRECTORY_PICK_FAILED', 'Failed to launch the picker helper.', {
          message: error.message,
        }),
      )
      pickerPendingRequest = null
    }
    pickerHelper = null
    pickerHelperReady = null
  })

  child.on('exit', (code, signal) => {
    if (pickerPendingRequest) {
      pickerPendingRequest.reject(
        createErrorPayload('DIRECTORY_PICK_FAILED', 'The picker helper exited unexpectedly.', {
          exitCode: code,
          signal,
          stderr: stderrBuffer.trim() || null,
        }),
      )
      pickerPendingRequest = null
    }
    pickerHelper = null
    pickerHelperReady = null
  })

  pickerHelper = child
  pickerHelperReady = Promise.resolve(child)
  return child
}

async function ensurePickerHelper() {
  if (pickerHelper && !pickerHelper.killed && pickerHelper.exitCode == null) {
    return pickerHelper
  }

  if (pickerHelperReady) {
    return pickerHelperReady
  }

  return startPickerHelper()
}

async function pickDirectory() {
  if (process.platform !== 'win32') {
    return { canceled: false, error: createErrorPayload('UNSUPPORTED_PLATFORM', 'Directory picker is only implemented for Windows in phase 1.') }
  }

  const runRequest = async () => {
    const helper = await ensurePickerHelper()

    return await new Promise((resolve) => {
      pickerPendingRequest = {
        resolve(payload) {
          if (payload?.ok === false) {
            resolve({
              canceled: false,
              error: normalizeErrorPayload(
                payload,
                'DIRECTORY_PICK_FAILED',
                'The picker helper reported an unknown error.',
              ),
            })
            return
          }

          if (payload?.canceled) {
            resolve({ canceled: true })
            return
          }

          resolve({ canceled: false, path: String(payload?.path || '') })
        },
        reject(errorPayload) {
          resolve({
            canceled: false,
            error: normalizeErrorPayload(errorPayload),
          })
        },
      }

      helper.stdin.write(`${JSON.stringify({ action: 'pickDirectory' })}\n`, 'utf8', (error) => {
        if (!error) return
        if (pickerPendingRequest) {
          pickerPendingRequest.reject(
            createErrorPayload('DIRECTORY_PICK_FAILED', 'Failed to send the directory picker request.', {
              message: error.message,
            }),
          )
          pickerPendingRequest = null
        }
      })
    })
  }

  pickerRequestQueue = pickerRequestQueue.catch(() => {}).then(runRequest)
  return pickerRequestQueue
}

function toPosixPath(value) {
  return value.split(sep).join('/')
}

function validateBodySize(req, res, maxBytes, code) {
  const contentLength = Number(req.headers['content-length'] || 0)
  if (contentLength > maxBytes) {
    sendJson(res, 413, createErrorPayload(code, 'The request body is too large.', {
      limitBytes: maxBytes,
      contentLength,
    }))
    return false
  }
  return true
}

function isPathInside(parentPath, childPath) {
  const relativePath = relative(parentPath, childPath)
  return relativePath === '' || (!relativePath.startsWith('..') && !isAbsolute(relativePath))
}

function normalizeAbsolutePath(filePath) {
  const value = String(filePath || '').trim()
  if (!value || value.includes('\0')) {
    throw createErrorPayload('PATH_INVALID', 'Path is empty or invalid.')
  }
  return resolve(value)
}

function authorizeSourcePath(filePath) {
  authorizedSourcePaths.add(normalizeAbsolutePath(filePath))
}

function isAuthorizedSourcePath(filePath) {
  try {
    return authorizedSourcePaths.has(normalizeAbsolutePath(filePath))
  } catch {
    return false
  }
}

function authorizeOutputRoot(outputPath) {
  authorizedOutputRoots.add(normalizeAbsolutePath(outputPath))
}

function isAuthorizedOutputRoot(outputPath) {
  try {
    return authorizedOutputRoots.has(normalizeAbsolutePath(outputPath))
  } catch {
    return false
  }
}

function resolveExecutionTarget(outputPath, targetRelativePath) {
  const outputRoot = normalizeAbsolutePath(outputPath)
  const requestedPath = String(targetRelativePath || '').trim()

  if (!requestedPath || requestedPath.includes('\0')) {
    throw createErrorPayload('TARGET_PATH_INVALID', 'Target path is empty or invalid.')
  }

  if (/^[a-zA-Z]:/.test(requestedPath) || isAbsolute(requestedPath)) {
    throw createErrorPayload('TARGET_PATH_INVALID', 'Target path must be relative to the selected output directory.', {
      targetRelativePath: requestedPath,
    })
  }

  const normalizedRelativePath = normalize(requestedPath).replace(/^[/\\]+/, '')
  const targetAbsolutePath = resolve(outputRoot, normalizedRelativePath)

  if (!isPathInside(outputRoot, targetAbsolutePath)) {
    throw createErrorPayload('TARGET_PATH_INVALID', 'Target path escapes the selected output directory.', {
      targetRelativePath: requestedPath,
    })
  }

  return {
    targetAbsolutePath,
    targetRelativePath: toPosixPath(relative(outputRoot, targetAbsolutePath)),
  }
}

async function listFiles(rootPath, recursiveMode) {
  const entries = await readdir(rootPath, { withFileTypes: true })
  const files = []

  for (const entry of entries) {
    const absolutePath = join(rootPath, entry.name)
    if (entry.isFile()) {
      files.push(absolutePath)
      continue
    }
    if (recursiveMode && entry.isDirectory()) {
      files.push(...await listFiles(absolutePath, true))
    }
  }

  return files
}

async function buildImportRecords(rootPath, mode) {
  const rootAbsolutePath = normalizeAbsolutePath(rootPath)
  const recursiveMode = mode === 'recursive'
  const filePaths = await listFiles(rootAbsolutePath, recursiveMode)
  const files = []

  for (let index = 0; index < filePaths.length; index += 1) {
    const sourcePath = filePaths[index]
    if (!isSupportedAudioPath(sourcePath)) continue

    const fileStat = await stat(sourcePath)
    const relativePath = toPosixPath(relative(rootAbsolutePath, sourcePath))
    const relativeDir = dirname(relativePath)
    const ext = extname(sourcePath).replace(/^\./, '').toLowerCase()
    const audioName = basename(sourcePath, extname(sourcePath))
    files.push({
      id: String(files.length + 1),
      sourcePath: normalizeAbsolutePath(sourcePath),
      sourceRelativePath: relativePath,
      sourceDirPath: relativeDir === '.' ? '' : toPosixPath(relativeDir),
      audioName,
      ext,
      sizeBytes: fileStat.size,
      modifiedAt: fileStat.mtime.toISOString(),
      playable: true,
    })
  }

  return files
}

async function ensurePathReadable(filePath) {
  await access(filePath, fsConstants.R_OK)
}

async function executeCopy({ batchId, outputPath, items }) {
  const executionId = `exec-${randomUUID()}`
  const executedAt = new Date().toISOString()
  const conflicts = []
  const plannedItems = []

  if (!isAuthorizedOutputRoot(outputPath)) {
    return {
      ok: false,
      response: null,
      statusCode: 403,
      error: createErrorPayload('OUTPUT_PATH_UNAUTHORIZED', 'The output directory was not selected by this runtime session.'),
    }
  }

  const seenTargets = new Set()
  for (const item of items) {
    let sourcePath = ''
    let targetAbsolutePath = ''
    let targetRelativePath = ''

    try {
      sourcePath = normalizeAbsolutePath(item.sourcePath)
      const resolvedTarget = resolveExecutionTarget(outputPath, item.targetRelativePath)
      targetAbsolutePath = resolvedTarget.targetAbsolutePath
      targetRelativePath = resolvedTarget.targetRelativePath
    } catch (error) {
      const payload = normalizeErrorPayload(error, 'TARGET_PATH_INVALID', 'Execution plan path is invalid.')
      conflicts.push({
        itemId: item.itemId,
        code: payload.error.code,
        message: payload.error.message,
        targetPath: String(item.targetRelativePath || item.sourcePath || ''),
      })
      continue
    }

    if (seenTargets.has(targetAbsolutePath)) {
      conflicts.push({
        itemId: item.itemId,
        code: 'TARGET_ALREADY_EXISTS',
        message: 'Duplicate target path detected in the execution plan.',
        targetPath: targetAbsolutePath,
      })
      continue
    }
    seenTargets.add(targetAbsolutePath)
    plannedItems.push({
      ...item,
      sourcePath,
      targetAbsolutePath,
      targetRelativePath,
    })
  }

  if (conflicts.length > 0) {
    const blocked = {
      executionId,
      batchId,
      status: 'failed',
      executedAt,
      outputPath,
      summary: {
        total: items.length,
        succeeded: 0,
        failed: conflicts.length,
      },
      results: conflicts.map((conflict) => ({
        itemId: conflict.itemId,
        status: 'failed',
        outputPath: conflict.targetPath,
        error: {
          code: conflict.code,
          message: conflict.message,
        },
      })),
    }
    executions.set(executionId, blocked)
    return {
      ok: false,
      response: blocked,
      statusCode: 409,
      error: createErrorPayload('EXECUTION_BLOCKED_BY_CONFLICT', 'Execution was blocked because at least one target path conflicts with an existing file or another result.', {
        conflicts,
        executionId,
      }),
    }
  }

  const results = []
  for (const item of plannedItems) {
    const sourcePath = String(item.sourcePath || '')
    const targetAbsolutePath = item.targetAbsolutePath

    try {
      if (!isAuthorizedSourcePath(sourcePath)) {
        throw createErrorPayload('SOURCE_PATH_UNAUTHORIZED', 'The source file was not imported by this runtime session.')
      }
      await ensurePathReadable(sourcePath)
      await mkdir(dirname(targetAbsolutePath), { recursive: true })
      await copyFile(sourcePath, targetAbsolutePath)
      results.push({
        itemId: item.itemId,
        status: 'succeeded',
        outputPath: targetAbsolutePath,
        error: null,
      })
    } catch (error) {
      const payload = normalizeErrorPayload(error, 'COPY_FAILED', error instanceof Error ? error.message : 'Unknown copy error.')
      const code = error?.code === 'ENOENT' ? 'SOURCE_FILE_MISSING' : error?.code === 'EEXIST' ? 'TARGET_ALREADY_EXISTS' : payload.error.code
      results.push({
        itemId: item.itemId,
        status: 'failed',
        outputPath: targetAbsolutePath,
        error: {
          code,
          message: code === payload.error.code ? payload.error.message : error instanceof Error ? error.message : 'Unknown copy error.',
        },
      })
    }
  }

  const record = {
    executionId,
    batchId,
    status: results.every((item) => item.status === 'succeeded') ? 'succeeded' : 'failed',
    executedAt,
    outputPath,
    summary: {
      total: items.length,
      succeeded: results.filter((item) => item.status === 'succeeded').length,
      failed: results.filter((item) => item.status === 'failed').length,
    },
    results,
  }

  executions.set(executionId, record)
  return {
    ok: true,
    response: record,
    statusCode: 200,
  }
}

const server = createServer(async (req, res) => {
  setCorsHeaders(res, req)

  if (req.method === 'OPTIONS') {
    res.statusCode = 204
    res.end()
    return
  }

  if (req.method === 'GET' && req.url === '/api/runtime/client-config') {
    if (!EXPOSE_CLIENT_TOKEN) {
      sendJson(res, 404, createErrorPayload('NOT_FOUND', 'Route not found.'))
      return
    }
    sendJson(res, 200, {
      ok: true,
      runtimeBaseUrl: `http://127.0.0.1:${PORT}`,
      runtimeToken: RUNTIME_TOKEN,
    })
    return
  }

  if (req.url?.startsWith('/api/') && !isAuthorizedRequest(req)) {
    sendJson(res, 401, createErrorPayload('RUNTIME_UNAUTHORIZED', 'Runtime request is missing or using an invalid access token.'))
    return
  }

  try {
    if (req.method === 'GET' && req.url?.startsWith('/api/audio')) {
      const origin = new URL(req.url, `http://127.0.0.1:${PORT}`)
      const filePath = String(origin.searchParams.get('path') || '').trim()
      const ext = extname(filePath).replace(/^\./, '').toLowerCase()
      const shouldTranscode = origin.searchParams.get('transcode') === 'wav' || ext === 'aif' || ext === 'aiff'
      if (!filePath) {
        sendJson(res, 400, createErrorPayload('AUDIO_PATH_REQUIRED', 'A path query parameter is required for audio playback.'))
        return
      }
      if (!AUDIO_EXTENSIONS.has(ext)) {
        sendJson(res, 400, createErrorPayload('PLAY_FORMAT_UNSUPPORTED', 'The requested file extension is not supported for playback.', {
          path: filePath,
          ext,
        }))
        return
      }
      if (!isAuthorizedSourcePath(filePath)) {
        sendJson(res, 403, createErrorPayload('SOURCE_PATH_UNAUTHORIZED', 'The source file was not imported by this runtime session.'))
        return
      }

      try {
        await ensurePathReadable(filePath)
        if (shouldTranscode) {
          sendTranscodedAudioFile(req, res, filePath)
        } else {
          sendAudioFile(res, filePath, ext)
        }
      } catch (error) {
        sendJson(res, 404, createErrorPayload('PLAY_FILE_NOT_FOUND', error instanceof Error ? error.message : 'The requested audio file was not found.', {
          path: filePath,
        }))
      }
      return
    }

    if (req.method === 'POST' && req.url?.startsWith('/api/audio/transcode')) {
      const origin = new URL(req.url, `http://127.0.0.1:${PORT}`)
      const ext = String(origin.searchParams.get('ext') || '').replace(/^\./, '').toLowerCase()
      if (!AUDIO_EXTENSIONS.has(ext)) {
        sendJson(res, 400, createErrorPayload('PLAY_FORMAT_UNSUPPORTED', 'The requested file extension is not supported for playback.', {
          ext,
        }))
        return
      }
      sendTranscodedAudioRequest(req, res)
      return
    }

    if (req.method === 'POST' && req.url === '/api/runtime/pick-import-directory') {
      const result = await pickDirectory()
      if (result.error) {
        sendJson(res, 500, result.error)
        return
      }
      if (result.canceled) {
        sendJson(res, 200, { ok: false, canceled: true, error: { code: 'DIRECTORY_PICK_CANCELLED', message: 'Directory selection was cancelled.' } })
        return
      }
      sendJson(res, 200, { ok: true, canceled: false, rootPath: result.path })
      return
    }

    if (req.method === 'POST' && req.url === '/api/runtime/pick-output-directory') {
      const result = await pickDirectory()
      if (result.error) {
        sendJson(res, 500, result.error)
        return
      }
      if (result.canceled) {
        sendJson(res, 200, { ok: false, canceled: true, error: { code: 'DIRECTORY_PICK_CANCELLED', message: 'Directory selection was cancelled.' } })
        return
      }
      authorizeOutputRoot(result.path)
      sendJson(res, 200, { ok: true, canceled: false, outputPath: result.path })
      return
    }

    if (req.method === 'POST' && req.url === '/api/runtime/authorize-output-directory') {
      const body = await parseJsonBody(req)
      const outputPath = String(body.outputPath || '').trim()
      if (!outputPath) {
        sendJson(res, 400, createErrorPayload('OUTPUT_PATH_REQUIRED', 'An outputPath is required.'))
        return
      }
      authorizeOutputRoot(outputPath)
      sendJson(res, 200, { ok: true, outputPath: normalizeAbsolutePath(outputPath) })
      return
    }

    if (req.method === 'POST' && req.url === '/api/runtime/health') {
      sendJson(res, 200, {
        ok: true,
        status: 'ok',
        runtime: 'local-node',
      })
      return
    }

    if (req.method === 'POST' && req.url === '/api/runtime/shutdown') {
      sendJson(res, 200, {
        ok: true,
        status: 'shutting-down',
      })
      setImmediate(() => shutdownServer(server, 0))
      return
    }

    if (req.method === 'POST' && req.url === '/api/import/scan') {
      const body = await parseJsonBody(req)
      const rootPath = String(body.rootPath || '').trim()
      const mode = body.mode === 'recursive' ? 'recursive' : 'flat'
      if (!rootPath) {
        sendJson(res, 400, createErrorPayload('IMPORT_SCAN_FAILED', 'A rootPath is required for scanning.', {
          rootPath,
        }))
        return
      }

      try {
        const files = await buildImportRecords(rootPath, mode)
        files.forEach((file) => authorizeSourcePath(file.sourcePath))
        sendJson(res, 200, {
          ok: true,
          batchId: `batch-${randomUUID()}`,
          rootPath,
          rootName: basename(rootPath),
          files,
        })
      } catch (error) {
        sendJson(
          res,
          400,
          createErrorPayload('IMPORT_SCAN_FAILED', error instanceof Error ? error.message : 'Failed to scan the selected directory.', {
            rootPath,
            mode,
          }),
        )
      }
      return
    }

    if (req.method === 'POST' && req.url === '/api/execute/copy') {
      const body = await parseJsonBody(req)
      const batchId = String(body.batchId || '').trim()
      const outputPath = String(body.outputPath || '').trim()
      const items = Array.isArray(body.items) ? body.items : []

      if (!batchId || !outputPath || items.length === 0) {
        sendJson(res, 400, createErrorPayload('COPY_FAILED', 'batchId, outputPath, and items are required to execute a copy plan.'))
        return
      }

      const execution = await executeCopy({ batchId, outputPath, items })
      if (!execution.ok) {
        sendJson(res, execution.statusCode, execution.error)
        return
      }

      sendJson(res, execution.statusCode, {
        ok: true,
        ...execution.response,
      })
      return
    }

    if (req.method === 'GET' && req.url?.startsWith('/api/execute/')) {
      const executionId = req.url.split('/').pop()
      const execution = executionId ? executions.get(executionId) : null
      if (!execution) {
        sendJson(res, 404, createErrorPayload('EXECUTION_NOT_FOUND', 'The requested execution record was not found.'))
        return
      }
      sendJson(res, 200, {
        ok: true,
        ...execution,
      })
      return
    }

    if (req.method === 'GET') {
      try {
        const assetPath = await resolveStaticAsset(req.url || '/')
        sendStaticFile(res, assetPath)
      } catch (error) {
        const payload = error?.ok === false ? error : createErrorPayload('NOT_FOUND', 'Route not found.')
        sendJson(res, 404, payload)
      }
      return
    }

    sendJson(res, 404, createErrorPayload('NOT_FOUND', 'Route not found.'))
  } catch (error) {
    if (error?.ok === false && error?.error?.code === 'REQUEST_BODY_TOO_LARGE') {
      sendJson(res, 413, error)
      return
    }
    if (error instanceof SyntaxError) {
      sendJson(res, 400, createErrorPayload('REQUEST_JSON_INVALID', 'The request body is not valid JSON.'))
      return
    }
    sendJson(res, 500, createErrorPayload('INTERNAL_ERROR', error instanceof Error ? error.message : 'Unknown runtime error.'))
  }
})

server.listen(PORT, '127.0.0.1', () => {
  console.log(`Workbench local runtime listening on http://127.0.0.1:${PORT}`)
})

process.on('exit', () => {
  stopPickerHelper()
})

process.on('SIGINT', () => {
  shutdownServer(server, 0)
})

process.on('SIGTERM', () => {
  shutdownServer(server, 0)
})

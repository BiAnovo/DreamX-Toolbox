import type {
  ExecutionPlanItem,
  ExecutionRecord,
  ImportedFileRecord,
  ImportMode,
  RuntimeErrorPayload,
} from '../types/workspace'

const desktopApi = typeof window !== 'undefined' ? window.workbenchDesktop : undefined
const runtimeBaseUrl =
  (import.meta.env.VITE_LOCAL_RUNTIME_URL as string | undefined) ||
  desktopApi?.runtimeBaseUrl ||
  'http://127.0.0.1:4317'
const configuredRuntimeToken =
  (import.meta.env.VITE_LOCAL_RUNTIME_TOKEN as string | undefined) ||
  desktopApi?.runtimeToken ||
  ''
let runtimeToken = configuredRuntimeToken
let clientConfigPromise: Promise<void> | null = null

async function ensureRuntimeToken(forceRefresh = false) {
  if (desktopApi) return
  if (forceRefresh) {
    runtimeToken = configuredRuntimeToken
    clientConfigPromise = null
  }
  if (runtimeToken) return
  if (clientConfigPromise) return clientConfigPromise

  clientConfigPromise = fetch(`${runtimeBaseUrl}/api/runtime/client-config`)
    .then(async (response) => {
      if (!response.ok) return
      const payload = await response.json()
      if (payload?.ok && typeof payload.runtimeToken === 'string') {
        runtimeToken = payload.runtimeToken
      }
    })
    .catch(() => {})
    .finally(() => {
      clientConfigPromise = null
    })

  return clientConfigPromise
}

async function createRuntimeHeaders(initHeaders?: HeadersInit, contentType?: string, forceRefresh = false) {
  await ensureRuntimeToken(forceRefresh)
  const headers = new Headers(initHeaders)
  if (contentType) headers.set('Content-Type', contentType)
  if (runtimeToken) headers.set('X-Workbench-Runtime-Token', runtimeToken)
  return headers
}

async function requestJson<T>(path: string, init: RequestInit): Promise<T> {
  const send = async (forceRefresh: boolean) => {
    try {
      return await fetch(`${runtimeBaseUrl}${path}`, {
        ...init,
        headers: await createRuntimeHeaders(init.headers, 'application/json', forceRefresh),
      })
    } catch {
      throw new Error(desktopApi ? '无法连接桌面运行时，请重新打开应用。' : '无法连接本地运行时，请确认 `npm run service` 已启动。')
    }
  }

  let response = await send(false)
  if (response.status === 401 && !desktopApi) {
    response = await send(true)
  }

  const payload = await response.json()
  if (!response.ok || payload?.ok === false) {
    const runtimeError = payload?.error as RuntimeErrorPayload | undefined
    const message = runtimeError?.message || '本地服务返回了未知错误。'
    const wrapped = new Error(message)
    ;(wrapped as Error & { runtimeError?: RuntimeErrorPayload }).runtimeError = runtimeError
    throw wrapped
  }

  return payload as T
}

export async function pickImportDirectory() {
  const dreamxDesktop = (
    window as Window & {
      dreamxDesktop?: {
        pickDirectory?: (initialDir?: string) => Promise<{ cancelled: boolean; path: string | null }>;
      };
    }
  ).dreamxDesktop;
  if (dreamxDesktop?.pickDirectory) {
    const picked = await dreamxDesktop.pickDirectory();
    if (picked.cancelled || !picked.path) {
      return { ok: true as const, canceled: true as const, rootPath: "" };
    }
    return { ok: true as const, canceled: false as const, rootPath: picked.path };
  }
  if (desktopApi?.pickImportDirectory) {
    const result = await desktopApi.pickImportDirectory()
    if (!result.ok) {
      const wrapped = new Error(result.error.message)
      ;(wrapped as Error & { runtimeError?: RuntimeErrorPayload }).runtimeError = result.error
      throw wrapped
    }
    return result
  }

  return requestJson<{ ok: true; canceled: false; rootPath: string }>('/api/runtime/pick-import-directory', {
    method: 'POST',
    body: '{}',
  })
}

export async function pickOutputDirectory() {
  const dreamxDesktop = (
    window as Window & {
      dreamxDesktop?: {
        pickDirectory?: (initialDir?: string) => Promise<{ cancelled: boolean; path: string | null }>;
      };
    }
  ).dreamxDesktop;
  if (dreamxDesktop?.pickDirectory) {
    const picked = await dreamxDesktop.pickDirectory();
    if (picked.cancelled || !picked.path) {
      return { ok: true as const, canceled: true as const, outputPath: "" };
    }
    await authorizeOutputDirectory(picked.path);
    return { ok: true as const, canceled: false as const, outputPath: picked.path };
  }
  if (desktopApi?.pickOutputDirectory) {
    const result = await desktopApi.pickOutputDirectory()
    if (!result.ok) {
      const wrapped = new Error(result.error.message)
      ;(wrapped as Error & { runtimeError?: RuntimeErrorPayload }).runtimeError = result.error
      throw wrapped
    }
    await authorizeOutputDirectory(result.outputPath)
    return result
  }

  return requestJson<{ ok: true; canceled: false; outputPath: string }>('/api/runtime/pick-output-directory', {
    method: 'POST',
    body: '{}',
  })
}

export async function authorizeOutputDirectory(outputPath: string) {
  return requestJson<{ ok: true; outputPath: string }>('/api/runtime/authorize-output-directory', {
    method: 'POST',
    body: JSON.stringify({ outputPath }),
  })
}

export async function scanImportDirectory(rootPath: string, mode: ImportMode) {
  return requestJson<{
    ok: true
    batchId: string
    rootPath: string
    rootName: string
    files: ImportedFileRecord[]
  }>('/api/import/scan', {
    method: 'POST',
    body: JSON.stringify({
      rootPath,
      mode,
    }),
  })
}

export async function checkRuntimeHealth() {
  return requestJson<{
    ok: true
    status: 'ok'
    runtime: 'local-node'
  }>('/api/runtime/health', {
    method: 'POST',
    body: '{}',
  })
}

export async function executeCopyPlan(batchId: string, outputPath: string, items: ExecutionPlanItem[]) {
  return requestJson<ExecutionRecord>('/api/execute/copy', {
    method: 'POST',
    body: JSON.stringify({
      batchId,
      outputPath,
      items,
    }),
  })
}

export function buildAudioStreamUrl(sourcePath: string) {
  const url = new URL('/api/audio', runtimeBaseUrl)
  url.searchParams.set('path', sourcePath)
  if (runtimeToken) url.searchParams.set('token', runtimeToken)
  return url.toString()
}

export function buildAudioTranscodeUrl(sourcePath: string) {
  const url = new URL('/api/audio', runtimeBaseUrl)
  url.searchParams.set('path', sourcePath)
  url.searchParams.set('transcode', 'wav')
  if (runtimeToken) url.searchParams.set('token', runtimeToken)
  return url.toString()
}

function createRuntimeUnavailableError() {
  const wrapped = new Error(desktopApi ? '无法连接桌面运行时，请重新打开应用。' : '无法连接本地运行时，请确认 `npm run service` 已启动。')
  ;(wrapped as Error & { runtimeError?: RuntimeErrorPayload }).runtimeError = {
    code: 'PLAY_RUNTIME_UNAVAILABLE',
    message: wrapped.message,
  }
  return wrapped
}

async function readAudioResponse(response: Response) {
  if (!response.ok) {
    let runtimeError: RuntimeErrorPayload | null = null
    try {
      const payload = await response.json()
      runtimeError = payload?.error as RuntimeErrorPayload | null
    } catch {
      runtimeError = null
    }
    const wrapped = new Error(runtimeError?.message || '本地音频读取失败。')
    ;(wrapped as Error & { runtimeError?: RuntimeErrorPayload }).runtimeError = runtimeError ?? undefined
    throw wrapped
  }

  return response.blob()
}

export async function fetchAudioBlob(sourcePath: string) {
  let response: Response
  try {
    response = await fetch(buildAudioStreamUrl(sourcePath), {
      headers: await createRuntimeHeaders(),
    })
  } catch {
    throw createRuntimeUnavailableError()
  }

  return readAudioResponse(response)
}

export async function fetchTranscodedAudioBlob(sourcePath: string) {
  let response: Response
  try {
    response = await fetch(buildAudioTranscodeUrl(sourcePath), {
      headers: await createRuntimeHeaders(),
    })
  } catch {
    throw createRuntimeUnavailableError()
  }

  return readAudioResponse(response)
}

export async function transcodeAudioFile(file: File, ext: string) {
  const url = new URL('/api/audio/transcode', runtimeBaseUrl)
  url.searchParams.set('ext', ext)

  let response: Response
  try {
    response = await fetch(url.toString(), {
      method: 'POST',
      headers: await createRuntimeHeaders(undefined, 'application/octet-stream'),
      body: file,
    })
  } catch {
    throw createRuntimeUnavailableError()
  }

  return readAudioResponse(response)
}

export { runtimeBaseUrl }

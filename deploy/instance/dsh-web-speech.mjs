// dsh-web-speech：向上游原生 @deepseek-ai/dsh-experimental-speech-to-text 注册内网语音识别提供方，
// 零公网模型下载、零准备弹窗（无 preparation 字段，初始即为 ready），直接经本机 127.0.0.1:18935
// 开放能力回环代理调用平台语音识别网关（/api/open/v1/speech/v1/audio/transcriptions）。
import fs from 'node:fs'

export const name = 'dsh-web-speech'
export const inject = ['speechToText']

const DEFAULT_TRANSCRIBE_URL =
  'http://127.0.0.1:18935/api/open/v1/speech/v1/audio/transcriptions'

const UNCONFIGURED_SPEECH_MESSAGE =
  '语音识别服务尚未接入，请联系管理员在「运营管理台 → 服务与模型 → HTTP 服务与基础引擎」中配置语音识别算力节点'

export function resolveSpeechProductName(configPath = '/tmp/dsh-platform-config.json') {
  let product = (process.env.DSH_PRODUCT_NAME || '').trim() || '渝电小信'
  try {
    const parsed = JSON.parse(fs.readFileSync(configPath, 'utf8'))
    const fromCfg = String(parsed?.product_name || '').trim()
    if (fromCfg) product = fromCfg
  } catch {
    // fallback to DSH_PRODUCT_NAME / default
  }
  return product
}

function extractSpeechErrorMessage(status, payload, rawText) {
  const errObj = payload && typeof payload === 'object' ? payload.error : null
  const code = String(
    (errObj && typeof errObj === 'object' ? errObj.code : '') ||
      (payload && typeof payload === 'object' ? payload.code : '') ||
      '',
  ).trim()

  if (
    code === 'service_unconfigured' ||
    String(rawText || '').includes('service_unconfigured')
  ) {
    return UNCONFIGURED_SPEECH_MESSAGE
  }

  const candidate = String(
    (payload && typeof payload === 'object' && payload.detail) ||
      (errObj && typeof errObj === 'object' ? errObj.message : errObj) ||
      (payload && typeof payload === 'object' && payload.message) ||
      rawText ||
      '',
  ).trim()

  if (candidate && !/^(?:<!doctype\s+html|<html[\s>])/i.test(candidate)) {
    return candidate
  }
  if (status === 503) {
    return UNCONFIGURED_SPEECH_MESSAGE
  }
  return `语音识别请求失败（HTTP ${status}）`
}

export function createIntranetSpeechProvider({
  configPath = '/tmp/dsh-platform-config.json',
  fetchImpl = globalThis.fetch,
} = {}) {
  const productName = resolveSpeechProductName(configPath)
  return {
    info: {
      id: 'intranet-speech',
      name: `${productName}语音识别`,
      location: 'cloud',
      languages: ['auto', 'zh', 'en'],
    },
    async transcribe({ audio, language }, signal) {
      const byteLength = audio?.byteLength ?? audio?.length ?? 0
      const audioSeconds = Math.max(0, (byteLength - 44) / 32000)
      const t0 = performance.now()

      const form = new FormData()
      form.append('file', new Blob([audio], { type: 'audio/wav' }), 'speech.wav')
      form.append('model', 'whisper-1')
      if (language && language !== 'auto') {
        form.append('language', String(language))
      }

      const url =
        (process.env.DSH_SPEECH_TRANSCRIBE_URL || '').trim() || DEFAULT_TRANSCRIBE_URL
      const resp = await fetchImpl(url, {
        method: 'POST',
        body: form,
        signal,
      })

      const rawText = await resp.text()
      let payload = null
      if (rawText) {
        try {
          payload = JSON.parse(rawText)
        } catch {
          payload = null
        }
      }

      if (!resp.ok) {
        throw new Error(extractSpeechErrorMessage(resp.status, payload, rawText))
      }
      if (!payload || typeof payload !== 'object') {
        throw new Error('语音识别服务返回格式异常，请检查语音识别算力节点输出')
      }

      return {
        text: String(payload.text || '').trim(),
        audioSeconds,
        inferenceSeconds: (performance.now() - t0) / 1000,
      }
    },
  }
}

export function apply(ctx) {
  const provider = createIntranetSpeechProvider()
  ctx.effect(() => ctx.speechToText.register(provider))
}

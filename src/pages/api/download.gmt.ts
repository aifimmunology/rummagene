/**
 * Stream response from the backend API
 */
import type { NextApiRequest, NextApiResponse } from 'next'
import { Readable } from 'stream'
import { createReadStream } from 'fs'
import { stat } from 'fs/promises'
import path from 'path'

async function *yieldReadableStream(stream: ReadableStream<Uint8Array>) {
  const reader = stream.getReader()
  while (true) {
    const data = await reader.read()
    if (data.value) yield data.value
    if (data.done) break
  }
}

export function toReadable(stream: Readable | ReadableStream<Uint8Array>) {
  if ('pipe' in stream) return stream
  return Readable.from(yieldReadableStream(stream))
}

const fallbackPaths = [
  path.join(process.cwd(), 'data/bot/output-clean.gmt'),
  path.join(process.cwd(), 'table-mining-clean-with-desc.gmt'),
  path.join(process.cwd(), 'table-mining-clean.gmt'),
]

async function resolveFallbackFile() {
  for (const filePath of fallbackPaths) {
    try {
      const fileStat = await stat(filePath)
      if (fileStat.isFile()) return filePath
    }
    catch {
      continue
    }
  }
}

function streamResponse(res: NextApiResponse, stream: Readable | ReadableStream<Uint8Array>) {
  res.status(200)
  res.setHeader('Content-Type', 'text/plain; charset=utf-8')
  res.setHeader('Content-Disposition', 'attachment; filename="latest.gmt"')
  toReadable(stream).pipe(res)
}

export default async function handler(req: NextApiRequest, res: NextApiResponse) {
  try {
    const backendReq = await fetch(`${process.env.ENRICH_URL || 'http://127.0.0.1:8000'}/latest/gmt`)
    if (backendReq.ok && backendReq.body) {
      return streamResponse(res, backendReq.body)
    }
    const fallbackFile = await resolveFallbackFile()
    if (fallbackFile) {
      return streamResponse(res, createReadStream(fallbackFile))
    }
    res.status(backendReq.status).end()
  }
  catch {
    const fallbackFile = await resolveFallbackFile()
    if (fallbackFile) {
      return streamResponse(res, createReadStream(fallbackFile))
    }
    res.status(502).end()
  }
}

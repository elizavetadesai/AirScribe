// Serve the SDK runtime and hand model from our own deployed frontend.
// This downloads model WEIGHTS at build time, never camera frames.
import { mkdir, readFile, writeFile, cp, access } from 'node:fs/promises'
import { createHash } from 'node:crypto'
import path from 'node:path'

const root = process.cwd()
const packageRoot = path.join(root, 'node_modules/@mediapipe/tasks-vision')
const metadata = JSON.parse(await readFile(path.join(packageRoot, 'package.json'), 'utf8'))
const dest = path.join(root, 'public/mediapipe')
await mkdir(dest, { recursive: true })
await cp(path.join(packageRoot, 'wasm'), path.join(dest, 'wasm'), { recursive: true })
const modelPath = path.join(dest, 'hand_landmarker.task')
const source = 'https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task'
const expectedSha256 = 'fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1'
let present = false
try { await access(modelPath); present = true } catch { /* initial build */ }
if (!present) {
  const response = await fetch(source)
  if (!response.ok) throw new Error(`Hand model download failed: ${response.status}`)
  const bytes = Buffer.from(await response.arrayBuffer())
  if (bytes.length < 1_000_000) throw new Error('Downloaded hand model is unexpectedly small')
  await writeFile(modelPath, bytes)
}
const modelBytes = await readFile(modelPath)
const modelSha256 = createHash('sha256').update(modelBytes).digest('hex')
if (modelSha256 !== expectedSha256) throw new Error('Hand model checksum mismatch; inspect the cached asset before building')
await writeFile(path.join(dest, 'manifest.json'), JSON.stringify({
  sdk: '@mediapipe/tasks-vision', version: metadata.version, modelSource: source,
  modelSha256,
  inferenceLocation: 'user browser; no video uploaded to Google',
}, null, 2))
console.log(`Prepared local MediaPipe assets (SDK ${metadata.version})`)

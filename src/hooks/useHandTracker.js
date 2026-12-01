import { useState, useRef, useCallback, useEffect } from 'react'

const TRACKER_ASSETS = `${import.meta.env.BASE_URL}mediapipe`

const MIN_DETECTION_CONFIDENCE = 0.6
const HAND_DISAPPEAR_WARNING_MS = 1500 // warn after 1.5 s without hand

/**
 * Loads MediaPipe HandLandmarker from CDN and runs detection
 * in a requestAnimationFrame loop on the given videoRef.
 *
 * Returns:
 *   isReady         — model loaded and ready
 *   initError       — string | null
 *   handDetected    — boolean (current frame)
 *   trail           — [[x, y, t_ms], ...] (normalized, NOT mirrored)
 *   isRecording     — boolean
 *   handGoneWarning — boolean (hand disappeared during recording)
 *   startRecording  — fn()
 *   stopRecording   — fn() → returns final trail
 *   clearTrail      — fn()
 */
export function useHandTracker(videoRef) {
  const [isReady, setIsReady] = useState(false)
  const [initError, setInitError] = useState(null)
  const [handDetected, setHandDetected] = useState(false)
  const [trail, setTrail] = useState([])
  const [isRecording, setIsRecording] = useState(false)
  const [handGoneWarning, setHandGoneWarning] = useState(false)

  const landmarkerRef = useRef(null)
  const rafRef = useRef(null)
  const recordingRef = useRef(false)
  const startTimeRef = useRef(null)
  const trailRef = useRef([])
  const handGoneAtRef = useRef(null)
  const lastVideoTimeRef = useRef(-1)

  // ── Load MediaPipe ─────────────────────────────────────────────────────────
  useEffect(() => {
    let cancelled = false

    async function loadMediaPipe() {
      try {
        const { HandLandmarker, FilesetResolver } =
          await import('@mediapipe/tasks-vision')

        const vision = await FilesetResolver.forVisionTasks(`${TRACKER_ASSETS}/wasm`)

        const options = {
          baseOptions: {
            modelAssetPath: `${TRACKER_ASSETS}/hand_landmarker.task`,
            delegate: 'GPU',
          },
          runningMode: 'VIDEO',
          numHands: 1,
          minHandDetectionConfidence: MIN_DETECTION_CONFIDENCE,
          minHandPresenceConfidence: MIN_DETECTION_CONFIDENCE,
          minTrackingConfidence: MIN_DETECTION_CONFIDENCE,
        }
        let landmarker
        try {
          landmarker = await HandLandmarker.createFromOptions(vision, options)
        } catch {
          landmarker = await HandLandmarker.createFromOptions(vision, {
            ...options, baseOptions: { ...options.baseOptions, delegate: 'CPU' },
          })
        }

        if (!cancelled) {
          landmarkerRef.current = landmarker
          setIsReady(true)
        } else {
          landmarker.close()
        }
      } catch (err) {
        if (!cancelled) {
          console.error('MediaPipe load error:', err)
          setInitError('Could not load the hand tracker. Reload the page or try a supported browser.')
        }
      }
    }

    loadMediaPipe()
    return () => {
      cancelled = true
      landmarkerRef.current?.close()
      landmarkerRef.current = null
    }
  }, [])

  // ── Detection loop ─────────────────────────────────────────────────────────
  const detect = useCallback(() => {
    const video = videoRef.current
    const landmarker = landmarkerRef.current

    if (!landmarker || !video || video.readyState < 2) {
      rafRef.current = requestAnimationFrame(detect)
      return
    }
    // Avoid treating the same decoded frame as multiple movement samples.
    if (video.currentTime === lastVideoTimeRef.current) {
      rafRef.current = requestAnimationFrame(detect)
      return
    }
    lastVideoTimeRef.current = video.currentTime

    const now = performance.now()
    let result
    try {
      result = landmarker.detectForVideo(video, now)
    } catch {
      rafRef.current = requestAnimationFrame(detect)
      return
    }

    const hasHand = result.landmarks && result.landmarks.length > 0
    setHandDetected(hasHand)

    if (hasHand) {
      handGoneAtRef.current = null
      setHandGoneWarning(false)

      if (recordingRef.current) {
        const lm = result.landmarks[0]
        const tip = lm[8] // index fingertip
        const t_ms = startTimeRef.current !== null ? now - startTimeRef.current : 0

        // Store normalized coords WITHOUT mirroring — display mirroring is CSS-only
        const point = [tip.x, tip.y, Math.round(t_ms)]
        trailRef.current = [...trailRef.current, point]
        setTrail(prev => [...prev, point])
      }
    } else {
      // Track hand-gone duration during recording
      if (recordingRef.current) {
        if (!handGoneAtRef.current) {
          handGoneAtRef.current = now
        } else if (now - handGoneAtRef.current > HAND_DISAPPEAR_WARNING_MS) {
          setHandGoneWarning(true)
        }
      }
    }

    rafRef.current = requestAnimationFrame(detect)
  }, [videoRef])

  // Start/stop the RAF loop based on readiness
  useEffect(() => {
    if (!isReady) return
    rafRef.current = requestAnimationFrame(detect)
    return () => {
      if (rafRef.current) cancelAnimationFrame(rafRef.current)
    }
  }, [isReady, detect])

  // ── Controls ───────────────────────────────────────────────────────────────
  const startRecording = useCallback(() => {
    trailRef.current = []
    setTrail([])
    setHandGoneWarning(false)
    handGoneAtRef.current = null
    startTimeRef.current = performance.now()
    recordingRef.current = true
    setIsRecording(true)
  }, [])

  const stopRecording = useCallback(() => {
    recordingRef.current = false
    setIsRecording(false)
    return trailRef.current
  }, [])

  const clearTrail = useCallback(() => {
    trailRef.current = []
    setTrail([])
    setHandGoneWarning(false)
  }, [])

  return {
    isReady,
    initError,
    handDetected,
    trail,
    isRecording,
    handGoneWarning,
    startRecording,
    stopRecording,
    clearTrail,
  }
}

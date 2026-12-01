// Bind the intended exercise and participant to the start of an attempt.
// Saving must never consult controls that may have changed since capture.
export function collectionContext({ participant, label, hand, note, server, assigned }) {
  return Object.freeze({
    participant, label, hand, note: note.trim(),
    server, serverId: server && participant === assigned,
  })
}

export function finishCollectionAttempt(context, points, aspect) {
  if (!context) throw new Error('No active collection attempt')
  return { ...context, points: points.map(point => [...point]), aspect }
}

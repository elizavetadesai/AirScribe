import assert from 'node:assert/strict'
import { collectionContext, finishCollectionAttempt } from '../src/utils/collectionAttempt.js'

const controls = { participant: 'P01', label: 'hline', hand: 'right', note: ' desk ', server: true, assigned: 'P01' }
const captured = collectionContext(controls)
controls.label = 'vline'
controls.participant = 'P02'
controls.hand = 'left'
controls.assigned = 'P02'
const points = [[0.2, 0.3, 100], [0.7, 0.3, 200]]
const pending = finishCollectionAttempt(captured, points, 16 / 9)
points[0][0] = 0.99
points.push([0.9, 0.9, 300])
assert.equal(pending.label, 'hline')
assert.equal(pending.participant, 'P01')
assert.equal(pending.hand, 'right')
assert.equal(pending.note, 'desk')
assert.equal(pending.serverId, true)
assert.equal(pending.points.length, 2)
assert.equal(pending.points[0][0], 0.2)
assert.equal(collectionContext({ ...controls, participant: 'P03' }).serverId, false)
assert.throws(() => finishCollectionAttempt(null, [], 1), /No active/)
console.log('Collection metadata and coordinate snapshot regression checks passed')

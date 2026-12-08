// Run with: npm test   (node's built-in test runner, no extra dependencies)
import { test } from 'node:test'
import assert from 'node:assert/strict'

import {
  ROLE_TINT,
  groupByRole,
  playerRole,
  roleColumns,
  roleStatLine,
} from './fantasyRoleStats.js'

const labels = (role) => roleColumns(role).map((c) => c.label)

test('each role shows only its scoring inputs', () => {
  assert.deepEqual(labels('skater'), ['GP', 'G', 'A', 'PEN'])
  assert.deepEqual(labels('goalie'), ['GP', 'W', 'T', 'SO'])
  assert.deepEqual(labels('ref'), ['GP', 'PEN', 'GM'])
})

test('every column has a spelled-out title', () => {
  for (const role of ['skater', 'goalie', 'ref']) {
    for (const c of roleColumns(role)) assert.ok(c.title && c.title.length > 2, `${role} ${c.label}`)
  }
})

test('playerRole reads roster flags', () => {
  assert.equal(playerRole({}), 'skater')
  assert.equal(playerRole({ is_goalie: true }), 'goalie')
  assert.equal(playerRole({ is_ref: true }), 'ref')
})

test('ref columns read the ref fields, not skater fields', () => {
  const ref = { is_ref: true, gp: 0, goals: 0, ref_games: 7, ref_penalties: 31, ref_gm: 2 }
  assert.deepEqual(roleColumns('ref').map((c) => c.value(ref)), [7, 31, 2])
})

test('goalie columns read aggregated totals and per-game flags', () => {
  const totals = { is_goalie: true, gp: 5, wins: 3, ties: 1, shutouts: 1 }
  assert.deepEqual(roleColumns('goalie').map((c) => c.value(totals)), [5, 3, 1, 1])
  const game = { is_goalie: true, games_played: 1, is_goalie_win: true, is_shutout: true, is_goalie_tie: false }
  assert.deepEqual(roleColumns('goalie').map((c) => c.value(game)), [1, 1, 0, 1])
})

test('compact stat line uses the role string', () => {
  assert.equal(roleStatLine({ is_ref: true, ref_games: 1, ref_penalties: 6, ref_gm: 1 }), '1 GP · 6 PEN · 1 GM')
  assert.equal(roleStatLine({ games_played: 1, goals: 2, assists: 1, penalties: 1 }), '1 GP · 2 G · 1 A · 1 PEN')
  assert.equal(roleStatLine({ is_goalie: true, games_played: 1, is_goalie_win: true }), '1 GP · 1 W · 0 T · 0 SO')
})

test('groupByRole orders skaters, goalie, ref and drops empty groups', () => {
  const players = [
    { id: 'r', is_ref: true },
    { id: 's1' },
    { id: 'g', is_goalie: true },
    { id: 's2' },
  ]
  const groups = groupByRole(players)
  assert.deepEqual(groups.map((g) => g.role), ['skater', 'goalie', 'ref'])
  assert.deepEqual(groups[0].players.map((p) => p.id), ['s1', 's2'])
  assert.deepEqual(groupByRole([{ id: 's' }]).map((g) => g.role), ['skater'])
})

test('goalie and ref tints are distinct theme classes; skaters untinted', () => {
  assert.equal(ROLE_TINT.skater, '')
  assert.match(ROLE_TINT.goalie, /^text-[a-z]+$/)
  assert.match(ROLE_TINT.ref, /^text-[a-z]+$/)
  assert.notEqual(ROLE_TINT.goalie, ROLE_TINT.ref)
})

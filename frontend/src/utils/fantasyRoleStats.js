// Per-role fantasy stat columns.
//
// Each roster role scores from different inputs (app/services/
// fantasy_scoring_service.py::_compute_points), so each role shows only those
// inputs:
//   skater: GP · G · A · PEN   (PEN = number of penalties taken, not minutes)
//   goalie: GP · W · T · SO
//   ref:    GP · PEN · GM      (games officiated, penalties called, GMs given)
//
// Accessors accept both shapes the API returns: aggregated roster totals
// (gp, wins, ties, shutouts, ...) and one game's score row (games_played,
// is_goalie_win, is_goalie_tie, is_shutout, ...).

const n = (v) => Number(v ?? 0) || 0
const flag = (total, perGame) => (total != null ? n(total) : perGame ? 1 : 0)

export const ROLE_ORDER = ['skater', 'goalie', 'ref']

export const ROLE_LABELS = { skater: 'Skaters', goalie: 'Goalie', ref: 'Ref' }

// Stat-digit tint per role (existing daisyUI semantic colours of the theme).
// Skater digits keep the default colour.
export const ROLE_TINT = { skater: '', goalie: 'text-warning', ref: 'text-secondary' }

export const ROLE_COLUMNS = {
  skater: [
    { key: 'gp', label: 'GP', title: 'Games played', value: (p) => n(p.gp ?? p.games_played) },
    { key: 'goals', label: 'G', title: 'Goals', value: (p) => n(p.goals) },
    { key: 'assists', label: 'A', title: 'Assists', value: (p) => n(p.assists) },
    { key: 'penalties', label: 'PEN', title: 'Penalties taken', value: (p) => n(p.penalties) },
  ],
  goalie: [
    { key: 'gp', label: 'GP', title: 'Games played', value: (p) => n(p.gp ?? p.games_played) },
    { key: 'wins', label: 'W', title: 'Wins', value: (p) => flag(p.wins, p.is_goalie_win) },
    { key: 'ties', label: 'T', title: 'Ties (or a loss past regulation)', value: (p) => flag(p.ties, p.is_goalie_tie) },
    { key: 'shutouts', label: 'SO', title: 'Shutouts', value: (p) => flag(p.shutouts, p.is_shutout) },
  ],
  ref: [
    { key: 'ref_games', label: 'GP', title: 'Games officiated', value: (p) => n(p.ref_games) },
    { key: 'ref_penalties', label: 'PEN', title: 'Penalties called', value: (p) => n(p.ref_penalties) },
    { key: 'ref_gm', label: 'GM', title: 'Game misconducts given', value: (p) => n(p.ref_gm) },
  ],
}

export function playerRole(p) {
  if (p?.is_ref) return 'ref'
  if (p?.is_goalie) return 'goalie'
  return 'skater'
}

export function roleColumns(role) {
  return ROLE_COLUMNS[role] || ROLE_COLUMNS.skater
}

// Players split into non-empty role groups in display order (skaters, goalie,
// ref). Order inside a group is kept as given.
export function groupByRole(players) {
  return ROLE_ORDER
    .map((role) => ({
      role,
      label: ROLE_LABELS[role],
      tint: ROLE_TINT[role],
      columns: roleColumns(role),
      players: (players || []).filter((p) => playerRole(p) === role),
    }))
    .filter((g) => g.players.length > 0)
}

// Compact one-line rendering, e.g. ref "1 GP · 6 PEN · 1 GM".
export function roleStatLine(p) {
  return roleColumns(playerRole(p))
    .map((c) => `${c.value(p)} ${c.label}`)
    .join(' · ')
}

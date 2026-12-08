<template>
  <div class="max-w-5xl mx-auto px-4 py-6">
    <!-- Loading -->
    <div v-if="loading" class="flex justify-center py-12">
      <span class="loading loading-spinner loading-lg text-primary"></span>
    </div>

    <template v-else-if="league">
      <!-- Moved to the social site — this copy is read-only (no close button on purpose) -->
      <div v-if="isMigrated" class="alert alert-info mb-4">
        <span>
          This league moved to hockey-blast.com —
          <a v-if="league.migrated_to_url" :href="league.migrated_to_url" class="link font-semibold" target="_blank" rel="noopener">Open it there ↗</a>
        </span>
      </div>

      <!-- Header -->
      <div class="mb-6">
        <div class="flex items-start justify-between flex-wrap gap-3">
          <div>
            <div class="text-xs text-base-content/40 mb-1">
              <RouterLink to="/fantasy" class="link link-hover text-blue-400">Fantasy</RouterLink> /
            </div>
            <div class="flex items-center gap-2">
              <h1 class="text-2xl font-extrabold tracking-tight">{{ league.name }}</h1>
              <span v-if="league.is_private" class="badge badge-neutral badge-sm">🔒 Private</span>
            </div>
            <p class="text-sm text-base-content/50 mt-1 flex flex-wrap gap-x-3">
              <span v-if="league.org_name">🏢 {{ league.org_name }}</span>
              <span v-if="league.hb_league_name">🏒 {{ league.hb_league_name }}</span>
              <span>📊 {{ league.level_name }}</span>
              <span v-if="league.hb_season_name">📅 {{ league.hb_season_name }}</span>
              <span v-if="league.season_label">🏷️ {{ league.season_label }}</span>
            </p>
            <!-- Invite code callout — only visible to creator while league is forming/draft_open -->
            <div v-if="!isMigrated && league.is_private && league.join_code && league.is_creator && ['forming','draft_open'].includes(league.status)"
                 class="mt-3 p-3 rounded-xl border border-primary/40 bg-primary/10 flex flex-col gap-1">
              <p class="text-xs font-semibold text-primary uppercase tracking-wide">📣 Share this invite link with your friends</p>
              <div class="flex items-center gap-3 mt-1">
                <span class="font-mono font-bold text-2xl tracking-widest text-base-content">{{ league.join_code }}</span>
                <button class="btn btn-xs btn-primary" @click="copyInviteLink(league)">
                  {{ codeCopied ? '✅ Copied!' : '🔗 Copy Link' }}
                </button>
              </div>
              <span class="text-xs text-base-content/50 break-all mt-0.5">{{ inviteLink(league) }}</span>
            </div>
          </div>
          <div class="flex items-center gap-2 flex-wrap">
            <span class="badge" :class="statusBadgeClass(league.status)">
              {{ statusLabel(league.status) }}
            </span>
            <!-- Share button for active/completed leagues -->
            <button
              v-if="!isMigrated && ['active', 'completed'].includes(league.status)"
              class="btn btn-outline btn-xs"
              @click="copyLeagueLink"
              :title="linkCopied ? 'Link copied!' : 'Share league link'"
            >
              {{ linkCopied ? '✅ Copied!' : '🔗 Share' }}
            </button>
            <!-- Start Trade Round — creator only, active league, no round in progress -->
            <button
              v-if="!isMigrated && league.is_creator && league.status === 'active' && !tradeState.round"
              class="btn btn-secondary btn-xs"
              :disabled="initiatingTrade"
              @click="initiateTradeRound"
              title="Start a mid-season trade round"
            >
              <span v-if="initiatingTrade" class="loading loading-spinner loading-xs"></span>
              🔁 Start Trade Round
            </button>
            <!-- Join button -->
            <button
              v-if="!isMigrated && !league.is_member && ['forming', 'draft_open'].includes(league.status)"
              class="btn btn-primary btn-sm"
              @click="isAuthenticated ? showJoinModal = true : requireLogin()"
            >
              Join League
            </button>
            <!-- Open draft button removed: draft opens automatically at scheduled time -->
            
          </div>
        </div>

        <!-- Champion banner — season over -->
        <div
          v-if="league.status === 'completed' && league.winner_team_name"
          class="mt-3 p-3 rounded-xl border border-warning/40 bg-warning/10 flex items-center gap-3"
        >
          <span class="text-2xl">🏆</span>
          <div class="leading-tight">
            <p class="font-extrabold text-base">{{ league.winner_team_name }}</p>
            <p class="text-xs text-base-content/60">
              Champion — {{ league.winner_display_name }}<span v-if="league.completed_at"> · season ended {{ formatDay(league.completed_at) }}</span>
            </p>
          </div>
        </div>

        <!-- Stats row -->
        <div class="flex gap-6 mt-3 text-sm text-base-content/60">
          <span>👥 {{ league.manager_count }} / {{ league.max_managers }} managers</span>
          <span>
            📋 {{ league.projected_roster_skaters ?? league.roster_skaters }} skaters + {{ league.roster_goalies }} goalie(s){{ league.roster_refs ? ' + ' + league.roster_refs + ' ref(s)' : '' }} per team
            <span
              v-if="league.projected_roster_skaters"
              class="text-base-content/40"
              :title="`${league.max_pool_skaters} skaters in play ÷ ${league.manager_count} managers. Locked in when the draft opens; changes if more managers join.`"
            >(projected)</span>
          </span>
          <span v-if="league.max_pool_skaters">🏒 {{ league.max_pool_skaters }} skaters in play this season</span>
          <template v-if="['active','completed'].includes(league.status)">
            <span v-if="league.season_starts_at">📅 Season {{ new Date(league.season_starts_at) <= new Date() ? 'started' : 'starts' }}: {{ formatDeadline(league.season_starts_at) }}</span>
          </template>
          <template v-else>
            <span v-if="league.draft_closes_at && league.draft_opens_at">⏱ Draft: {{ formatDeadline(league.draft_opens_at) }} – {{ formatDeadline(league.draft_closes_at) }}</span>
            <span v-else>⏱ {{ league.draft_pick_hours }}h per pick</span>
          </template>
        </div>
      </div>

      <!-- Tabs -->
      <div class="tabs tabs-boxed mb-6 w-fit">
        <button
          v-for="tab in tabs"
          :key="tab.id"
          class="tab"
          :class="{ 'tab-active': activeTab === tab.id }"
          @click="activeTab = tab.id"
        >
          {{ tab.label }}
        </button>
      </div>

      <!-- ── Draft Tab ── -->
      <div v-if="activeTab === 'draft'">
        <!-- Forming status banner -->
        <div v-if="league.status === 'forming'" class="text-center py-6 text-base-content/40 mb-4">
          <div class="text-4xl mb-2">⏳</div>
          <p class="font-medium">Draft opens {{ formatDeadline(league.draft_opens_at) }}</p>
          <p class="text-sm mt-1 max-w-xs mx-auto">
            {{ league.is_member ? 'Use this time to star players and build your queue below!' : 'The draft starts at the scheduled time once enough managers join.' }}
          </p>
          <p v-if="!isMigrated && !league.is_member" class="mt-3">
            <button class="btn btn-primary btn-sm" @click="isAuthenticated ? showJoinModal = true : requireLogin()">Join League</button>
          </p>
        </div>

        <div>
          <!-- Current pick info -->
          <div v-if="currentPick" class="alert mb-4" :class="currentPick.user_id === myUserId ? 'alert-success' : 'alert-info'">
            <div>
              <p class="font-semibold">
                <template v-if="currentPick.user_id === myUserId">
                  ⬆️ It's your pick! Round {{ currentPick.round }}, Pick {{ currentPick.overall_pick }}
                </template>
                <template v-else>
                  🕐 Waiting on {{ currentPick.manager?.team_name || 'a manager' }} — Pick #{{ currentPick.overall_pick }}
                </template>
              </p>
              <p v-if="currentPick.deadline" class="text-sm opacity-70 mt-0.5">
                Deadline: {{ formatDeadline(currentPick.deadline) }}
              </p>
            </div>
          </div>
          <div v-else-if="['active', 'completed'].includes(league.status) && draftQueue.length > 0" class="alert alert-success mb-4">
            <span>✅ Draft complete! Season is {{ league.status === 'active' ? 'active' : 'completed' }}.</span>
          </div>

          <!-- My Priority Queue strip -->
          <div v-if="!isMigrated && ['forming', 'draft_open', 'drafting'].includes(league.status) && league.is_member && isAuthenticated && myPriorityQueue.length > 0" class="mb-4">
            <div class="card bg-warning/10 border border-warning/30 shadow">
              <div class="card-body p-3">
                <div class="flex items-center gap-2 flex-wrap">
                  <span class="text-xs font-bold text-warning uppercase tracking-wide">⭐ My Queue</span>
                  <div class="flex flex-wrap gap-1">
                    <template v-for="(hid, idx) in myPriorityQueue" :key="hid">
                      <span class="badge badge-sm gap-1"
                        :class="draftQueue.find(p => p.hb_human_id === hid && p.picked_at) ? 'badge-ghost opacity-40 line-through' : idx === 0 ? 'badge-warning' : 'badge-ghost'"
                      >
                        <span class="font-bold">{{ idx + 1 }}.</span>
                        {{ [...pool.skaters, ...pool.goalies, ...(pool.refs||[])].find(p => p.hb_human_id === hid)?.first_name }}
                        {{ [...pool.skaters, ...pool.goalies, ...(pool.refs||[])].find(p => p.hb_human_id === hid)?.last_name }}
                        <button class="ml-0.5 opacity-50 hover:opacity-100" @click="toggleQueuePlayer(hid)" title="Remove">✕</button>
                      </span>
                    </template>
                  </div>
                  <span class="text-xs text-base-content/40 ml-auto">Click ☆ on players to queue · click again to move up · one more to remove</span>
                </div>
              </div>
            </div>
          </div>

          <!-- Player pool panel (shown during forming for queue building, and during draft) -->
          <div v-if="!isMigrated && ['forming', 'draft_open', 'drafting'].includes(league.status) && league.is_member" class="mb-6">
            <div class="card bg-base-200 shadow">
              <div class="card-body p-4">
                <div class="flex items-center justify-between mb-3 flex-wrap gap-2">
                  <h3 class="font-semibold flex items-center flex-wrap gap-2">
                    <span v-if="league.status === 'forming'">Queue up now — skip the live draft</span>
                    <span v-else>Draft Pool</span>
                    <span v-if="currentPick && currentPick.user_id === myUserId && league.is_member" class="badge badge-success badge-sm animate-pulse">Your Pick!</span>
                    <template v-if="league.is_member">
                      <span class="flex items-center gap-2 text-sm font-bold">
                        <span class="text-base-content/40 font-normal text-xs">Roster:</span>
                        <span title="Skaters" class="flex items-center gap-0.5">🏒 <span class="text-base text-primary">{{ Math.max(0, league.roster_skaters - myDraftedSkaters) }}</span></span>
                        <span title="Goalies" class="flex items-center gap-0.5">🥅 <span class="text-base text-primary">{{ Math.max(0, league.roster_goalies - myDraftedGoalies) }}</span></span>
                        <span v-if="league.roster_refs > 0" title="Refs" class="flex items-center gap-0.5">🎮 <span class="text-base text-primary">{{ Math.max(0, league.roster_refs - myDraftedRefs) }}</span></span>
                        <span class="text-base-content/40 font-normal text-xs">needed</span>
                      </span>
                    </template>
                  </h3>
                  <input
                    v-model="playerFilter"
                    type="text"
                    placeholder="Search player..."
                    class="input input-bordered input-xs w-40"
                  />
                </div>

                <!-- Skater / Goalie sub-tabs -->
                <div class="tabs tabs-boxed tabs-xs mb-3 w-fit">
                  <button class="tab" :class="{ 'tab-active': poolTab === 'skaters' }" @click="poolTab = 'skaters'"
                    :disabled="currentPick?.is_goalie_pick || currentPick?.is_ref_pick">
                    Skaters
                  </button>
                  <button class="tab" :class="{ 'tab-active': poolTab === 'goalies' }" @click="poolTab = 'goalies'"
                    :disabled="currentPick && !currentPick?.is_goalie_pick && currentPick?.user_id === myUserId">
                    Goalies <span v-if="currentPick?.is_goalie_pick && currentPick?.user_id === myUserId" class="badge badge-xs badge-error ml-1">Pick now!</span>
                  </button>
                  <button v-if="league.roster_refs > 0" class="tab" :class="{ 'tab-active': poolTab === 'refs' }" @click="poolTab = 'refs'"
                    :disabled="currentPick && !currentPick?.is_ref_pick && currentPick?.user_id === myUserId">
                    🎮 Refs <span v-if="currentPick?.is_ref_pick && currentPick?.user_id === myUserId" class="badge badge-xs badge-error ml-1">Last Pick!</span>
                  </button>
                </div>

                <!-- Skaters table -->
                <div v-if="poolTab === 'skaters'" class="overflow-x-auto max-h-80 overflow-y-auto pool-scroll-container">
                  <table class="table table-xs w-full">
                    <thead class="sticky top-0 bg-base-200 z-10">
                      <tr>
                        <th class="w-16"></th>
                        <th class="cursor-pointer" @click="setSortKey('name')">Player <span v-if="sortKey === 'name'">{{ sortDir === 'asc' ? '▲' : '▼' }}</span></th>
                        <th class="cursor-pointer text-right" @click="setSortKey('games_played')">GP <span v-if="sortKey === 'games_played'">{{ sortDir === 'asc' ? '▲' : '▼' }}</span></th>
                        <th class="cursor-pointer text-right" @click="setSortKey('goals')">G <span v-if="sortKey === 'goals'">{{ sortDir === 'asc' ? '▲' : '▼' }}</span></th>
                        <th class="cursor-pointer text-right" @click="setSortKey('assists')">A <span v-if="sortKey === 'assists'">{{ sortDir === 'asc' ? '▲' : '▼' }}</span></th>
                        <th class="cursor-pointer text-right" @click="setSortKey('points')">Pts <span v-if="sortKey === 'points'">{{ sortDir === 'asc' ? '▲' : '▼' }}</span></th>
                        <th class="cursor-pointer text-right" @click="setSortKey('penalties')">Pen <span v-if="sortKey === 'penalties'">{{ sortDir === 'asc' ? '▲' : '▼' }}</span></th>
                        <th class="cursor-pointer text-right" @click="setSortKey('fantasy_points')">FP <span v-if="sortKey === 'fantasy_points'">{{ sortDir === 'asc' ? '▲' : '▼' }}</span></th>
                        <th class="cursor-pointer text-right" @click="setSortKey('fantasy_ppg')">FPPG <span v-if="sortKey === 'fantasy_ppg'">{{ sortDir === 'asc' ? '▲' : '▼' }}</span></th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr
                        v-for="p in sortedSkaters"
                        :key="p.hb_human_id"
                        :class="p.drafted_by ? 'opacity-40' : 'hover'"
                      >
                        <td>
                          <span v-if="p.drafted_by" class="text-xs text-base-content/40">{{ p.drafted_by.team_name }}</span>
                          <template v-else-if="!isMigrated && currentPick && currentPick.user_id === myUserId && league.is_member">
                            <div class="flex items-center gap-1">
                              <button class="btn btn-xs btn-primary" :disabled="picking" @click="pickPlayer(p)">Draft</button>
                              <button
                                class="btn btn-xs"
                                :class="queuePositionOf(p.hb_human_id) ? 'btn-warning' : 'btn-ghost opacity-40'"
                                :title="queuePositionOf(p.hb_human_id) ? `Queue #${queuePositionOf(p.hb_human_id)} — click to move up` : 'Add to queue'"
                                @click="toggleQueuePlayer(p.hb_human_id)"
                              >{{ queuePositionOf(p.hb_human_id) ?? '☆' }}</button>
                            </div>
                          </template>
                          <template v-else-if="!isMigrated && league.is_member && isAuthenticated">
                            <button
                              class="btn btn-xs"
                              :class="queuePositionOf(p.hb_human_id) ? 'btn-warning' : 'btn-ghost opacity-40'"
                              :title="queuePositionOf(p.hb_human_id) ? `Queue #${queuePositionOf(p.hb_human_id)} — click to move up` : 'Add to queue'"
                              @click="toggleQueuePlayer(p.hb_human_id)"
                            >{{ queuePositionOf(p.hb_human_id) ?? '☆' }}</button>
                          </template>
                          <template v-else>
                            <button class="btn btn-xs btn-disabled" title="Not your turn" disabled>—</button>
                          </template>
                        </td>
                        <td>
                          <a :href="`https://hockey-blast.com/human_stats/human_stats?human_id=${p.hb_human_id}`" target="_blank" class="link link-hover text-blue-400">{{ displayName(p) }}</a>
                          <span v-if="p.is_new_this_season" class="badge badge-xs badge-accent ml-1 align-middle" :title="`New this season — stats are from ${poolNewSeasonName || 'the season under way'}`">NEW</span>
                        </td>
                        <td class="text-right">{{ p.games_played }}</td>
                        <td class="text-right">{{ p.goals }}</td>
                        <td class="text-right">{{ p.assists }}</td>
                        <td class="text-right">{{ p.points }}</td>
                        <td class="text-right">{{ p.penalties }}</td>
                        <td class="text-right font-bold text-primary">{{ p.fantasy_points != null ? Number(p.fantasy_points).toFixed(1) : '—' }}</td>
                        <td class="text-right text-base-content/60">{{ p.fantasy_ppg != null ? Number(p.fantasy_ppg).toFixed(1) : '—' }}</td>
                      </tr>
                      <tr v-if="sortedSkaters.length === 0">
                        <td colspan="9" class="text-center text-base-content/40 py-4">No skaters found</td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                <!-- Goalies table -->
                <div v-if="poolTab === 'goalies'" class="overflow-x-auto max-h-80 overflow-y-auto pool-scroll-container">
                  <table class="table table-xs w-full">
                    <thead class="sticky top-0 bg-base-200 z-10">
                      <tr>
                        <th class="w-16"></th>
                        <th class="cursor-pointer" @click="setGoalieSortKey('name')">Player <span v-if="goalieSortKey === 'name'">{{ goalieSortDir === 'asc' ? '▲' : '▼' }}</span></th>
                        <th class="cursor-pointer text-right" @click="setGoalieSortKey('goalie_games')">GP <span v-if="goalieSortKey === 'goalie_games'">{{ goalieSortDir === 'asc' ? '▲' : '▼' }}</span></th>
                        <th class="cursor-pointer text-right" @click="setGoalieSortKey('goals_against_avg')">GAA <span v-if="goalieSortKey === 'goals_against_avg'">{{ goalieSortDir === 'asc' ? '▲' : '▼' }}</span></th>
                        <th class="cursor-pointer text-right" @click="setGoalieSortKey('save_percentage')">SV% <span v-if="goalieSortKey === 'save_percentage'">{{ goalieSortDir === 'asc' ? '▲' : '▼' }}</span></th>
                        <th class="cursor-pointer text-right" @click="setGoalieSortKey('fantasy_points_goalie')">FP <span v-if="goalieSortKey === 'fantasy_points_goalie'">{{ goalieSortDir === 'asc' ? '▲' : '▼' }}</span></th>
                        <th class="cursor-pointer text-right" @click="setGoalieSortKey('fantasy_ppg')">FPPG <span v-if="goalieSortKey === 'fantasy_ppg'">{{ goalieSortDir === 'asc' ? '▲' : '▼' }}</span></th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr
                        v-for="p in sortedGoalies"
                        :key="p.hb_human_id"
                        :class="p.drafted_by ? 'opacity-40' : 'hover'"
                      >
                        <td>
                          <span v-if="p.drafted_by" class="text-xs text-base-content/40">{{ p.drafted_by.team_name }}</span>
                          <template v-else-if="!isMigrated && currentPick && currentPick.user_id === myUserId && league.is_member">
                            <div class="flex items-center gap-1">
                              <button class="btn btn-xs btn-primary" :disabled="picking" @click="pickPlayer(p)">Draft</button>
                              <button
                                class="btn btn-xs"
                                :class="queuePositionOf(p.hb_human_id) ? 'btn-warning' : 'btn-ghost opacity-40'"
                                :title="queuePositionOf(p.hb_human_id) ? `Queue #${queuePositionOf(p.hb_human_id)} — click to move up` : 'Add to queue'"
                                @click="toggleQueuePlayer(p.hb_human_id)"
                              >{{ queuePositionOf(p.hb_human_id) ?? '☆' }}</button>
                            </div>
                          </template>
                          <template v-else-if="!isMigrated && league.is_member && isAuthenticated">
                            <button
                              class="btn btn-xs"
                              :class="queuePositionOf(p.hb_human_id) ? 'btn-warning' : 'btn-ghost opacity-40'"
                              :title="queuePositionOf(p.hb_human_id) ? `Queue #${queuePositionOf(p.hb_human_id)} — click to move up` : 'Add to queue'"
                              @click="toggleQueuePlayer(p.hb_human_id)"
                            >{{ queuePositionOf(p.hb_human_id) ?? '☆' }}</button>
                          </template>
                          <template v-else>
                            <button class="btn btn-xs btn-disabled" title="Not your turn" disabled>—</button>
                          </template>
                        </td>
                        <td>
                          <a :href="`https://hockey-blast.com/human_stats/human_stats?human_id=${p.hb_human_id}`" target="_blank" class="link link-hover text-blue-400">{{ displayName(p) }}</a>
                          <span v-if="p.is_new_this_season" class="badge badge-xs badge-accent ml-1 align-middle" :title="`New this season — stats are from ${poolNewSeasonName || 'the season under way'}`">NEW</span>
                        </td>
                        <td class="text-right">{{ p.goalie_games ?? p.games_played }}</td>
                        <td class="text-right">{{ p.goals_against_avg ?? '—' }}</td>
                        <td class="text-right">{{ p.save_percentage != null ? (p.save_percentage * 100).toFixed(1) + '%' : '—' }}</td>
                        <td class="text-right font-bold text-primary">{{ p.fantasy_points_goalie != null ? Number(p.fantasy_points_goalie ?? p.fantasy_points).toFixed(1) : '—' }}</td>
                        <td class="text-right text-base-content/60">{{ p.goalie_games > 0 ? ((p.fantasy_points_goalie ?? p.fantasy_points) / p.goalie_games).toFixed(1) : '—' }}</td>
                      </tr>
                      <tr v-if="sortedGoalies.length === 0">
                        <td colspan="7" class="text-center text-base-content/40 py-4">No goalies found</td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                <!-- Refs table -->
                <div v-if="poolTab === 'refs'" class="overflow-x-auto max-h-80 overflow-y-auto pool-scroll-container">
                  <table class="table table-xs w-full">
                    <thead class="sticky top-0 bg-base-200 z-10">
                      <tr>
                        <th class="w-16"></th>
                        <th class="cursor-pointer" @click="setRefSortKey('name')">Referee <span v-if="refSortKey === 'name'">{{ refSortDir === 'asc' ? '▲' : '▼' }}</span></th>
                        <th class="cursor-pointer text-right" @click="setRefSortKey('games_reffed')">Games <span v-if="refSortKey === 'games_reffed'">{{ refSortDir === 'asc' ? '▲' : '▼' }}</span></th>
                        <th class="cursor-pointer text-right" @click="setRefSortKey('penalties_given')">Penalties <span v-if="refSortKey === 'penalties_given'">{{ refSortDir === 'asc' ? '▲' : '▼' }}</span></th>
                        <th class="cursor-pointer text-right" @click="setRefSortKey('gm_given')">GMs <span v-if="refSortKey === 'gm_given'">{{ refSortDir === 'asc' ? '▲' : '▼' }}</span></th>
                        <th class="cursor-pointer text-right" @click="setRefSortKey('fantasy_points_ref')">FP <span v-if="refSortKey === 'fantasy_points_ref'">{{ refSortDir === 'asc' ? '▲' : '▼' }}</span></th>
                        <th class="cursor-pointer text-right" @click="setRefSortKey('fantasy_ppg')">FPPG <span v-if="refSortKey === 'fantasy_ppg'">{{ refSortDir === 'asc' ? '▲' : '▼' }}</span></th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr
                        v-for="p in sortedRefs"
                        :key="p.hb_human_id"
                        :class="p.drafted_by ? 'opacity-40' : 'hover'"
                      >
                        <td>
                          <span v-if="p.drafted_by" class="text-xs text-base-content/40">{{ p.drafted_by.team_name }}</span>
                          <template v-else-if="!isMigrated && currentPick && currentPick.user_id === myUserId && league.is_member && currentPick.is_ref_pick">
                            <div class="flex items-center gap-1">
                              <button class="btn btn-xs btn-primary" :disabled="picking" @click="pickPlayer(p)">Draft</button>
                              <button
                                class="btn btn-xs"
                                :class="queuePositionOf(p.hb_human_id) ? 'btn-warning' : 'btn-ghost opacity-40'"
                                :title="queuePositionOf(p.hb_human_id) ? `Queue #${queuePositionOf(p.hb_human_id)} — click to move up` : 'Add to queue'"
                                @click="toggleQueuePlayer(p.hb_human_id)"
                              >{{ queuePositionOf(p.hb_human_id) ?? '☆' }}</button>
                            </div>
                          </template>
                          <template v-else-if="!isMigrated && league.is_member && isAuthenticated">
                            <button
                              class="btn btn-xs"
                              :class="queuePositionOf(p.hb_human_id) ? 'btn-warning' : 'btn-ghost opacity-40'"
                              :title="queuePositionOf(p.hb_human_id) ? `Queue #${queuePositionOf(p.hb_human_id)} — click to move up` : 'Add to queue'"
                              @click="toggleQueuePlayer(p.hb_human_id)"
                            >{{ queuePositionOf(p.hb_human_id) ?? '☆' }}</button>
                          </template>
                          <template v-else>
                            <button class="btn btn-xs btn-disabled" disabled>—</button>
                          </template>
                        </td>
                        <td>
                          <a :href="`https://hockey-blast.com/human_stats/human_stats?human_id=${p.hb_human_id}`" target="_blank" class="link link-hover text-blue-400">{{ displayName(p) }}</a>
                          <span v-if="p.is_new_this_season" class="badge badge-xs badge-accent ml-1 align-middle" :title="`New this season — stats are from ${poolNewSeasonName || 'the season under way'}`">NEW</span>
                        </td>
                        <td class="text-right">{{ p.games_reffed }}</td>
                        <td class="text-right">{{ p.penalties_given }}</td>
                        <td class="text-right">{{ p.gm_given }}</td>
                        <td class="text-right font-bold text-primary">{{ p.fantasy_points_ref != null ? Number(p.fantasy_points_ref ?? p.fantasy_points).toFixed(1) : '—' }}</td>
                        <td class="text-right text-base-content/60">{{ p.games_reffed > 0 ? ((p.fantasy_points_ref ?? p.fantasy_points) / p.games_reffed).toFixed(1) : '—' }}</td>
                      </tr>
                      <tr v-if="sortedRefs.length === 0">
                        <td colspan="7" class="text-center text-base-content/40 py-4">No referees found</td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                <div v-if="pickError" class="text-error text-xs mt-2">{{ pickError }}</div>
                <div class="text-xs text-base-content/30 mt-2">FP = Fantasy Points &nbsp;·&nbsp; FPPG = Fantasy Points Per Game</div>
              </div>
            </div>
          </div>

          <!-- Draft progress summary (only shown during draft) -->
          <div v-if="['draft_open', 'drafting'].includes(league.status)" class="mt-4 grid grid-cols-2 sm:grid-cols-4 gap-3 text-center">
            <div class="bg-base-200 rounded-lg p-3">
              <div class="text-2xl font-bold text-success">{{ draftQueue.filter(p => p.picked_at).length }}</div>
              <div class="text-xs text-base-content/50 mt-0.5">Picks Made</div>
            </div>
            <div class="bg-base-200 rounded-lg p-3">
              <div class="text-2xl font-bold text-warning">{{ draftQueue.filter(p => !p.picked_at && !p.is_skipped).length }}</div>
              <div class="text-xs text-base-content/50 mt-0.5">Picks Remaining</div>
            </div>
            <div class="bg-base-200 rounded-lg p-3">
              <div class="text-2xl font-bold">{{ currentPick ? currentPick.round : '—' }}</div>
              <div class="text-xs text-base-content/50 mt-0.5">Current Round</div>
            </div>
            <div class="bg-base-200 rounded-lg p-3">
              <div class="text-2xl font-bold text-primary">{{ ['active','completed'].includes(league.status) && !currentPick ? 0 : (league.max_managers && league.roster_skaters ? (league.roster_skaters + league.roster_goalies) - (currentPick ? currentPick.round - 1 : 0) : '—') }}</div>
              <div class="text-xs text-base-content/50 mt-0.5">Rounds Left</div>
            </div>
          </div>
        </div>
      </div>

      <!-- ── Rosters Tab ── -->
      <div v-if="activeTab === 'rosters'">
        <div v-if="!league.managers?.length" class="text-center py-10 text-base-content/40">No managers yet.</div>
        <div v-else class="space-y-4">
          <div
            v-for="mgr in league.managers"
            :key="mgr.user_id"
            class="card bg-base-200 shadow-sm"
          >
            <div class="card-body p-4">
              <h3 class="font-semibold">{{ mgr.team_name }}</h3>
              <p class="text-xs text-base-content/40 mb-2">{{ mgr.display_name }}</p>
              <RosterList :league-id="league.id" :user-id="mgr.user_id" />
            </div>
          </div>
        </div>
      </div>

      <!-- ── Standings Tab ── -->
      <div v-if="activeTab === 'standings'">
        <div v-if="standingsLoading" class="flex justify-center py-8">
          <span class="loading loading-spinner text-primary"></span>
        </div>
        <div v-else-if="!standings.length" class="text-center py-10 text-base-content/40">
          No standings yet. Season starts after the draft.
        </div>
        <div v-else class="overflow-x-auto">
          <table class="table w-full">
            <thead>
              <tr>
                <th>#</th>
                <th>Team <span v-if="league.has_live_game" class="badge badge-xs badge-warning ml-1 animate-pulse">⚡ LIVE</span></th>
                <th>Manager</th>
                <th class="text-right">Week Pts</th>
                <th class="text-right font-bold">Total Pts</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in standings"
                :key="row.user_id"
                :class="[
                  { 'bg-primary/10 font-semibold': row.user_id === myUserId },
                  { 'bg-warning/15 font-bold text-base-content': row.is_winner },
                  league.hb_division_id ? 'cursor-pointer hover:bg-base-300' : ''
                ]"
                @click="league.hb_division_id ? (activeTab = 'games', loadGames(row.user_id)) : null"
                :title="league.hb_division_id ? `View ${row.team_name}'s games` : ''"
              >
                <td>{{ row.is_winner ? '🏆' : (row.rank || '—') }}</td>
                <td>{{ row.team_name }}
                  <span v-if="row.is_winner" class="badge badge-xs badge-warning ml-1 align-middle">Champion</span>
                  <span v-if="league.hb_division_id" class="text-xs opacity-40 ml-1">🏒</span>
                </td>
                <td class="text-base-content/60 text-sm">{{ row.display_name }}</td>
                <td class="text-right">{{ row.week_points != null ? Number(row.week_points).toFixed(1) : '—' }}</td>
                <td class="text-right font-bold">{{ row.total_points != null ? Number(row.total_points).toFixed(1) : '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>


      <!-- ── Games Tab ── -->
      <div v-if="activeTab === 'games'">
        <!-- Whose roster are we viewing? -->
        <div v-if="viewUserId" class="flex items-center justify-between mb-3">
          <div class="text-sm font-medium">
            {{ standings.find(r => r.user_id === viewUserId)?.team_name || 'Unknown' }}
            <span class="opacity-50 text-xs font-normal ml-1">
              ({{ standings.find(r => r.user_id === viewUserId)?.display_name }})
            </span>
          </div>
          <button class="btn btn-xs btn-ghost" @click="loadGames(null)">← My roster</button>
        </div>
        <div v-if="gamesLoading" class="flex justify-center py-10">
          <span class="loading loading-spinner loading-md"></span>
        </div>
        <div v-else-if="!games.length" class="text-center text-base-content/50 py-10">
          No games found for this season.
        </div>
        <div v-else class="space-y-2">
          <div
            v-for="game in games"
            :key="game.id"
            :ref="el => { if (game.id === focusGameId) focusGameEl = el }"
            class="card card-compact bg-base-200 shadow-sm"
            :class="{ 'ring-2 ring-primary/50': game.id === focusGameId }"
          >
            <div class="card-body p-3">
              <!-- Meta row -->
              <div class="flex items-center justify-between gap-2 flex-wrap">
                <div class="text-xs text-base-content/50 flex items-center gap-2">
                  <span>{{ game.date }}</span>
                  <span v-if="game.time">{{ game.time }}</span>
                  <span v-if="game.location" class="hidden sm:inline">· {{ game.location }}</span>
                  <span v-if="game.date === todayISO" class="badge badge-xs badge-primary">TODAY</span>
                </div>
                <div class="flex items-center gap-1">
                  <span v-if="game.game_type" class="badge badge-xs badge-outline">{{ game.game_type }}</span>
                  <span
                    v-if="game.status === 'OPEN'"
                    class="inline-flex items-center gap-1 badge badge-xs badge-success animate-pulse"
                  >
                    <span class="w-1.5 h-1.5 rounded-full bg-white inline-block"></span>
                    LIVE
                  </span>
                  <span v-else class="badge badge-xs" :class="{
                    'badge-success': game.status && game.status.startsWith('Final'),
                    'badge-warning': game.status === 'Scheduled',
                    'badge-info': game.status && game.status.toLowerCase().includes('live'),
                  }">{{ game.status }}</span>
                </div>
              </div>
              <!-- Score row -->
              <div class="flex items-center justify-between gap-2 mt-1">
                <div class="flex-1 text-right font-bold text-base leading-tight truncate">{{ game.visitor_team_name }}</div>
                <div class="text-center w-20 shrink-0">
                  <span v-if="game.visitor_final_score != null" class="text-2xl font-black tracking-tight">{{ game.visitor_final_score }}–{{ game.home_final_score }}</span>
                  <span v-else class="text-base-content/30 text-sm font-medium">vs</span>
                </div>
                <div class="flex-1 text-left font-bold text-base leading-tight truncate">{{ game.home_team_name }}</div>
              </div>
              <!-- My rostered players -->
              <div v-if="game.my_players && game.my_players.length" class="mt-2 pt-2 border-t border-base-300">
                <!-- Scorers: players who got points -->
                <div class="flex flex-wrap gap-1 mb-1">
                  <div
                    v-for="p in game.my_players.filter(p => p.points !== 0 || p.penalties > 0)"
                    :key="p.hb_human_id"
                    :class="['flex items-center gap-1 rounded px-2 py-0.5 text-xs', p.is_provisional ? 'bg-warning/20 border border-warning/30' : 'bg-base-300']"
                  >
                    <span v-if="p.home_away" class="badge badge-xs font-mono mr-0.5"
                      :class="p.home_away === 'H' ? 'badge-primary' : 'badge-secondary'">
                      {{ p.home_away }}<span v-if="p.jersey_number">#{{ p.jersey_number }}</span>
                    </span>
                    <span class="font-medium">{{ p.display_name }}</span>
                    <span class="font-bold" :class="p.points < 0 ? 'text-error' : p.is_provisional ? 'text-warning' : 'text-primary'">{{ p.is_provisional ? '⚡' : '' }}{{ Number(p.points).toFixed(1) }}</span>
                    <span v-if="playerRole(p) !== 'skater'" class="badge badge-xs badge-ghost" :class="ROLE_TINT[playerRole(p)]">{{ playerRole(p) === 'ref' ? 'REF' : 'G' }}</span>
                    <span class="whitespace-nowrap tabular-nums" :class="ROLE_TINT[playerRole(p)] || 'text-base-content/60'">{{ roleStatLine(p) }}</span>
                  </div>
                </div>
                <!-- Zeroes: just names, dimmed -->
                <div v-if="game.my_players.some(p => p.points === 0 && !p.penalties)" class="text-xs text-base-content/35 leading-relaxed">
                  {{ game.my_players.filter(p => p.points === 0 && !p.penalties).map(p => p.home_away ? `${p.home_away}${p.jersey_number ? '#' + p.jersey_number : ''} ${p.display_name}` : p.display_name).join(', ') }}
                </div>
              </div>
              <!-- Stats link -->
              <div class="text-right mt-1">
                <a :href="game.game_card_url" target="_blank" rel="noopener" class="link link-primary text-xs opacity-50 hover:opacity-100">📊 Stats</a>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- ── My Team Tab ── -->
      <div v-if="activeTab === 'myteam'">
        <div v-if="!league.is_member" class="text-center py-10 text-base-content/40">
          <p>You're not in this league.</p>
          <button v-if="!isMigrated && ['forming', 'draft_open'].includes(league.status)" class="btn btn-primary btn-sm mt-3" @click="isAuthenticated ? showJoinModal = true : requireLogin()">
            Join League
          </button>
        </div>
        <div v-else>
          <h3 class="font-semibold mb-3">Your Roster</h3>
          <RosterList :league-id="league.id" :user-id="myUserId" show-points />
        </div>
      </div>

      <!-- ── Trade Tab ── -->
      <div v-if="activeTab === 'trade'">
        <!-- No round in progress -->
        <div v-if="!tradeState.round" class="text-center py-10 text-base-content/40">
          <div class="text-4xl mb-2">🔁</div>
          <p class="font-medium">No trade round in progress.</p>
          <p v-if="!isMigrated && league.is_creator" class="text-sm mt-1">Use “Start Trade Round” in the header to begin one.</p>
        </div>

        <div v-else>
          <!-- Turn status banner -->
          <div class="alert mb-4" :class="tradeState.is_my_turn ? 'alert-success' : 'alert-info'">
            <div>
              <p class="font-semibold">
                <template v-if="tradeState.is_my_turn">⬆️ It's your turn to trade!</template>
                <template v-else-if="tradeState.current_turn">
                  🕐 Waiting on {{ tradeManagerName(tradeState.current_turn.user_id) }}
                </template>
                <template v-else>Trade round {{ tradeState.round.status === 'completed' ? 'completed' : 'in progress' }}.</template>
              </p>
              <p v-if="tradeState.current_turn?.deadline" class="text-sm opacity-70 mt-0.5">
                Deadline: {{ formatDeadline(tradeState.current_turn.deadline) }}
              </p>
            </div>
          </div>

          <!-- Turn order list -->
          <div class="mb-6">
            <h4 class="text-xs font-semibold uppercase tracking-wide text-base-content/50 mb-2">Turn Order (lowest fantasy points first)</h4>
            <div class="flex flex-wrap gap-2">
              <span
                v-for="t in tradeState.turns"
                :key="t.id"
                class="badge gap-1"
                :class="{
                  'badge-success': tradeState.current_turn && t.id === tradeState.current_turn.id,
                  'badge-ghost': t.is_resolved,
                  'badge-outline': !t.is_resolved && (!tradeState.current_turn || t.id !== tradeState.current_turn.id),
                }"
                :title="t.pass_number === 2 ? 'Second-chance turn' : ''"
              >
                <span v-if="t.pass_number === 2">↻</span>
                {{ tradeManagerName(t.user_id) }}
                <template v-if="t.acquired_hb_human_id">✅</template>
                <template v-else-if="t.is_skipped">⏭️</template>
                <template v-else-if="t.is_missed">⌛</template>
              </span>
            </div>
          </div>

          <!-- Outside the my-turn gate: skipping is now reachable off-turn, so a
               failed skip has to be visible to someone who is not on the clock. -->
          <div v-if="tradeError" class="alert alert-error mb-3 py-2 text-sm">{{ tradeError }}</div>

          <!-- The trade UI — only when it's my turn -->
          <div v-if="!isMigrated && tradeState.is_my_turn">

            <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
              <!-- LEFT: my roster (select someone to release) -->
              <div class="card bg-base-200 p-3">
                <h4 class="font-semibold mb-2 text-sm">1. Select a player to release</h4>
                <div v-if="tradeRosterLoading" class="py-6 text-center"><span class="loading loading-spinner"></span></div>
                <ul v-else class="space-y-1">
                  <li
                    v-for="p in myTradeRoster"
                    :key="p.hb_human_id"
                    class="flex items-center justify-between px-2 py-1.5 rounded-lg cursor-pointer hover:bg-base-300"
                    :class="{ 'bg-primary/20 ring-1 ring-primary': tradeSelectedRelease === p.hb_human_id }"
                    @click="selectRelease(p)"
                  >
                    <span class="truncate">
                      {{ p.player_name || (p.first_name + ' ' + p.last_name) }}
                      <span class="badge badge-xs ml-1" :class="p.is_goalie ? 'badge-info' : p.is_ref ? 'badge-warning' : 'badge-ghost'">
                        {{ p.is_goalie ? 'G' : p.is_ref ? 'Ref' : 'Skater' }}
                      </span>
                    </span>
                    <span class="text-xs font-mono opacity-70">{{ Number(p.fantasy_points).toFixed(1) }}</span>
                  </li>
                </ul>
              </div>

              <!-- RIGHT: available candidates (placeholder until release selected) -->
              <div class="card bg-base-200 p-3">
                <h4 class="font-semibold mb-2 text-sm">2. Select a replacement</h4>
                <div v-if="!tradeSelectedRelease" class="py-10 text-center text-base-content/40 text-sm">
                  ← Pick someone to release first
                </div>
                <div v-else-if="tradeAvailableLoading" class="py-6 text-center"><span class="loading loading-spinner"></span></div>
                <div v-else-if="tradeAvailable.length === 0" class="py-10 text-center text-base-content/40 text-sm">
                  No available players of this type.
                </div>
                <ul v-else class="space-y-1 max-h-96 overflow-y-auto">
                  <li
                    v-for="p in tradeAvailable"
                    :key="p.hb_human_id"
                    class="flex items-center justify-between px-2 py-1.5 rounded-lg cursor-pointer hover:bg-base-300"
                    :class="{ 'bg-secondary/20 ring-1 ring-secondary': tradeSelectedAcquire === p.hb_human_id }"
                    @click="selectAcquire(p)"
                  >
                    <span class="truncate">
                      {{ p.player_name || (p.first_name + ' ' + p.last_name) }}
                      <span class="badge badge-xs ml-1" :class="p.is_goalie ? 'badge-info' : p.is_ref ? 'badge-warning' : 'badge-ghost'">
                        {{ p.is_goalie ? 'G' : p.is_ref ? 'Ref' : 'Skater' }}
                      </span>
                    </span>
                    <span class="text-xs font-mono opacity-70">{{ Number(p.fantasy_points).toFixed(1) }}</span>
                  </li>
                </ul>
              </div>
            </div>

            <!-- Confirmation prompt -->
            <div v-if="tradeSelectedRelease && tradeSelectedAcquire" class="alert mt-4 flex-col items-stretch gap-2">
              <p class="text-sm">
                Release <strong>{{ releaseName }}</strong> and add <strong>{{ acquireName }}</strong> to your team?
              </p>
              <div class="flex gap-2">
                <button class="btn btn-primary btn-sm" :disabled="tradeSubmitting" @click="confirmTrade">
                  <span v-if="tradeSubmitting" class="loading loading-spinner loading-xs"></span>
                  Confirm Trade
                </button>
                <button class="btn btn-ghost btn-sm" :disabled="tradeSubmitting" @click="tradeSelectedAcquire = null">Cancel</button>
              </div>
            </div>

          </div>

          <!-- Stand pat. Offered at ANY point in the round, not only on your
               turn: a manager happy with their roster should not have to wait
               for everyone ahead of them just to pass, and the round should not
               burn a 24h deadline on someone who already knows. -->
          <div v-if="!isMigrated && tradeState.can_skip" class="mt-4 text-center">
            <button class="btn btn-outline btn-sm" :disabled="tradeSubmitting" @click="skipTrade">
              I like my team — skip
              <span v-if="!tradeState.is_my_turn" class="opacity-60">(don't wait for my turn)</span>
            </button>
            <p v-if="!tradeState.is_my_turn" class="text-xs text-base-content/50 mt-1">
              The round moves straight past you — you keep your team as it is.
            </p>
          </div>
          <div v-else-if="tradeState.i_have_skipped" class="mt-4 text-center text-sm text-base-content/60">
            ⏭️ You're standing pat this round — keeping your team as it is.
          </div>
        </div>
      </div>
    </template>

    <div v-else class="text-center py-16 text-base-content/40">
      League not found.
    </div>

    <!-- Join Modal -->
    <div v-if="showJoinModal" class="modal modal-open">
      <div class="modal-box max-w-sm">
        <h3 class="font-bold text-lg mb-4">Join League</h3>
        <form @submit.prevent="joinLeague" class="space-y-4">
          <div class="form-control">
            <label class="label"><span class="label-text text-sm">Your Team Name</span></label>
            <input
              v-model="joinForm.team_name"
              type="text"
              placeholder="e.g. Ice Bandits"
              class="input input-bordered input-sm"
              required
            />
          </div>
          <div v-if="league?.is_private" class="form-control">
            <label class="label"><span class="label-text text-sm">Invite Code</span></label>
            <input
              v-model="joinForm.join_code"
              type="text"
              placeholder="e.g. X7K2M9"
              class="input input-bordered input-sm uppercase"
              maxlength="6"
              required
            />
          </div>
          <div v-if="joinError" class="alert alert-error text-sm py-2">{{ joinError }}</div>
          <div class="modal-action">
            <button type="button" class="btn btn-ghost btn-sm" @click="showJoinModal = false">Cancel</button>
            <button type="submit" class="btn btn-primary btn-sm" :disabled="joining">
              <span v-if="joining" class="loading loading-spinner loading-xs"></span>
              Join
            </button>
          </div>
        </form>
      </div>
      <div class="modal-backdrop" @click="showJoinModal = false"></div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, watch, h, nextTick } from 'vue'
import { useRoute } from 'vue-router'
import { useAuth0 } from '@auth0/auth0-vue'
import { useUserStore } from '@/stores/user'
import { useApiClient } from '@/api/client'
import { groupByRole, roleStatLine, playerRole, ROLE_TINT } from '@/utils/fantasyRoleStats'

// ── Roster list component (render function — no compiler needed) ──────────
const RosterList = {
  name: 'RosterList',
  props: {
    leagueId: { type: Number, required: true },
    userId:   { type: Number, required: true },
  },
  setup(props) {
    const api = useApiClient()
    const roster   = ref([])
    const rLoading = ref(true)

    async function load() {
      rLoading.value = true
      try {
        const { data } = await api.get(`/api/fantasy/leagues/${props.leagueId}/roster/${props.userId}`)
        roster.value = data.roster || []
      } catch {
        roster.value = []
      } finally {
        rLoading.value = false
      }
    }

    onMounted(load)
    return () => {
      if (rLoading.value) {
        return h('div', { class: 'text-xs text-base-content/40 py-2' }, 'Loading…')
      }
      if (!roster.value.length) {
        return h('div', { class: 'text-xs text-base-content/40 italic py-2' }, 'No players drafted yet.')
      }

      // Skaters, then goalie, then ref — each group with its own label and
      // header row, showing only the stats that role's points come from.
      // Every group renders MAX_STAT_COLS stat cells (blank ones first) so the
      // FP column lines up down the whole table.
      const MAX_STAT_COLS = 4
      const thCls = 'text-right text-xs font-medium opacity-60 pb-1 px-2 sm:px-3 whitespace-nowrap'
      const tdCls = 'text-right text-xs px-2 sm:px-3 py-1 whitespace-nowrap tabular-nums'

      const playerRow = (p, group) => {
        const icon = p.is_ref ? '🎮' : p.is_goalie ? '🥅' : '🏒'
        const liveChip = p.is_live
          ? h('span', { class: 'inline-flex items-center gap-1 ml-1' }, [
              h('span', { class: 'w-2 h-2 rounded-full bg-green-400 animate-pulse inline-block' }),
              p.live_game_id
                ? h('a', {
                    href: `https://hockey-blast.com/game_card?game_id=${p.live_game_id}`,
                    target: '_blank',
                    class: 'text-green-400 text-xs font-semibold hover:underline',
                  }, 'LIVE')
                : h('span', { class: 'text-green-400 text-xs font-semibold' }, 'LIVE'),
            ])
          : null
        const nameCell = h('td', { class: 'pr-2 sm:pr-4 py-1 whitespace-nowrap' }, [
          h('span', { class: 'text-sm' }, [
            `${icon} `,
            p.jersey_number
              ? h('span', { class: 'badge badge-xs badge-neutral mr-1 font-mono' }, `#${p.jersey_number}`)
              : null,
            p.player_name || '—',
          ]),
          liveChip,
        ])
        const pad = Array.from({ length: MAX_STAT_COLS - group.columns.length }, () => h('td', { class: tdCls }))
        const statCells = group.columns.map(c => {
          const v = c.value(p)
          // Skater penalties cost points, so a non-zero count stays red.
          const tint = group.role === 'skater'
            ? (c.key === 'penalties' && v ? 'text-error' : 'opacity-70')
            : group.tint
          return h('td', { class: `${tdCls} ${tint}`, title: c.title }, v)
        })
        return h('tr', { key: p.hb_human_id, class: 'border-t border-base-300/30' }, [
          nameCell,
          ...pad,
          ...statCells,
          h('td', { class: 'text-right text-xs pl-2 sm:pl-3 py-1 font-semibold text-primary whitespace-nowrap' },
            p.fantasy_points != null
            ? (p.is_live_scoring
              ? [h('span', { title: 'Live — goalie win pending' }, '⚡'), p.fantasy_points.toFixed(1)]
              : p.fantasy_points.toFixed(1))
            : '—'),
        ])
      }

      const groupRows = (group, i) => [
        h('tr', { key: `label-${group.role}` }, [
          h('td', {
            colspan: MAX_STAT_COLS + 2,
            class: 'text-[10px] uppercase tracking-wider font-semibold pb-0.5 ' + (i ? 'pt-3 ' : '') + (group.tint || 'opacity-50'),
          }, group.label),
        ]),
        h('tr', { key: `head-${group.role}` }, [
          h('th', { class: 'text-left text-xs font-medium opacity-60 pb-1 w-full' }, 'Player'),
          ...Array.from({ length: MAX_STAT_COLS - group.columns.length }, () => h('th', { class: thCls })),
          ...group.columns.map(c => h('th', { class: thCls, title: c.title }, c.label)),
          h('th', { class: 'text-right text-xs font-medium opacity-60 pb-1 pl-2 sm:pl-3 whitespace-nowrap', title: 'Fantasy points' }, 'FP'),
        ]),
        ...group.players.map(p => playerRow(p, group)),
      ]

      const rows = groupByRole(roster.value).flatMap(groupRows)

      return h('div', { class: 'overflow-x-auto' }, [
        h('table', { class: 'w-full' }, [h('tbody', rows)])
      ])
    }
  },
}

// ── Main component ────────────────────────────────────────────────────────
const route = useRoute()
const api = useApiClient()
const { isAuthenticated, isLoading: authLoading, loginWithRedirect } = useAuth0()
const userStore = useUserStore()

const league = ref(null)
// Imported into the social site: read-only here (server answers 409 to every write).
const isMigrated = computed(() => !!league.value?.migrated_at)
const loading = ref(true)
const draftQueue = ref([])
const pool = ref({ skaters: [], goalies: [], refs: [] })
const poolNewSeasonName = computed(() => pool.value?.new_player_season_name || null)
const standings = ref([])
const standingsLoading = ref(false)
const games = ref([])
const gamesLoading = ref(false)
const viewUserId = ref(null)  // whose roster to show in games tab (null = own)
const focusGameEl = ref(null) // DOM node of the game we auto-scroll to

// ── Trade state ──────────────────────────────────────────────────────────────
const tradeState = ref({ round: null, turns: [], current_turn: null, is_my_turn: false, can_initiate: false })
const myTradeRoster = ref([])         // current user's roster (for the release list)
const tradeRosterLoading = ref(false)
const tradeSelectedRelease = ref(null)   // hb_human_id selected on the left
const tradeAvailable = ref([])           // candidates of the released player's type
const tradeAvailableLoading = ref(false)
const tradeSelectedAcquire = ref(null)   // hb_human_id selected on the right
const tradeSubmitting = ref(false)
const tradeError = ref('')
const initiatingTrade = ref(false)

const allTabs = [
  { id: 'standings', label: '🏆 Standings' },
  { id: 'games', label: '🏒 Games' },
  { id: 'myteam', label: '⭐ My Team' },
  { id: 'rosters', label: '👥 Rosters' },
  { id: 'trade', label: '🔁 Trade' },
  { id: 'draft', label: '📋 Draft' },
]
const tabs = computed(() => {
  if (!league.value) return allTabs
  const isLive = ['active', 'completed'].includes(league.value.status)
  const hasGames = !!league.value.hb_division_id
  return allTabs.filter(t => {
    if (t.id === 'draft' && isLive) return false
    if (t.id === 'games' && !hasGames) return false
    // Trade tab only while active, and only once a trade round exists (or it's your turn).
    if (t.id === 'trade' && !(league.value.status === 'active' && tradeState.value.round)) return false
    return true
  })
})
const activeTab = ref('draft')
// Once league loads, switch to standings if draft is done
watch(() => league.value?.status, (status) => {
  if (status && ['active', 'completed'].includes(status) && activeTab.value === 'draft') {
    activeTab.value = 'standings'
  }
}, { immediate: true })

const showJoinModal = ref(false)
const joining = ref(false)
const joinError = ref('')
const joinForm = ref({ team_name: '', join_code: '' })

const openingDraft = ref(false)
const linkCopied = ref(false)
async function copyLeagueLink() {
  try {
    // For private leagues that are still joinable, include the join code so
    // the recipient lands with it pre-filled. For active/completed leagues
    // (draft done, no new members), share a plain link — code is irrelevant.
    const l = league.value
    const joinable = l?.is_private && l?.join_code && ['forming', 'draft_open'].includes(l?.status)
    const url = joinable
      ? `${window.location.origin}/fantasy/${l.id}?join_code=${l.join_code}`
      : `${window.location.origin}/fantasy/${l?.id}`
    await navigator.clipboard.writeText(url)
    linkCopied.value = true
    setTimeout(() => { linkCopied.value = false }, 2500)
  } catch {
    // fallback: select URL bar
  }
}
const startingSeason = ref(false)

const playerFilter = ref('')
const positionFilter = ref('')
const picking = ref(false)
const myPriorityQueue = ref([])   // array of hb_human_id in priority order
let _queueSaveTimer = null
const codeCopied = ref(false)

function inviteLink(league) {
  return `${window.location.origin}/fantasy/${league.id}?join_code=${league.join_code}`
}

function copyInviteLink(league) {
  navigator.clipboard.writeText(inviteLink(league)).then(() => {
    codeCopied.value = true
    setTimeout(() => { codeCopied.value = false }, 2500)
  })
}
const pickError = ref('')
const poolTab = ref('skaters')
// Auto-switch pool tab based on current pick type
watch(() => currentPick.value, (pick) => {
  if (!pick) return
  if (pick.user_id === myUserId.value) {
    if (pick.is_goalie_pick) poolTab.value = 'goalies'
    else if (pick.is_ref_pick) poolTab.value = 'refs'
    else poolTab.value = 'skaters'
  }
}, { immediate: true })
const sortKey = ref('fantasy_points')
const sortDir = ref('desc')
const goalieSortKey = ref('fantasy_points_goalie')
const goalieSortDir = ref('desc')
const refSortKey = ref('fantasy_points_ref')
const refSortDir = ref('desc')

function setSortKey(key) {
  if (sortKey.value === key) {
    sortDir.value = sortDir.value === 'asc' ? 'desc' : 'asc'
  } else {
    sortKey.value = key
    sortDir.value = 'desc'
  }
}

function setGoalieSortKey(key) {
  if (goalieSortKey.value === key) {
    goalieSortDir.value = goalieSortDir.value === 'asc' ? 'desc' : 'asc'
  } else {
    goalieSortKey.value = key
    goalieSortDir.value = 'desc'
  }
}

function setRefSortKey(key) {
  if (refSortKey.value === key) {
    refSortDir.value = refSortDir.value === 'asc' ? 'desc' : 'asc'
  } else {
    refSortKey.value = key
    refSortDir.value = 'desc'
  }
}

const myUserId = computed(() => userStore.predUser?.id)

// Display name including middle name/initial when present, so distinct people
// who share a first+last name (e.g. "Michael S Welch" vs "Michael J Welch") are
// distinguishable. Prefers server-provided player_name, falls back to parts.
function displayName(p) {
  if (!p) return '—'
  if (p.player_name) return p.player_name
  return [p.first_name, p.middle_name, p.last_name].filter(Boolean).join(' ')
}

// Priority queue helpers
const queuePositionOf = (hb_human_id) => {
  const idx = myPriorityQueue.value.indexOf(hb_human_id)
  return idx === -1 ? null : idx + 1
}

async function toggleQueuePlayer(hb_human_id) {
  // If it's our turn, ☆ = instant draft (Option A)
  if (currentPick.value && currentPick.value.user_id === myUserId.value && league.value?.is_member) {
    const player = [...(pool.value.skaters || []), ...(pool.value.goalies || []), ...(pool.value.refs || [])]
      .find(p => p.hb_human_id === hb_human_id)
    if (player) {
      await pickPlayer(player)
      return
    }
  }
  // Otherwise manage queue as normal
  const idx = myPriorityQueue.value.indexOf(hb_human_id)
  if (idx === -1) {
    // Not in queue → add to end
    myPriorityQueue.value = [...myPriorityQueue.value, hb_human_id]
  } else if (idx === 0) {
    // Already at top → remove
    myPriorityQueue.value = myPriorityQueue.value.filter(id => id !== hb_human_id)
  } else {
    // Move up one position
    const q = [...myPriorityQueue.value]
    q.splice(idx, 1)
    q.splice(idx - 1, 0, hb_human_id)
    myPriorityQueue.value = q
  }
  scheduleSaveQueue()
}

function scheduleSaveQueue() {
  if (_queueSaveTimer) clearTimeout(_queueSaveTimer)
  _queueSaveTimer = setTimeout(saveQueue, 600)
}

async function loadMyQueue() {
  try {
    const { data } = await api.get(`/api/fantasy/leagues/${route.params.id}/draft/my-queue`)
    myPriorityQueue.value = (data.queue || []).map(i => i.hb_human_id)
  } catch {
    // 401 if not authenticated — silently leave queue empty
    myPriorityQueue.value = []
  }
}

async function saveQueue() {
  try {
    await api.put(`/api/fantasy/leagues/${route.params.id}/draft/my-queue`, {
      queue: myPriorityQueue.value
    })
  } catch (e) {
    console.warn('Failed to save queue', e)
  }
}

// My drafted players from the draft queue (already picked)
const myDraftedRoster = computed(() => {
  if (!myUserId.value) return []
  return draftQueue.value.filter(p => p.user_id === myUserId.value && p.picked_at && !p.is_skipped)
})

const myDraftedSkaters = computed(() =>
  myDraftedRoster.value.filter(p => {
    const player = [...(pool.value.skaters || []), ...(pool.value.goalies || []), ...(pool.value.refs || [])]
      .find(pl => pl.hb_human_id === p.hb_human_id)
    return player && !player.is_goalie && !player.is_ref
  }).length
)

const myDraftedGoalies = computed(() =>
  myDraftedRoster.value.filter(p => {
    const player = [...(pool.value.skaters || []), ...(pool.value.goalies || [])]
      .find(pl => pl.hb_human_id === p.hb_human_id)
    return player && player.is_goalie
  }).length
)

const myDraftedRefs = computed(() =>
  myDraftedRoster.value.filter(p => {
    const player = (pool.value.refs || []).find(pl => pl.hb_human_id === p.hb_human_id)
    return !!player
  }).length
)

const sortedRefs = computed(() => {
  const drafted = new Set(draftQueue.value.filter(p => p.picked_at).map(p => p.hb_human_id))
  const managers = {}
  for (const s of standings.value) managers[s.user_id] = s

  const refs = pool.value.refs || []
  const q = playerFilter.value.toLowerCase()
  const filtered = q
    ? refs.filter(p => `${p.first_name} ${p.last_name}`.toLowerCase().includes(q))
    : refs

  const withDraft = filtered.map(p => {
    if (drafted.has(p.hb_human_id)) {
      const pick = draftQueue.value.find(q => q.hb_human_id === p.hb_human_id && q.picked_at)
      return { ...p, drafted_by: pick ? { team_name: managers[pick.user_id]?.team_name || 'Someone' } : { team_name: '?' } }
    }
    return { ...p, drafted_by: null }
  })

  const refPoints = (p) => p.fantasy_points_ref ?? p.fantasy_points ?? 0
  const refFppg = (p) => (p.games_reffed > 0 ? refPoints(p) / p.games_reffed : 0)

  return withDraft.sort((a, b) => {
    const aDrafted = a.drafted_by ? 1 : 0
    const bDrafted = b.drafted_by ? 1 : 0
    if (aDrafted !== bDrafted) return aDrafted - bDrafted

    const key = refSortKey.value
    const dir = refSortDir.value

    if (key === 'name') {
      const aVal = `${a.first_name} ${a.last_name}`
      const bVal = `${b.first_name} ${b.last_name}`
      return dir === 'asc' ? aVal.localeCompare(bVal) : bVal.localeCompare(aVal)
    }

    let aVal, bVal
    if (key === 'fantasy_points_ref') {
      aVal = refPoints(a); bVal = refPoints(b)
    } else if (key === 'fantasy_ppg') {
      aVal = refFppg(a); bVal = refFppg(b)
    } else {
      aVal = a[key] ?? 0
      bVal = b[key] ?? 0
    }
    return dir === 'asc' ? aVal - bVal : bVal - aVal
  })
})

// True when it's my turn AND I must pick a goalie (last pick(s) need to fill goalie slot)
const mustPickGoalie = computed(() => {
  if (!league.value || !currentPick.value || currentPick.value.user_id !== myUserId.value) return false
  const totalPicks = (league.value.roster_skaters || 0) + (league.value.roster_goalies || 0)
  const picksLeft = totalPicks - myDraftedRoster.value.length
  const goaliesNeeded = (league.value.roster_goalies || 1) - myDraftedGoalies.value
  return picksLeft <= goaliesNeeded
})

// True when it's my turn AND I must NOT pick a goalie (goalie slots full)
const mustPickSkater = computed(() => {
  if (!league.value || !currentPick.value || currentPick.value.user_id !== myUserId.value) return false
  return myDraftedGoalies.value >= (league.value.roster_goalies || 1)
})

const currentPick = computed(() =>
  draftQueue.value.find(p => !p.picked_at && !p.is_skipped)
)

const filteredPool = computed(() => {
  const allPlayers = [
    ...(positionFilter.value === 'goalie' ? [] : pool.value.skaters),
    ...(positionFilter.value === 'skater' ? [] : pool.value.goalies),
  ]
  if (!playerFilter.value) return allPlayers
  const q = playerFilter.value.toLowerCase()
  return allPlayers.filter(p =>
    `${p.first_name} ${p.last_name}`.toLowerCase().includes(q)
  )
})

const sortedSkaters = computed(() => {
  const skaters = pool.value.skaters || []
  const q = playerFilter.value.toLowerCase()
  const filtered = q
    ? skaters.filter(p => `${p.first_name} ${p.last_name}`.toLowerCase().includes(q))
    : skaters

  return [...filtered].sort((a, b) => {
    // Always sink drafted players to the bottom
    const aDrafted = a.drafted_by ? 1 : 0
    const bDrafted = b.drafted_by ? 1 : 0
    if (aDrafted !== bDrafted) return aDrafted - bDrafted

    let aVal, bVal
    if (sortKey.value === 'name') {
      aVal = `${a.first_name} ${a.last_name}`
      bVal = `${b.first_name} ${b.last_name}`
      return sortDir.value === 'asc' ? aVal.localeCompare(bVal) : bVal.localeCompare(aVal)
    }
    aVal = a[sortKey.value] ?? 0
    bVal = b[sortKey.value] ?? 0
    return sortDir.value === 'asc' ? aVal - bVal : bVal - aVal
  })
})

const sortedGoalies = computed(() => {
  const goalies = pool.value.goalies || []
  const q = playerFilter.value.toLowerCase()
  const filtered = q
    ? goalies.filter(p => `${p.first_name} ${p.last_name}`.toLowerCase().includes(q))
    : goalies

  const goaliePoints = (p) => p.fantasy_points_goalie ?? p.fantasy_points ?? 0
  const goalieFppg = (p) => (p.goalie_games > 0 ? goaliePoints(p) / p.goalie_games : 0)

  return [...filtered].sort((a, b) => {
    const aDrafted = a.drafted_by ? 1 : 0
    const bDrafted = b.drafted_by ? 1 : 0
    if (aDrafted !== bDrafted) return aDrafted - bDrafted

    const key = goalieSortKey.value
    const dir = goalieSortDir.value

    if (key === 'name') {
      const aVal = `${a.first_name} ${a.last_name}`
      const bVal = `${b.first_name} ${b.last_name}`
      return dir === 'asc' ? aVal.localeCompare(bVal) : bVal.localeCompare(aVal)
    }

    let aVal, bVal
    if (key === 'fantasy_points_goalie') {
      aVal = goaliePoints(a); bVal = goaliePoints(b)
    } else if (key === 'fantasy_ppg') {
      aVal = goalieFppg(a); bVal = goalieFppg(b)
    } else {
      aVal = a[key] ?? 0
      bVal = b[key] ?? 0
    }
    return dir === 'asc' ? aVal - bVal : bVal - aVal
  })
})

function statusLabel(s) {
  return { forming: 'Forming', draft_open: 'Draft Open', drafting: 'Drafting', active: 'Active', completed: 'Completed' }[s] || s
}

function statusBadgeClass(s) {
  return { forming: 'badge-info', draft_open: 'badge-warning', drafting: 'badge-warning', active: 'badge-success', completed: 'badge-neutral' }[s] || 'badge-ghost'
}

function formatDay(iso) {
  if (!iso) return ''
  return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
}

function formatDeadline(iso) {
  if (!iso) return ''
  const d = new Date(iso)
  return d.toLocaleString('en-US', { timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone, month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short' })
}

function requireLogin() {
  localStorage.setItem('auth_return_to', route.fullPath)
  loginWithRedirect()
}

async function loadLeague({ silent = false } = {}) {
  if (!silent) loading.value = true
  try {
    const { data } = await api.get(`/api/fantasy/leagues/${route.params.id}`)
    league.value = data
  } catch {
    if (!silent) league.value = null
  } finally {
    if (!silent) loading.value = false
  }
}

async function loadDraftQueue() {
  try {
    const { data } = await api.get(`/api/fantasy/leagues/${route.params.id}/draft/queue`)
    draftQueue.value = data.queue || []
  } catch {
    draftQueue.value = []
  }
}

async function loadPool() {
  try {
    const { data } = await api.get(`/api/fantasy/leagues/${route.params.id}/pool`)
    pool.value = data
  } catch {
    pool.value = { skaters: [], goalies: [] }
  }
}

async function loadPoolSilent() {
  // Reload pool without disrupting scroll position
  try {
    const el = document.querySelector('.pool-scroll-container')
    const scrollTop = el ? el.scrollTop : 0
    const { data } = await api.get(`/api/fantasy/leagues/${route.params.id}/pool`)
    pool.value = data
    await nextTick()
    if (el) el.scrollTop = scrollTop
  } catch {
    // silently ignore on background poll
  }
}

// Local calendar day as YYYY-MM-DD — games carry plain ISO dates, no timezone.
const todayISO = computed(() => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
})

// Where the Games tab should land: today's game, else the next one coming up,
// else the last one played (a finished season opens on its finale).
const focusGameId = computed(() => {
  if (!games.value.length) return null
  const upcoming = games.value.find(g => g.date && g.date >= todayISO.value)
  return (upcoming || games.value[games.value.length - 1]).id
})

async function loadGames(userId = null, { autoScroll = true } = {}) {
  gamesLoading.value = true
  viewUserId.value = userId
  try {
    const params = userId ? `?user_id=${userId}` : ''
    const { data } = await api.get(`/api/fantasy/leagues/${route.params.id}/games${params}`)
    games.value = data.games || []
    if (autoScroll) scrollToFocusGame()
  } catch {
    games.value = []
  } finally {
    gamesLoading.value = false
  }
}

// Scroll the today/next game into view once it's rendered. Only on an explicit
// load — background polls must never yank the page out from under the reader.
async function scrollToFocusGame() {
  await nextTick()
  await nextTick()  // cards render after gamesLoading flips off
  const el = focusGameEl.value
  if (el && typeof el.scrollIntoView === 'function') {
    el.scrollIntoView({ block: 'center', behavior: 'smooth' })
  }
}

async function loadStandings() {
  standingsLoading.value = true
  try {
    const { data } = await api.get(`/api/fantasy/leagues/${route.params.id}/standings`)
    standings.value = data.standings || []
  } catch {
    standings.value = []
  } finally {
    standingsLoading.value = false
  }
}

// ── Trade loaders + actions ──────────────────────────────────────────────────
async function loadTradeState({ silent = false } = {}) {
  try {
    const { data } = await api.get(`/api/fantasy/leagues/${route.params.id}/trade`)
    tradeState.value = data
  } catch {
    if (!silent) tradeState.value = { round: null, turns: [], current_turn: null, is_my_turn: false, can_initiate: false }
  }
}

// Map a manager user_id → team/display name for the turn list.
const tradeManagerName = (userId) => {
  const s = standings.value.find(s => s.user_id === userId)
  return s?.team_name || s?.display_name || `Manager ${userId}`
}

async function loadMyTradeRoster() {
  if (!myUserId.value) return
  tradeRosterLoading.value = true
  try {
    const { data } = await api.get(`/api/fantasy/leagues/${route.params.id}/roster/${myUserId.value}`)
    myTradeRoster.value = data.roster || []
  } catch {
    myTradeRoster.value = []
  } finally {
    tradeRosterLoading.value = false
  }
}

// Role string for a roster player → matches backend type filter.
function playerType(p) {
  if (p.is_goalie) return 'goalie'
  if (p.is_ref) return 'ref'
  return 'skater'
}

// Step 1: select a player to release → load available candidates of the same type.
async function selectRelease(player) {
  tradeError.value = ''
  tradeSelectedAcquire.value = null
  tradeSelectedRelease.value = player.hb_human_id
  tradeAvailableLoading.value = true
  tradeAvailable.value = []
  try {
    const type = playerType(player)
    const { data } = await api.get(
      `/api/fantasy/leagues/${route.params.id}/trade/available?type=${type}`
    )
    tradeAvailable.value = data.players || []
  } catch (e) {
    tradeError.value = e?.response?.data?.message || 'Could not load available players'
  } finally {
    tradeAvailableLoading.value = false
  }
}

// Step 2: select a candidate to acquire (shows the confirm prompt in the template).
function selectAcquire(player) {
  tradeError.value = ''
  tradeSelectedAcquire.value = player.hb_human_id
}

const releaseName = computed(() => {
  const p = myTradeRoster.value.find(p => p.hb_human_id === tradeSelectedRelease.value)
  return p ? (p.player_name || `${p.first_name} ${p.last_name}`) : ''
})
const acquireName = computed(() => {
  const p = tradeAvailable.value.find(p => p.hb_human_id === tradeSelectedAcquire.value)
  return p ? (p.player_name || `${p.first_name} ${p.last_name}`) : ''
})

function resetTradeSelection() {
  tradeSelectedRelease.value = null
  tradeSelectedAcquire.value = null
  tradeAvailable.value = []
  tradeError.value = ''
}

async function confirmTrade() {
  if (!tradeSelectedRelease.value || !tradeSelectedAcquire.value) return
  tradeSubmitting.value = true
  tradeError.value = ''
  try {
    await api.post(`/api/fantasy/leagues/${route.params.id}/trade/swap`, {
      release_hb_human_id: tradeSelectedRelease.value,
      acquire_hb_human_id: tradeSelectedAcquire.value,
    })
    resetTradeSelection()
    // Refresh trade-state first (it advances the turn), then roster/standings.
    await loadTradeState()
    await Promise.all([loadMyTradeRoster(), loadStandings(), loadLeague({ silent: true })])
  } catch (e) {
    tradeError.value = e?.response?.data?.message || 'Trade failed'
  } finally {
    tradeSubmitting.value = false
  }
}

async function skipTrade() {
  tradeSubmitting.value = true
  tradeError.value = ''
  try {
    await api.post(`/api/fantasy/leagues/${route.params.id}/trade/skip`)
    resetTradeSelection()
    await loadTradeState()
    await Promise.all([loadMyTradeRoster(), loadStandings()])
  } catch (e) {
    tradeError.value = e?.response?.data?.message || 'Could not skip'
  } finally {
    tradeSubmitting.value = false
  }
}

async function initiateTradeRound() {
  if (!confirm('Start a trade round now? Managers will take turns (lowest fantasy points first) to make one swap each.')) return
  initiatingTrade.value = true
  try {
    await api.post(`/api/fantasy/leagues/${route.params.id}/trade/initiate`, {})
    await Promise.all([loadTradeState(), loadStandings(), loadMyTradeRoster()])
    activeTab.value = 'trade'
  } catch (e) {
    alert(e?.response?.data?.message || 'Could not start trade round')
  } finally {
    initiatingTrade.value = false
  }
}

async function joinLeague() {
  joinError.value = ''
  joining.value = true
  try {
    const payload = { team_name: joinForm.value.team_name }
    if (league.value?.is_private && joinForm.value.join_code) {
      payload.join_code = joinForm.value.join_code.toUpperCase()
    }
    await api.post(`/api/fantasy/leagues/${route.params.id}/join`, payload)
    showJoinModal.value = false
    joinForm.value = { team_name: '', join_code: '' }
    await loadLeague()
  } catch (e) {
    joinError.value = e?.response?.data?.message || 'Failed to join'
  } finally {
    joining.value = false
  }
}

async function openDraft() {
  openingDraft.value = true
  try {
    await api.post(`/api/fantasy/leagues/${route.params.id}/open-draft`)
    await loadLeague()
    await loadDraftQueue()
    await loadPool()
  } catch (e) {
    alert(e?.response?.data?.message || 'Failed to open draft')
  } finally {
    openingDraft.value = false
  }
}

async function startSeason() {
  startingSeason.value = true
  try {
    await api.post(`/api/fantasy/leagues/${route.params.id}/start`)
    await loadLeague()
  } catch (e) {
    alert(e?.response?.data?.message || 'Failed to start season')
  } finally {
    startingSeason.value = false
  }
}

async function pickPlayer(player) {
  pickError.value = ''
  picking.value = true
  try {
    await api.post(`/api/fantasy/leagues/${route.params.id}/draft`, { hb_human_id: player.hb_human_id })
    await Promise.all([loadDraftQueue(), loadPool(), loadMyQueue(), loadLeague()])
  } catch (e) {
    pickError.value = e?.response?.data?.message || 'Failed to pick player'
  } finally {
    picking.value = false
  }
}

// Load standings when tab changes
// Reload league when auth state resolves — token wasn't available on first load
watch(authLoading, (loading) => {
  if (!loading) loadLeague()
})

watch(isAuthenticated, (authed) => {
  if (authed) loadMyQueue()
}, { immediate: true })

// Auto-refresh draft state every 30s when draft is active
let _draftPollInterval = null
onUnmounted(() => {
  if (_draftPollInterval) clearInterval(_draftPollInterval)
  if (_livePollInterval) clearInterval(_livePollInterval)
})

// Auto-refresh every 60s when there are live games
let _livePollInterval = null
watch(() => league.value?.has_live_game, (hasLive) => {
  if (_livePollInterval) { clearInterval(_livePollInterval); _livePollInterval = null }
  if (hasLive) {
    _livePollInterval = setInterval(async () => {
      await loadLeague({ silent: true })
      if (activeTab.value === 'games') loadGames(viewUserId.value, { autoScroll: false })
      if (activeTab.value === 'standings') loadStandings()
      if (league.value?.status === 'active') loadTradeState({ silent: true })
    }, 60000)
  }
}, { immediate: true })

watch(() => league.value?.status, (status) => {
  if (_draftPollInterval) { clearInterval(_draftPollInterval); _draftPollInterval = null }
  if (['forming', 'draft_open', 'drafting'].includes(status)) {
    _draftPollInterval = setInterval(async () => {
      // Poll silently — don't show spinner or reset scroll position
      await loadLeague({ silent: true })
      await Promise.all([loadDraftQueue(), loadPoolSilent(), loadMyQueue()])
    }, 30000)  // 30s — background silent poll, no spinner/scroll jump
  }
}, { immediate: true })

watch(activeTab, (tab) => {
  if (tab === 'standings') loadStandings()
  if (tab === 'games') loadGames()
  if (tab === 'draft') loadMyQueue()
  if (tab === 'trade') {
    resetTradeSelection()
    loadTradeState().then(() => Promise.all([loadMyTradeRoster(), loadStandings()]))
  }
})

// Auto-switch pool tab based on pick type
// Also trigger queue auto-pick if it's our turn and we have a queue
watch(currentPick, async (pick) => {
  if (!pick || pick.user_id !== myUserId.value) return
  if (pick.is_goalie_pick) poolTab.value = 'goalies'
  else if (pick.is_ref_pick) poolTab.value = 'refs'
  else poolTab.value = 'skaters'

  // If we have a queue, ask the backend to auto-pick from it immediately
  if (myPriorityQueue.value.length > 0) {
    try {
      const { data } = await api.post(`/api/fantasy/leagues/${route.params.id}/draft/process-queue`)
      if (data.picked) {
        await Promise.all([loadDraftQueue(), loadPool(), loadMyQueue(), loadLeague()])
      }
    } catch { /* ignore — manual pick still works */ }
  }
}, { immediate: true })

onMounted(async () => {
  // If user is not logged in and arrived via an invite link, send them to login first
  // then return them to this exact URL (with join_code) after auth
  if (!isAuthenticated.value && route.query.join_code) {
    requireLogin()
    return
  }

  await loadLeague()
  // Load trade state up front so the Trade tab + header button can appear.
  if (league.value && league.value.status === 'active') {
    await loadTradeState({ silent: true })
  }
  // Honor ?tab=draft (or other tab) from notification link
  const tabParam = route.query.tab
  if (tabParam && tabs.value.some(t => t.id === tabParam)) {
    activeTab.value = tabParam
    if (tabParam === 'trade') loadTradeState().then(() => Promise.all([loadMyTradeRoster(), loadStandings()]))
  }
  // Pre-fill join code only if league is still open for new members
  const urlCode = route.query.join_code
  const leagueStillJoinable = ['forming', 'draft_open'].includes(league.value?.status)
  if (urlCode && leagueStillJoinable && league.value?.is_private && !league.value?.is_member) {
    joinForm.value.join_code = String(urlCode).toUpperCase()
    showJoinModal.value = true
  }
  loadMyQueue()  // always load queue — independent of league status / auth timing
  if (league.value && ['forming', 'draft_open', 'drafting'].includes(league.value.status)) {
    await Promise.all([loadDraftQueue(), loadPool()])
  }
})
</script>

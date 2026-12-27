export interface UserOut {
  id: number;
  username: string;
  email: string;
  role: "admin" | "user" | string;
  is_active?: boolean;
  email_verified?: boolean;
  avatar_url?: string | null;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
}

export interface UserSessionOut {
  id: number;
  ip_address?: string | null;
  user_agent?: string | null;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
  is_current: boolean;
}

export interface GameOut {
  id: number;
  name: string;
  participant_type: "individual" | "team" | string;
  team_size: number;
  scoring_type: "win_loss" | "round_score" | "battle_royale_points" | string;
  default_best_of: number;
  max_roster?: number | null;
  points_config?: { placement?: number[]; per_kill?: number } | null;
}

export interface RegistrationFieldDef {
  key: string;
  label: string;
  required: boolean;
}

export interface TournamentOut {
  id: number;
  name: string;
  description?: string | null;
  rules?: string | null;
  game_id: number;
  organizer_id: number;
  organizer_name?: string | null;
  format: string;
  status: "draft" | "open" | "ongoing" | "finished" | "cancelled" | string;
  max_participants: number;
  start_at?: string | null;
  registration_close_at?: string | null;
  total_rounds?: number;
  has_third_place_match?: boolean;
  is_private?: boolean;
  join_code?: string | null;
  require_approval?: boolean;
  allow_waitlist?: boolean;
  registration_fields?: RegistrationFieldDef[] | null;
  created_at?: string | null;
}

export interface TournamentDetailOut extends TournamentOut {
  game: GameOut;
  participants: number;
  my_staff_role?: "co_organizer" | "referee" | string | null;
}

export interface RosterSnapshotItem {
  user_id: number | null;
  guest_id?: number | null;
  username: string;
  role: string;
  team_role?: string | null;
  in_game_id?: string | null;
  server_id?: string | null;
}

export interface RegistrationOut {
  id: number;
  tournament_id: number;
  user_id?: number | null;
  team_id?: number | null;
  token?: string | null;
  is_active?: boolean;
  in_game_id?: string | null;
  participant_name?: string | null;
  approval_status?: string;
  custom_answers?: Record<string, string> | null;
  no_show_warnings?: number;
  warning_note?: string | null;
  roster_snapshot?: RosterSnapshotItem[] | null;
}

export interface TournamentStaffOut {
  tournament_id: number;
  user_id: number;
  username: string;
  staff_role: "co_organizer" | "referee" | string;
  created_at?: string | null;
}

export interface TournamentAnnouncementOut {
  id: number;
  tournament_id: number;
  author_id: number;
  author_username: string;
  title: string;
  content: string;
  is_pinned: boolean;
  created_at?: string | null;
}

export interface BattleRoyaleStanding {
  participant_id: number;
  participant_name?: string | null;
  placement: number;
  kills: number;
  points: number;
}

export interface EvaluationResult {
  grade: "A" | "B" | "C" | "D" | string;
  similarity_score: number;
  notes: string;
  kind: "registration" | "match_report" | string;
  subject_id: number;
  source: "ai" | "fallback" | string;
  attempts: number;
}

export interface MatchOut {
  bracket?: string | null;
  group_no?: number | null;
  next_slot?: number | null;
  loser_next_match_id?: number | null;
  loser_slot?: number | null;
  id: number;
  tournament_id: number;
  round_number: number;
  match_number: number;
  player1_id?: number | null;
  player2_id?: number | null;
  winner_id?: number | null;
  team1_id?: number | null;
  team2_id?: number | null;
  winner_team_id?: number | null;
  next_match_id?: number | null;
  status: "pending" | "reported" | "disputed" | "verified" | string;
  player1_name?: string | null;
  player2_name?: string | null;
  team1_name?: string | null;
  team2_name?: string | null;
  score_p1?: number | null;
  score_p2?: number | null;
  is_walkover?: boolean;
  scheduled_at?: string | null;
  lobby_info?: Record<string, string> | null;
  p1_ready?: boolean;
  p2_ready?: boolean;
  is_third_place?: boolean;
  br_standings?: BattleRoyaleStanding[] | null;
  evidence_url?: string | null;
  evidence_urls?: string[] | null;
}

export interface LeaderboardRow {
  rank: number;
  participant_id: number;
  name: string;
  user_id?: number | null;
  username?: string | null;
  team_id?: number | null;
  team_name?: string | null;
  played: number;
  wins: number;
  draws: number;
  losses: number;
  points: number;
  group_no?: number | null;
  group_rank?: number | null;
  group_points?: number | null;
  buchholz?: number | null;
}

export interface TeamMemberOut {
  in_game_id?: string | null;
  user_id: number;
  username: string;
  role: string;
  joined_at?: string | null;
  avatar_url?: string | null;
}

export interface TeamOut {
  id: number;
  name: string;
  tag: string;
  game_id: number;
  leader_id: number;
  description?: string | null;
  logo_url?: string | null;
  invite_code?: string | null;
  member_count: number;
  created_at?: string | null;
  max_roster: number;
  team_size: number;
  min_accounts: number;
  pending_count: number;
}

export interface TeamGuestOut {
  id: number;
  name: string;
  in_game_id?: string | null;
  joined_at?: string | null;
}

export interface TeamDetailOut extends TeamOut {
  members: TeamMemberOut[];
  guests: TeamGuestOut[];
  join_requests: { user_id: number; username: string }[];
  my_request_status?: "pending" | "rejected" | null;
  invitations: { user_id: number; username: string }[];
  my_invitation: boolean;
}

export interface TeamHistoryTournament {
  tournament_id: number;
  tournament_name: string;
  game_id: number;
  format: string;
  status: string;
  registered_at?: string | null;
}

export interface TeamHistoryMatch {
  match_id: number;
  tournament_id: number;
  tournament_name: string;
  round_number: number;
  match_number: number;
  status: string;
  team1_id?: number | null;
  team2_id?: number | null;
  winner_team_id?: number | null;
  outcome: string;
  score_p1?: number | null;
  score_p2?: number | null;
  placement?: number | null;
  kills?: number | null;
  points?: number | null;
}

export interface TeamHistoryOut {
  team_id: number;
  team_name: string;
  tag: string;
  game_id: number;
  tournaments: TeamHistoryTournament[];
  matches: TeamHistoryMatch[];
}

export interface UserHistoryTournament {
  tournament_id: number;
  tournament_name: string;
  game_id: number;
  format: string;
  status: string;
  participation_type: "individual" | "team" | string;
  team_id?: number | null;
  team_name?: string | null;
  registered_at?: string | null;
}

export interface UserHistoryMatch {
  match_id: number;
  tournament_id: number;
  tournament_name: string;
  round_number: number;
  match_number: number;
  status: string;
  participation_type: "individual" | "team" | string;
  team_id?: number | null;
  team_name?: string | null;
  outcome: string;
  score_p1?: number | null;
  score_p2?: number | null;
  placement?: number | null;
  kills?: number | null;
  points?: number | null;
}

export interface HostedTournament {
  tournament_id: number;
  tournament_name: string;
  game_id?: number | null;
  format: string;
  status: string;
  participants: number;
  start_at?: string | null;
}

export interface UserHistoryOut {
  hosted_tournaments?: HostedTournament[];
  user_id: number;
  username: string;
  tournaments: UserHistoryTournament[];
  matches: UserHistoryMatch[];
  tournaments_hidden?: boolean;
  matches_hidden?: boolean;
}

export interface ChatRoomOut {
  id: number;
  room_type: "match" | "tournament" | "team" | string;
  match_id?: number | null;
  tournament_id?: number | null;
  team_id?: number | null;
  label: string;
  avatar_url?: string | null;
  is_read_only: boolean;
  can_moderate?: boolean;
  created_at?: string | null;
}

export interface ChatRoomMuteOut {
  id: number;
  room_id: number;
  user_id: number;
  username: string;
  muted_by?: number | null;
  reason?: string | null;
  muted_until: string;
}

export interface ChatMessageOut {
  id: number;
  room_id: number;
  room_type: string;
  match_id?: number | null;
  tournament_id?: number | null;
  team_id?: number | null;
  sender_id: number;
  sender_username: string;
  sender_avatar_url?: string | null;
  content: string;
  created_at?: string | null;
}

export interface NotificationOut {
  id: number;
  user_id: number;
  title: string;
  message: string;
  type: string;
  is_read: boolean;
  target_url?: string | null;
  created_at?: string | null;
}

export interface UserGameAccountOut {
  id: number;
  user_id: number;
  game_id: number;
  game_name?: string | null;
  in_game_id: string;
  server_id?: string | null;
  updated_at?: string | null;
}

export interface TrophyOut {
  tournament_id: number;
  tournament_name: string;
  game_id: number;
  game_name?: string | null;
  format: string;
  rank: number;
  participation_type: "individual" | "team" | string;
  team_id?: number | null;
  team_name?: string | null;
}

export interface UserProfileOut {
  user_id: number;
  username: string;
  role: string;
  email_verified?: boolean;
  is_organizer?: boolean;
  display_name?: string | null;
  bio?: string | null;
  avatar_url?: string | null;
  banner_url?: string | null;
  favorite_game_id?: number | null;
  favorite_game_name?: string | null;
  followers_count: number;
  following_count: number;
  posts_count: number;
  tournaments_played: number;
  wins: number;
  is_following?: boolean;
  hide_match_history?: boolean;
  hide_game_accounts?: boolean;
  hide_tournament_history?: boolean;
  hide_trophies?: boolean;
  trophies?: TrophyOut[];
  created_at?: string | null;
}

export interface SearchUserOut {
  user_id: number;
  username: string;
  display_name?: string | null;
  avatar_url?: string | null;
  role: string;
}

export interface GlobalSearchOut {
  query: string;
  tournaments: TournamentOut[];
  teams: TeamOut[];
  users: SearchUserOut[];
}

export interface ContentReportOut {
  id: number;
  reporter_id: number;
  reporter_username: string;
  target_type: "post" | "comment" | "user" | "match" | string;
  target_id: number;
  reason: string;
  status: "open" | "resolved" | "dismissed" | string;
  resolved_by?: number | null;
  resolver_username?: string | null;
  resolution_note?: string | null;
  created_at?: string | null;
}

export interface PostOut {
  id: number;
  author_id: number;
  author_username: string;
  author_avatar_url?: string | null;
  game_id?: number | null;
  game_name?: string | null;
  content: string;
  image_url?: string | null;
  is_hidden?: boolean;
  hidden_reason?: string | null;
  likes_count: number;
  comments_count: number;
  liked_by_me: boolean;
  created_at?: string | null;
}

export interface CommentOut {
  id: number;
  post_id: number;
  author_id: number;
  author_username: string;
  author_avatar_url?: string | null;
  content: string;
  created_at?: string | null;
}

export interface PostDetailOut extends PostOut {
  comments: CommentOut[];
}

export interface DashboardOut {
  users?: number | null;
  tournaments: number;
  tournaments_by_status: Record<string, number>;
  registrations: number;
  matches_by_status: Record<string, number>;
}

export interface AuditLogOut {
  id: number;
  ip_address: string;
  endpoint: string;
  status_code: number;
  action?: string | null;
  user_id?: number | null;
  details?: Record<string, unknown> | null;
  created_at?: string | null;
}

export interface AuditSummaryOut {
  total_requests: number;
  by_status: Record<string, number>;
  endpoints_by_status: Record<string, string[]>;
  unique_ips: number;
}

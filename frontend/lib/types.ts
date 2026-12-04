export type Role = "super_admin" | "department_admin" | "official" | "analyst" | "reviewer";
export type Permission =
  | "draft.write" | "draft.review" | "draft.approve" | "draft.export" | "operations.run" | "system.admin"
  | "audit.view" | "users.manage" | "users.manage_department" | "department.settings";
export type AccountStatus = "active" | "pending_verification" | "suspended";
export type DraftStatus = "draft" | "pending_review" | "pending_approval" | "approved" | "published";
export type DraftFormat = "press_note" | "whatsapp_bulletin" | "social_thread";

export interface User {
  id: number;
  email: string;
  full_name: string;
  role: Role;
  district_id: number | null;
  department_id: number | null;
  is_active: boolean;
  status: AccountStatus;
  permissions: Permission[];
  verified_at: string | null;
  last_login_at: string | null;
  created_at: string;
}
export interface Department { id: number; code: string; name: string; is_active: boolean }
export interface IssuedToken { token: string; purpose: "activate" | "reset"; expires_at: string }
export interface ProvisionResult { user: User; activation: IssuedToken }
export interface District { id: number; code: string; name: string }
export interface Source { n: number; document_id: number; title: string; source_ref: string | null; chunk_id: number; score: number; excerpt: string }
export interface Draft {
  id: number; title: string; body: string; format: DraftFormat; language: string; status: DraftStatus;
  version: number; district_id: number | null; created_by: number; reviewed_by: number | null;
  approved_by: number | null; last_comment: string | null; sources: Source[] | null;
  created_at: string; updated_at: string;
}
export interface Revision { version: number; title: string; body: string; diff: string; edited_by: number; created_at: string }
export interface DraftDetail extends Draft { revisions: Revision[] }
export interface KbDocument { id: number; title: string; source_ref: string | null; language: string; district_id: number | null }
export interface KbStatus {
  embedder: string; semantic: boolean; min_score: number; llm_provider: string;
  documents: number; chunks: number; chunks_needing_reindex: number;
}
export interface SearchHit { document_id: number; title: string; source_ref: string | null; chunk_id: number; score: number; above_threshold: boolean; text: string }
export interface AuditEntry {
  id: number; ts: string; user_id: number | null; action: string; entity_type: string | null;
  entity_id: string | null; ip_address: string | null; details: Record<string, unknown> | null; hash: string;
}

export interface Source {
  id: number; name: string; url: string; kind: string; district_id: number | null; is_active: boolean;
  last_fetched_at: string | null; last_status: string | null; last_error: string | null;
}
export interface Post {
  id: number; source_id: number; title: string; text: string; url: string | null; published_at: string | null;
  fetched_at: string; district_id: number | null; language: string; sentiment: "negative" | "neutral" | "positive";
  sentiment_score: number; sentiment_model: string; topic_id: number | null; mentioned_district_id?: number | null; mention_term?: string | null;
}
export interface Topic { id: number; district_id: number | null; label: string; keywords: string[]; size: number; created_at: string }
export interface Alert {
  kind: "emerging" | "volume_spike" | "negativity"; district_id: number | null; topic_id: number | null; topic_label: string | null;
  recent_posts: number; baseline_posts: number; recent_negative_share: number; baseline_negative_share?: number; expected_posts?: number;
}
export interface DistrictRow { district_id: number | null; district: string; posts: number; negative: number }
export interface Summary {
  days: number; posts: number; by_sentiment: Record<string, number>; by_language: Record<string, number>; by_district: DistrictRow[];
}
export interface TrendPoint { date: string; negative: number; neutral: number; positive: number }
export interface Trend { days: number; timezone: string; points: TrendPoint[] }
export interface IngestResult { source_id: number; fetched: number; new: number; error: string | null }
export interface Related { note: string; sources: { document_id: number; title: string; source_ref: string | null; score: number; above_threshold: boolean; text: string }[] }

export type IssueStatus = "open" | "monitoring" | "escalated" | "resolved" | "dismissed";
export interface PriorityComponent { key: string; raw: number; detail: string; value: number; weight: number; contribution: number }
export interface Priority { score: number; band: "low" | "medium" | "high"; components: PriorityComponent[]; window_hours: number; recent_posts: number; total_posts: number; caveat: string }
export interface Department { id: number; code: string; name: string; is_active: boolean }
export interface Issue {
  id: number; title: string; status: IssueStatus; district_id: number | null; district: string;
  department_id: number | null; department: string | null;
  suggested_department_id: number | null; suggested_department: string | null; suggestion_basis: string[] | null;
  origin_topic_label: string | null; created_by: number; created_at: string; updated_at: string; post_count: number; priority: Priority;
}
export interface IssueEvent { from_status: IssueStatus | null; to_status: IssueStatus; comment: string | null; user_id: number; ts: string }
export interface IssueDetail extends Issue { posts: Post[]; events: IssueEvent[]; sources_count: number }
export interface DistrictOverviewRow {
  district_id: number; code: string; name: string; posts: number; negative: number; negative_share: number | null;
  active_issues: number; top_issue: { id: number; title: string; score: number } | null;
}
export interface DistrictOverview { days: number; districts: DistrictOverviewRow[]; unassigned_posts: number; note: string }

export type Features = Record<string, boolean>;
export interface AdminSettings {
  features: { key: string; label: string; enabled: boolean }[];
  ai: { llm_provider: "ollama" | "gemini" | "none"; ollama_llm_model: string; gemini_model: string; gemini_key_configured: boolean; sends_data_off_premises: boolean; overridden: string[] };
  read_only: { embedder: string | null; embedding_backend_env: string; environment: string; note: string };
}
export interface UsageTotals { count: number; errors: number; avg_ms: number | null; p95_ms: number | null; units: number }
export interface UsageReport {
  days: number; timezone: string; truncated: boolean; totals: Record<string, UsageTotals>;
  daily: ({ date: string } & Record<string, number | string>)[]; top_users: { user_id: number; email: string | null; operations: number }[]; note: string;
}

export interface ChainStatus {
  ok: boolean; first_bad_id: number | null; reason: string | null; entries: number; keyed_entries: number; legacy_entries: number;
  head_id: number | null; head_hash: string | null; anchor_status: "ok" | "missing" | "mismatch" | null;
}
export interface AnchorInfo { anchor: string | null; entries: number; generated_at: string; note: string }

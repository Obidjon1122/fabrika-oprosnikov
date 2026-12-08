export type Mechanic = "mcq" | "image" | "truefalse" | "ordering";
export type QuizMechanic = Mechanic | "mixed";
export type QuizStatus = "generating" | "draft" | "ready" | "error";

export interface TopicLinks {
  wikipedia: string;
  pageviews: string;
  trends: string | null;
}

export interface Trend {
  query: string;
  traffic: string;
  news: { title: string; url: string; source: string }[];
}

export interface Topic {
  id: number;
  title: string;
  description: string | null;
  extract: string | null;
  thumbnail_url: string | null;
  page_url: string;
  rank: number;
  views_1d: number;
  views_7d_avg: number;
  views_7d_estimated: boolean;
  growth: number;
  trend: Trend | null;
  components: Record<string, number>;
  contributions: Record<string, number>;
  score: number;
  reasons: string[];
  pageviews_date: string;
  data_source: "live" | "cache";
  hidden: boolean;
  is_current: boolean;
  links: TopicLinks;
  quizzes: Partial<Record<QuizStatus, number>>;
}

export interface Formula {
  text: string;
  components: Record<string, string>;
  labels: Record<string, string>;
}

export interface TopicsMeta {
  source?: "live" | "cache";
  fetched_at?: string;
  checked_at?: string;
  pageviews_date?: string;
  error?: string | null;
  trends_ok?: boolean;
  trends_error?: string | null;
  trends_count?: number;
  trends_sample?: string[];
  baseline?: {
    top_days_ok?: number;
    from_top?: number;
    per_article_ok?: number;
    per_article_failed?: number;
    estimated?: number;
  };
  needs_refresh?: boolean;
  rejected?: { title: string; reason: string }[];
}

export interface TopicsResponse {
  topics: Topic[];
  meta: TopicsMeta;
  weights: Record<string, number>;
  formula: Formula;
  hidden_count: number;
  data_mode: string;
  refreshing: boolean;
  earlier: Topic[];
}

export interface ImageMeta {
  thumb_url: string;
  image_url?: string;
  file_page: string;
  author: string;
  license: string;
  license_url: string | null;
  credit?: string;
  description?: string;
  label?: string | null;
  relation?: string;
  entity_url?: string | null;
  is_topic?: boolean;
}

export interface SourceItem {
  id: number;
  kind: "summary" | "section" | "wikidata" | "image" | "related";
  title: string;
  url: string;
  text: string;
  position: number;
  stale: boolean;
  data_source: string;
  retrieved_at: string;
  image?: ImageMeta;
  meta?: Record<string, unknown>;
}

export interface Stage {
  key: string;
  label: string;
  status: "pending" | "running" | "done" | "error";
  detail: string;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface QuizBrief {
  id: number;
  topic_id: number;
  job_id: number | null;
  slot: number;
  kind: string;
  title: string;
  description: string;
  mechanic: QuizMechanic;
  difficulty: string;
  subtopic: string;
  status: QuizStatus;
  error: string | null;
  questions_per_play: number;
  generator: string;
  questions_total: number;
  questions_enabled: number;
  pending_drafts: number;
  warnings: number;
  mechanics: Mechanic[];
  topic_title: string | null;
  updated_at: string;
  ready_at: string | null;
}

export interface Job {
  id: number;
  topic_id: number;
  status: "queued" | "running" | "done" | "error";
  current_stage: string | null;
  stages: Stage[];
  generator: string;
  fail_stage: string | null;
  error: string | null;
  log: string[];
  rejected: { prompt: string; errors: string[]; origin?: string }[];
  llm_errors: string[];
  created_at: string;
  quizzes: QuizBrief[];
}

export interface TopicDetail {
  topic: Topic;
  jobs: Job[];
  quizzes: QuizBrief[];
  llm_provider: string;
  stages: Record<string, string>;
  formula: Formula;
}

export interface Option {
  id: string;
  text: string;
  image_source_id?: number | null;
  year?: number;
}

export interface Revision {
  id: number;
  version: number | null;
  status: "current" | "superseded" | "pending" | "rejected";
  author: string;
  content: {
    prompt: string;
    options: Option[];
    answer: unknown;
    explanation: string;
    support_snippet: string;
    source_ids: number[];
    image_source_id: number | null;
    difficulty: number;
    mechanic: Mechanic;
  };
  warnings: string[];
  note: string;
  created_at: string;
  reviewed_at: string | null;
}

export interface EditorQuestion {
  id: number;
  quiz_id: number;
  position: number;
  mechanic: Mechanic;
  prompt: string;
  options: Option[];
  answer: string | boolean | string[];
  explanation: string;
  support_snippet: string;
  source_ids: number[];
  image_source_id: number | null;
  tags: Record<string, unknown>;
  warnings: string[];
  base_difficulty: number;
  base_level: string;
  initial_rating: number;
  rating: number;
  level: number;
  level_label: string;
  level_changed: boolean;
  weight: number;
  initial_weight: number;
  enabled: boolean;
  status: "draft" | "approved";
  origin: string;
  version: number;
  stats: {
    attempts: number;
    accuracy: number | null;
    skips: number;
    avg_time_s: number | null;
    thumbs_up: number;
    thumbs_down: number;
    edits: number;
  };
  pending: Revision | null;
  updated_at: string;
}

export interface QuizDetail {
  quiz: QuizBrief;
  topic: { id: number; title: string; page_url: string };
  questions: EditorQuestion[];
  sources: Record<string, SourceItem>;
  available_sources: { id: number; kind: string; title: string }[];
  available_images: SourceItem[];
  readiness_problems: string[];
}

export interface PublicImage {
  source_id: number;
  thumb_url: string;
  author: string;
  license: string;
  license_url: string | null;
}

export interface PublicQuestion {
  id: number;
  mechanic: Mechanic;
  prompt: string;
  version: number;
  options: { id: string; text: string; image: PublicImage | null }[];
  image: PublicImage | null;
  time_limit_s: number;
  level: number;
  level_label: string;
}

export interface Presented {
  question: PublicQuestion;
  reason: string;
  position: number;
  total: number;
}

export interface PlayState {
  id: number;
  quiz_id: number;
  status: "active" | "finished";
  preview: boolean;
  total: number;
  answered: number;
  score: number;
  streak: number;
  max_streak: number;
  correct: number;
  rating_start: number;
  rating_end: number | null;
}

export interface PlayerInfo {
  id: string;
  name: string;
  rating: number;
  level: number;
  level_label: string;
  games: number;
  answers: number;
}

export interface PointsBreakdown {
  points: number;
  accuracy_points: number;
  time_bonus: number;
  streak_mult: number;
  difficulty_mult: number;
  base: number;
  partial: number;
  is_correct: boolean;
  new_streak: number;
  timed_out: boolean;
  skipped: boolean;
}

export interface Feedback {
  question_id: number;
  is_correct: boolean;
  partial: number;
  points: PointsBreakdown;
  correct_answer: unknown;
  correct_text: string;
  your_response: unknown;
  explanation: string;
  support_snippet: string;
  sources: SourceItem[];
  rating: { before: number; after: number; delta: number; applied: boolean; expected: number; time_note: string };
  question_rating: { before: number; after: number };
}

export interface AnswerResult {
  feedback: Feedback;
  finished: boolean;
  next?: Presented;
  play: PlayState;
  player: PlayerInfo;
}

export interface StartResult extends Presented {
  play: PlayState;
  quiz: { id: number; title: string; mechanic: QuizMechanic; topic_title: string; description: string };
  player: PlayerInfo;
}

export interface PlaySummary {
  play: PlayState;
  quiz: { id: number; title: string; topic_title: string; mechanic: QuizMechanic; description: string };
  player: PlayerInfo;
  answers: {
    question_id: number;
    prompt: string;
    mechanic: Mechanic;
    version_played: number;
    current_version: number;
    response: unknown;
    skipped: boolean;
    is_correct: boolean;
    partial: number;
    points: number;
    breakdown: PointsBreakdown;
    time_ms: number;
    correct_text: string;
    explanation: string;
    support_snippet: string;
    options: { id: string; text: string }[];
    image: PublicImage | null;
    sources: SourceItem[];
    reason: string;
    rating_before: number;
    rating_after: number;
  }[];
  accuracy: number;
  max_score: number;
  grade: { title: string; text: string };
  current: Presented | null;
}

export interface AdaptationParam {
  key: string;
  group: string;
  label: string;
  description: string;
  value: number;
  default: number;
  min: number;
  max: number;
  adaptive: boolean;
  changed: boolean;
  updated_at: string | null;
}

export interface AdaptationEvent {
  id: number;
  created_at: string;
  signal: string;
  actor: string;
  target: string;
  target_label: string;
  old_value: number | null;
  new_value: number | null;
  reason: string;
  context: Record<string, unknown>;
}

export interface AdaptationOverview {
  params: AdaptationParam[];
  events: AdaptationEvent[];
  players: { id: string; name: string; rating: number; level: string; answers: number; games: number }[];
  questions: {
    id: number;
    quiz_id: number;
    prompt: string;
    mechanic: Mechanic;
    base_level: string;
    level: string;
    initial_rating: number;
    rating: number;
    weight: number;
    attempts: number;
    accuracy: number | null;
  }[];
  signal_counts: Record<string, number>;
  reset_scopes: Record<string, string>;
}

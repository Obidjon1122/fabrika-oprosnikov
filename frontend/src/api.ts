import type {
  AdaptationOverview,
  AnswerResult,
  EditorQuestion,
  Job,
  PlayerInfo,
  PlaySummary,
  QuizBrief,
  QuizDetail,
  Revision,
  SourceItem,
  StartResult,
  TopicDetail,
  TopicsResponse,
} from "./types";

/** Error with the pipeline stage that failed (shown in the UI). */
export class ApiError extends Error {
  status: number;
  stage: string | null;
  errors: string[];
  constructor(status: number, message: string, stage: string | null = null, errors: string[] = []) {
    super(message);
    this.status = status;
    this.stage = stage;
    this.errors = errors;
  }
}

async function request<T>(method: string, url: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, {
      method,
      headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, "Сервер недоступен — проверьте, что backend запущен", "network");
  }
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok) {
    const detail = (data as { detail?: unknown } | null)?.detail;
    if (detail && typeof detail === "object" && "message" in detail) {
      const d = detail as { message: string; stage?: string | null; errors?: string[] };
      throw new ApiError(res.status, d.message, d.stage ?? null, d.errors ?? []);
    }
    if (Array.isArray(detail)) {
      const msgs = detail.map((x: { msg?: string; loc?: unknown[] }) => `${(x.loc || []).slice(1).join(".")}: ${x.msg}`);
      throw new ApiError(res.status, "Некорректные данные: " + msgs.join("; "), "validation", msgs);
    }
    throw new ApiError(res.status, typeof detail === "string" ? detail : `Ошибка сервера (HTTP ${res.status})`);
  }
  return data as T;
}

const get = <T>(u: string) => request<T>("GET", u);
const post = <T>(u: string, b: unknown = {}) => request<T>("POST", u, b);

export const api = {
  health: () => get<{ ok: boolean; data_mode: string; llm_provider: string; snapshot: Record<string, string> }>("/api/health"),
  topics: (includeHidden = false) => get<TopicsResponse>(`/api/topics${includeHidden ? "?include_hidden=true" : ""}`),
  refreshTopics: () => post<TopicsResponse>("/api/topics/refresh"),
  topic: (id: number) => get<TopicDetail>(`/api/topics/${id}`),
  materials: (id: number) =>
    get<{ sources: SourceItem[]; fetched: boolean; data_source: string | null; retrieved_at: string | null }>(
      `/api/topics/${id}/materials`,
    ),
  fetchMaterials: (id: number, force = false) =>
    post<{ sources: SourceItem[]; fetched: boolean; warning: string | null; data_source: string | null; retrieved_at: string | null }>(
      `/api/topics/${id}/materials${force ? "?force=true" : ""}`,
    ),
  dismissTopic: (id: number) => post<{ ok: boolean }>(`/api/topics/${id}/dismiss`),
  restoreTopic: (id: number) => post<{ ok: boolean }>(`/api/topics/${id}/restore`),
  generate: (id: number, generator: string, failStage: string | null) =>
    post<{ job: Job; adaptation: unknown[] }>(`/api/topics/${id}/generate`, { generator, fail_stage: failStage }),
  job: (id: number) => get<Job>(`/api/jobs/${id}`),
  retryJob: (id: number) => post<Job>(`/api/jobs/${id}/retry`),
  quizzes: (status?: string) => get<{ quizzes: QuizBrief[] }>(`/api/quizzes${status ? `?status=${status}` : ""}`),
  quiz: (id: number) => get<QuizDetail>(`/api/quizzes/${id}`),
  patchQuiz: (id: number, body: Partial<{ title: string; description: string; questions_per_play: number }>) =>
    request<QuizDetail>("PATCH", `/api/quizzes/${id}`, body),
  setQuizStatus: (id: number, status: "ready" | "draft") => post<QuizDetail>(`/api/quizzes/${id}/status`, { status }),
  editQuestion: (id: number, body: Record<string, unknown>) =>
    request<{ question: EditorQuestion; quiz: QuizDetail }>("PUT", `/api/questions/${id}`, body),
  vote: (id: number, vote: "up" | "down") => post<{ question: EditorQuestion; adaptation: unknown[] }>(`/api/questions/${id}/vote`, { vote }),
  setEnabled: (id: number, enabled: boolean) => post<{ question: EditorQuestion; quiz: QuizDetail }>(`/api/questions/${id}/enabled`, { enabled }),
  regenerate: (id: number, generator: string) => post<{ revision: Revision; quiz: QuizDetail }>(`/api/questions/${id}/regenerate`, { generator }),
  revisions: (id: number) => get<{ revisions: Revision[] }>(`/api/questions/${id}/revisions`),
  approve: (rid: number) => post<{ question: EditorQuestion; quiz: QuizDetail }>(`/api/revisions/${rid}/approve`),
  reject: (rid: number) => post<{ quiz: QuizDetail }>(`/api/revisions/${rid}/reject`),
  source: (id: number) => get<SourceItem>(`/api/sources/${id}`),
  upsertPlayer: (id: string | null, name: string) => post<PlayerInfo>("/api/players", { id, name }),
  player: (id: string) => get<PlayerInfo>(`/api/players/${id}`),
  resetPlayer: (id: string) => post<PlayerInfo>(`/api/players/${id}/reset`),
  startPlay: (quizId: number, playerId: string, preview: boolean) =>
    post<StartResult>("/api/play/start", { quiz_id: quizId, player_id: playerId, preview }),
  answer: (playId: number, body: { question_id: number; response: unknown; time_ms: number; skipped: boolean }) =>
    post<AnswerResult>(`/api/play/${playId}/answer`, body),
  playSummary: (playId: number) => get<PlaySummary>(`/api/play/${playId}`),
  adaptation: () => get<AdaptationOverview>("/api/adaptation"),
  resetAdaptation: (scope: string) => post<AdaptationOverview>("/api/adaptation/reset", { scope }),
};

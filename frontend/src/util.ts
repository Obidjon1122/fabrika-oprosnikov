import type { Mechanic, QuizMechanic, QuizStatus } from "./types";

export const MECH_LABEL: Record<QuizMechanic, string> = {
  mcq: "Выбор ответа",
  image: "Угадай по картинке",
  truefalse: "Правда или вымысел",
  ordering: "Хронология",
  mixed: "Смешанные механики",
};

export const MECH_ICON: Record<QuizMechanic, string> = {
  mcq: "🅰️",
  image: "🖼️",
  truefalse: "⚖️",
  ordering: "🧭",
  mixed: "🎲",
};

export const STATUS_LABEL: Record<QuizStatus, string> = {
  generating: "Создаётся",
  draft: "Редактирование",
  ready: "Готов к публикации",
  error: "Ошибка",
};

export const STAGE_LABEL: Record<string, string> = {
  topics: "Загрузка популярных тем",
  materials: "Сбор материалов",
  facts: "Извлечение фактов",
  questions: "Генерация вопросов",
  validation: "Проверка вопросов",
  media: "Проверка медиа",
  assemble: "Сборка опросников",
  editing: "Сохранение правки",
  network: "Связь с сервером",
  generating: "Создание опросника",
  draft: "Черновик",
  error: "Ошибка",
};

export const KIND_LABEL: Record<string, string> = {
  summary: "Аннотация",
  section: "Раздел статьи",
  wikidata: "Wikidata",
  image: "Изображение Commons",
  related: "Похожая статья",
};

/** "Тип: заголовок" without repeating the type when the title already starts with it. */
export function sourceLabel(kind: string, title: string): string {
  const k = KIND_LABEL[kind] ?? kind;
  const first = (x: string) => x.split(/[:\s]/)[0].toLowerCase();
  return first(title) === first(k) ? title : `${k}: ${title}`;
}

export const LEVEL_LABEL: Record<number, string> = { 1: "лёгкий", 2: "средний", 3: "сложный" };

export const FACTOR_COLOR: Record<string, string> = {
  views: "var(--c-topic)",
  growth: "var(--c-growth)",
  trends: "var(--c-trend)",
};

export function fmtInt(n: number): string {
  return Math.round(n).toLocaleString("ru-RU");
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z");
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("ru-RU", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function pct(x: number | null | undefined): string {
  return x === null || x === undefined ? "—" : `${Math.round(x * 100)}%`;
}

export function signed(n: number, digits = 0): string {
  const s = n.toFixed(digits);
  return n > 0 ? `+${s}` : s;
}

export function isMechanic(m: string): m is Mechanic {
  return ["mcq", "image", "truefalse", "ordering"].includes(m);
}

/** Split text around a snippet (case/quote-insensitive best effort) for highlighting. */
export function splitHighlight(text: string, snippet: string): [string, string, string] | null {
  const norm = (s: string) =>
    s.toLowerCase().replace(/ё/g, "е").replace(/[«»“”„"]/g, '"').replace(/[‐‑‒–—―]/g, "-");
  const lines = snippet.split("\n").map((l) => l.trim()).filter(Boolean);
  const nt = norm(text);
  for (const line of lines) {
    const target = norm(line).replace(/[.;:,\s]+$/, "");
    const i = nt.indexOf(target);
    if (i >= 0) return [text.slice(0, i), text.slice(i, i + target.length), text.slice(i + target.length)];
  }
  return null;
}

/** Who made a revision: "editor" | "generator:rule" | "generator:llm". */
export function authorLabel(author: string): string {
  if (author === "editor") return "редактор";
  if (author === "generator:llm") return "ИИ";
  if (author.startsWith("generator")) return "генератор по правилам";
  return author;
}

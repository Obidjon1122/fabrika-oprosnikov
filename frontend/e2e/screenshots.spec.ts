import { expect, test, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

/**
 * Captures docs/screenshots/*.png. Not part of the regular e2e run:
 *   npm run screenshots          (E2E_DATA_MODE=auto → live data, falls back to the snapshot)
 */
test.skip(!process.env.SCREENSHOTS, "set SCREENSHOTS=1 (npm run screenshots)");

const OUT = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "docs", "screenshots");
mkdirSync(OUT, { recursive: true });

async function settle(page: Page) {
  // images loaded, animations finished
  await page.waitForLoadState("networkidle").catch(() => undefined);
  await page.evaluate(async () => {
    const imgs = Array.from(document.images).filter((i) => !i.complete);
    await Promise.race([
      Promise.all(imgs.map((i) => new Promise((r) => { i.onload = i.onerror = r; }))),
      new Promise((r) => setTimeout(r, 8000)),
    ]);
  });
  await page.waitForTimeout(400);
}

async function shot(page: Page, name: string, fullPage = false) {
  await settle(page);
  await page.screenshot({ path: join(OUT, `${name}.png`), fullPage, animations: "disabled" });
}

async function answerCurrent(page: Page, pickWrong = false) {
  if (await page.locator(".ordering").count()) {
    await page.getByRole("button", { name: /Проверить порядок/ }).click();
  } else {
    const answers = page.locator(".answer:not([disabled])");
    await answers.nth(pickWrong ? (await answers.count()) - 1 : 0).click();
  }
  await expect(page.locator(".feedback")).toBeVisible();
}

test.describe.configure({ mode: "serial" });

test("editor and player screens", async ({ page, request }) => {
  test.setTimeout(300_000);

  // --- Topics (wait for the background live refresh)
  await page.goto("/editor");
  await expect(page.locator(".topic-card").first()).toBeVisible();
  await expect(page.getByText("Загружаю свежие темы")).toHaveCount(0, { timeout: 90_000 });
  await shot(page, "01-editor-topics");
  await page.locator(".formula summary").click();
  await page.locator(".formula").scrollIntoViewIfNeeded();
  await shot(page, "02-popularity-formula");

  // --- Topic: materials
  const card = page.locator(".topic-card").filter({ hasNot: page.locator(".tiny-tag.ok") }).first();
  await card.locator("h3 a").click();
  await expect(page.locator(".src-item, .materials .state-error").first()).toBeVisible({ timeout: 90_000 });
  await shot(page, "03-topic-materials");
  await page.locator(".tab", { hasText: "Медиа" }).click();
  await shot(page, "04-materials-media");
  await page.locator(".tab", { hasText: "Wikidata" }).click();

  // --- Generation: simulated failure → retry from the failed stage
  await page.locator(".check-mode-box summary").click();
  await page.locator(".check-mode-box select").selectOption("media");
  await page.getByRole("button", { name: /Создать 5 опросников/ }).click();
  const retry = page.getByRole("button", { name: /Повторить с этапа/ });
  await expect(retry).toBeVisible({ timeout: 90_000 });
  await page.locator(".panel.generation").scrollIntoViewIfNeeded();
  await shot(page, "05-generation-error-retry");
  await retry.click();
  await expect(page.locator(".job .pill").first()).toContainText(/готово/i, { timeout: 90_000 });
  await page.locator(".quiz-cards").scrollIntoViewIfNeeded();
  await shot(page, "06-five-quizzes");
  const topicUrl = page.url();

  // --- Quiz editor: traceability, source modal, edit form, regeneration draft
  await page.locator(".quiz-card.status-draft").first().getByRole("link", { name: /Редактировать/ }).click();
  await expect(page.locator(".question-card").first()).toBeVisible();
  await shot(page, "07-quiz-editor");
  await page.locator(".question-card").first().locator(".source-chip").first().click();
  await expect(page.locator(".modal")).toBeVisible();
  await shot(page, "08-source-with-highlight");
  await page.getByRole("button", { name: "Закрыть" }).click();
  const q1 = page.locator(".question-card").first();
  await q1.getByRole("button", { name: /Править/ }).click();
  await q1.scrollIntoViewIfNeeded();
  await shot(page, "09-question-edit-form");
  const prompt = q1.locator("textarea").first();
  await prompt.fill(`${await prompt.inputValue()} (уточнено редакцией)`);
  await q1.getByRole("button", { name: /Сохранить правку/ }).click();
  await expect(q1.locator(".q-prompt")).toContainText("уточнено редакцией");
  const q2 = page.locator(".question-card").nth(1);
  await q2.getByRole("button", { name: /Перегенерировать/ }).click();
  await expect(q2.locator(".pending")).toBeVisible();
  await q2.scrollIntoViewIfNeeded();
  await shot(page, "10-regenerated-draft-review");
  await q2.locator(".pending").getByRole("button", { name: /Принять|Одобрить/ }).click();
  await page.getByRole("button", { name: /Готов к публикации/ }).click();
  await expect(page.locator(".banner-state-ready")).toBeVisible();
  await page.evaluate(() => window.scrollTo(0, 0));
  await shot(page, "11-quiz-ready");

  // publish the other quizzes of the topic so the catalog is full (status only)
  const topicId = Number(topicUrl.split("/").pop());
  const detail = await (await request.get(`/api/topics/${topicId}`)).json();
  for (const q of detail.quizzes) {
    if (q.status === "draft") await request.post(`/api/quizzes/${q.id}/status`, { data: { status: "ready" } });
  }

  // --- Player
  await page.getByRole("link", { name: /Игра/ }).click();
  await expect(page.locator(".game-card").first()).toBeVisible();
  await shot(page, "12-player-catalog");

  const topicTitle = detail.topic.title as string;
  const group = page.locator(".catalog-group", { hasText: topicTitle });
  const picture = group.locator(".game-card.gc-image");
  if (await picture.count()) {
    await picture.first().click();
    await expect(page.locator(".q-stage")).toBeVisible();
    await shot(page, "13-play-picture-question");
    await answerCurrent(page, true);
    await shot(page, "14-play-feedback-wrong");
    await page.getByRole("link", { name: /Игра/ }).click();
    await expect(page.locator(".game-card").first()).toBeVisible();
  }
  const timeline = group.locator(".game-card.gc-ordering");
  if (await timeline.count()) {
    await timeline.first().click();
    await expect(page.locator(".ordering")).toBeVisible();
    await shot(page, "15-play-timeline");
    await page.getByRole("link", { name: /Игра/ }).click();
    await expect(page.locator(".game-card").first()).toBeVisible();
  }
  const mcqCard = group.locator(".game-card.gc-mcq").first();
  const mcqId = Number((await mcqCard.getAttribute("href"))!.split("/").pop());
  // the editor view knows the answers: play like a strong player (one mistake) for a realistic result
  const editorQuiz = await (await request.get(`/api/quizzes/${mcqId}`)).json();
  const correctByPrompt = new Map<string, string>();
  for (const q of editorQuiz.questions) {
    correctByPrompt.set(q.prompt, q.options.find((o: { id: string }) => o.id === q.answer)?.text ?? "");
  }
  await mcqCard.click();
  await expect(page.locator(".q-stage")).toBeVisible();
  await shot(page, "16-play-edited-question-first");
  for (let i = 0; i < 12; i++) {
    const prompt = (await page.locator(".q-text").textContent())?.trim() ?? "";
    const correct = correctByPrompt.get(prompt);
    if (correct && i !== 2) {
      await page.locator(".answer:not([disabled])", { hasText: correct }).first().click();
      await expect(page.locator(".feedback")).toBeVisible();
    } else {
      await answerCurrent(page, true);
    }
    if (i === 0) await shot(page, "17-play-feedback-correct");
    const next = page.getByRole("button", { name: /Дальше|Результаты/ });
    const last = (await next.textContent())?.includes("Результаты");
    await next.click();
    if (last) break;
  }
  await expect(page.locator(".results")).toBeVisible();
  await page.waitForTimeout(2600); // confetti done
  await shot(page, "18-result", true);

  // --- Adaptation
  await page.getByRole("link", { name: /Адаптация/ }).click();
  await expect(page.locator(".ev").first()).toBeVisible();
  await shot(page, "19-adaptation", true);

  // --- Media error state with retry (check mode in the footer)
  await page.goto(topicUrl);
  await page.locator(".tab", { hasText: "Медиа" }).click();
  await page.locator(".check-mode input").check();
  await page.reload();
  await page.locator(".tab", { hasText: "Медиа" }).click();
  await expect(page.locator(".img-error").first()).toBeVisible();
  await page.locator(".panel.materials").scrollIntoViewIfNeeded();
  await shot(page, "20-media-error-retry");
  await page.locator(".check-mode input").uncheck();

  // --- Mobile
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/editor");
  await expect(page.locator(".topic-card").first()).toBeVisible();
  await shot(page, "21-mobile-topics");
  await page.goto("/play");
  await group.first().waitFor();
  await page.locator(".catalog-group", { hasText: topicTitle }).locator(".game-card").first().click();
  await expect(page.locator(".q-stage")).toBeVisible();
  await shot(page, "22-mobile-play");
});

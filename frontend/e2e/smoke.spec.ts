import { expect, test, type Page } from "@playwright/test";

/**
 * UI smoke test of the check scenario (offline snapshot of real data, no API keys):
 * topics with popularity → topic materials → generation with a simulated failure → retry from the
 * failed stage → 5 quizzes → edit a question → ready → play (edited question shown) → result with
 * sources → adaptation log.
 */
const TOPIC = "Сталин, Иосиф Виссарионович"; // has materials in the committed snapshot

async function answerCurrent(page: Page) {
  if (await page.locator(".ordering").count()) {
    await page.getByRole("button", { name: /Проверить порядок/ }).click();
  } else {
    await page.locator(".answer:not([disabled])").first().click();
  }
  await expect(page.locator(".feedback")).toBeVisible();
}

test("check scenario: topic → 5 quizzes → edit → ready → play → result", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));

  // 1. Topics from real sources with a popularity explanation
  await page.goto("/editor");
  await expect(page.locator(".topic-card").first()).toBeVisible();
  expect(await page.locator(".topic-card").count()).toBeGreaterThanOrEqual(10);
  await expect(page.locator(".banner").first()).toContainText(/снимок|Живые данные/);
  await expect(page.locator(".topic-card .reasons li").first()).toContainText("Wikimedia Pageviews");

  // 2. The editor picks a topic and sees its source materials
  await page.locator(".topic-card", { hasText: TOPIC }).getByRole("link", { name: TOPIC }).click();
  await expect(page.locator(".src-item").first()).toBeVisible();
  await expect(page.locator(".tab", { hasText: "Wikidata" })).toBeVisible();
  await page.locator(".tab", { hasText: "Медиа" }).click();
  await expect(page.locator(".media-card").first()).toBeVisible();

  // 3. Generation with a simulated failure of the validation stage → error shows the stage → retry
  await page.locator(".check-mode-box summary").click();
  await page.locator(".check-mode-box select").selectOption("validation");
  await page.getByRole("button", { name: /Создать 5 опросников/ }).click();
  const retry = page.getByRole("button", { name: /Повторить с этапа «Проверка вопросов»/ });
  await expect(retry).toBeVisible();
  await expect(page.locator(".step-error")).toContainText("Проверка вопросов");
  await retry.click();
  await expect(page.locator(".job .pill").first()).toContainText(/готово/i);
  await expect(page.locator(".quiz-card")).toHaveCount(5);
  await expect(page.locator(".quiz-card.status-draft")).toHaveCount(5);

  // 4. Edit a question; the edit is saved as a new revision
  await page.locator(".quiz-card.status-draft").first().getByRole("link", { name: /Редактировать/ }).click();
  const q1 = page.locator(".question-card").first();
  await expect(q1).toBeVisible();
  await q1.getByRole("button", { name: /Править/ }).click();
  const prompt = q1.locator("textarea").first();
  const edited = `${await prompt.inputValue()} (проверено редакцией)`;
  await prompt.fill(edited);
  await q1.getByRole("button", { name: /Сохранить правку/ }).click();
  await expect(q1.locator(".q-prompt")).toContainText("(проверено редакцией)");
  await expect(q1).toContainText("v2");

  // 5. Ready for publication (status only)
  await page.getByRole("button", { name: /Готов к публикации/ }).click();
  await expect(page.locator(".banner-state-ready")).toBeVisible();
  const quizTitle = await page.locator(".title-input").inputValue();

  // 6. Player: the quiz is in the catalog; the edited question comes first
  await page.getByRole("link", { name: /Игра/ }).click();
  await page.locator(".catalog-group", { hasText: TOPIC }).locator(".game-card", { hasText: quizTitle }).click();
  await expect(page.locator(".q-text")).toContainText("(проверено редакцией)");
  for (let i = 0; i < 12; i++) {
    await answerCurrent(page);
    await expect(page.locator(".feedback .fb-src, .feedback .src-link").first()).toBeVisible();
    const next = page.getByRole("button", { name: /Дальше|Результаты/ });
    const last = (await next.textContent())?.includes("Результаты");
    await next.click();
    if (last) break;
  }

  // 7. Result with score, sources and the rating change
  await expect(page.locator(".results")).toBeVisible();
  await expect(page.locator(".result-stats")).toContainText("очков");
  await expect(page.locator(".review .src-link").first()).toBeVisible();

  // 8. Adaptation: the signals are logged
  await page.getByRole("link", { name: /Адаптация/ }).click();
  await expect(page.locator(".ev").first()).toBeVisible();
  await expect(page.locator(".timeline")).toContainText("ответ игрока");
  await expect(page.locator(".timeline")).toContainText("правка редактора");
  await expect(page.locator(".timeline")).toContainText("выбор темы");

  expect(errors).toEqual([]);
});

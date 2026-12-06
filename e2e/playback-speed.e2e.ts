import { expect, test, type Page } from "@playwright/test";

async function openGraph(page: Page) {
	await page.goto("/");
	await page.getByRole("tab", { name: "Graph" }).click();
	await expect(page.locator("#play")).toBeEnabled();
}

async function replayMs(page: Page, speed: string): Promise<number> {
	await page.locator("#speed").selectOption(speed);
	await page.locator("#first").click();
	const started = Date.now();
	await page.locator("#play").click();
	await page.waitForFunction(() => (document.querySelector("#next") as HTMLButtonElement).disabled);
	return Date.now() - started;
}

test("replay speed set by keyboard sticks and shortens the replay", { tag: "@firefox" }, async ({ page }) => {
	await openGraph(page);
	const speed = page.locator("#speed");
	await speed.focus();
	await page.keyboard.press("ArrowDown");
	await expect(speed).toHaveValue("2");
	await page.waitForTimeout(500);
	await expect(speed).toHaveValue("2");

	const slow = await replayMs(page, "1");
	const fast = await replayMs(page, "8");
	await expect(speed).toHaveValue("8");
	expect(fast).toBeLessThan(slow / 2);
});

test("replay speed picked from the opened list sticks", { tag: "@firefox" }, async ({ page }) => {
	await openGraph(page);
	const speed = page.locator("#speed");
	await speed.click();
	await page.keyboard.press("ArrowDown");
	await page.keyboard.press("ArrowDown");
	await page.keyboard.press("Enter");
	await expect(speed).toHaveValue("4");
	await page.waitForTimeout(500);
	await expect(speed).toHaveValue("4");
});

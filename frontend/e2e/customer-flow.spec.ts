// End-to-end smoke test of the main flow, through the real UI and the real API:
// register -> search -> book -> branch staff start and complete the trip -> customer rates it.
// Needs: the API on :8000 with seeded data (scripts/seed.*). Playwright starts the web app itself.
import { expect, type Page, test } from "@playwright/test";

/** A Date as the value of <input type="datetime-local"> in Bengaluru time. */
function istInput(d: Date): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(d);
  const get = (t: string) => parts.find((p) => p.type === t)!.value;
  return `${get("year")}-${get("month")}-${get("day")}T${get("hour")}:${get("minute")}`;
}

async function staffLogin(page: Page) {
  await page.goto("/admin/login");
  await page.getByLabel("Username").fill("staff_bengaluru");
  await page.getByLabel("Password").fill("Staff@1234");
  await page.getByRole("button", { name: "Log in" }).click();
  // staff land on their bookings page once the login has finished
  await expect(page.getByRole("heading", { name: "Bookings & trips" })).toBeVisible();
}

test("register, search, book, start, complete, rate", async ({ page }) => {
  const n = Date.now().toString().slice(-7);
  const email = `e2e${n}@rental.test`;
  const password = "E2eTest123";

  // 1. register (new customers are logged in straight away)
  await page.goto("/register");
  await page.getByLabel("Full name").fill("E2E Tester");
  await page.getByLabel("Mobile number").fill(`98${n.padStart(8, "0")}`.slice(0, 10));
  await page.getByLabel("Email").fill(email);
  await page.getByLabel(/^Password/).fill(password);
  await page.getByLabel("Driving licence number").fill(`KA01${n}9999`);
  await page.getByLabel("Licence valid until").fill("2034-12-31");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("link", { name: "My bookings" })).toBeVisible();

  // 2. search: Bengaluru, starting in 70 minutes (staff may start a trip up to 2 hours early)
  const start = new Date(Date.now() + 70 * 60_000);
  // the search is four steps: route -> when -> vehicle -> extras
  await page.getByLabel("Pickup branch").selectOption({ label: "Bengaluru Central Branch" });
  await page.getByRole("button", { name: /Next: When/ }).click();
  await page.getByLabel("Start (IST)").fill(istInput(start));
  await page.getByLabel("End (IST)").fill(istInput(new Date(start.getTime() + 3 * 3600_000)));
  await page.getByRole("button", { name: /Next: Vehicle/ }).click();
  await page.getByRole("button", { name: /Next: Extras/ }).click();
  await page.getByLabel("Estimated km", { exact: true }).fill("60");
  await page.getByRole("button", { name: "Search vehicles" }).click();
  await expect(page.getByRole("heading", { name: "Available vehicles" })).toBeVisible();

  // 3. book the first result with the demo payment
  await page.getByRole("button", { name: "Book", exact: true }).first().click();
  await expect(page.getByRole("heading", { name: "Confirm your booking" })).toBeVisible();
  await page.getByLabel("Name on card").fill("E2E Tester");
  await page.getByLabel(/Card number/).fill("4242424242424242");
  await page.getByRole("button", { name: /and book/ }).click();
  await expect(page).toHaveURL(/\/bookings/);
  const card = page.locator("li", { hasText: "Reserved" }).first();
  const bookingId = ((await card.textContent()) ?? "").match(/#(\d+)/)![1];

  // 4. branch staff hand the car over and take it back
  await page.getByRole("button", { name: "Log out" }).click();
  await staffLogin(page);
  const row = page.locator("tr", { hasText: bookingId }).first();
  await row.getByRole("button", { name: "Start trip" }).click();
  await page.getByRole("button", { name: "Hand over vehicle" }).click();
  await expect(row.getByRole("button", { name: "Complete trip" })).toBeVisible();
  await row.getByRole("button", { name: "Complete trip" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText(/Final price/)).toBeVisible();
  await dialog.getByRole("button", { name: "Complete trip" }).click();
  await expect(page.locator("tr", { hasText: bookingId }).first().getByText("Completed")).toBeVisible();

  // 5. the customer rates the trip
  await page.getByRole("button", { name: "Log out" }).click();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("link", { name: "My bookings" })).toBeVisible();
  await page.goto("/bookings");
  await page.getByRole("tab", { name: /Past/ }).click();
  await page.getByRole("link", { name: "Rate this trip" }).first().click();
  await page.getByRole("group", { name: "The vehicle" }).getByLabel("4 stars").check({ force: true });
  await page.getByRole("group", { name: "Value for money" }).getByLabel("5 stars").check({ force: true });
  await page.getByLabel("Comment (optional)").fill("Smooth pickup and a clean car.");
  await page.getByRole("button", { name: "Submit rating" }).click();
  await expect(page).toHaveURL(/\/bookings/);
  await page.getByRole("tab", { name: /Past/ }).click();
  await expect(page.getByText("Rated ✓").first()).toBeVisible();
});

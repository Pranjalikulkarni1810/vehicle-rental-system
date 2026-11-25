// Takes the "Design of forms, Security and Validation" screenshots from the running app.
//   node e2e/validation-screenshots.mjs <output folder> [web url] [api url] [sql page url]
// Needs the web app and the API running (make dev). Nothing is saved in the database: every form below
// is refused, either by the browser rules (zod) or by the server.
import { chromium } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { join } from "node:path";

const OUT = process.argv[2] ?? "screenshots";
const WEB = process.argv[3] ?? "http://localhost:5173";
const API = process.argv[4] ?? "http://localhost:8000";
const SQL_PAGE = process.argv[5];
mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch();
const newPage = async (w = 1280, h = 900) => {
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 2 });
  return ctx.newPage();
};
const shot = async (page, name, locator) => {
  const file = join(OUT, name);
  if (locator) await locator.screenshot({ path: file });
  else await page.screenshot({ path: file });
  console.log("saved", file);
};
const rand = String(Date.now()).slice(-7);

// 1. Registration form: browser-side rules (zod) for every field
{
  const page = await newPage();
  await page.goto(`${WEB}/register`);
  await page.getByLabel("Full name").fill("P");
  await page.getByLabel("Mobile number").fill("12345");
  await page.getByLabel("Email").fill("pranjali@mail");
  await page.getByLabel("Password").fill("abcdefg");
  await page.getByLabel("Driving licence number").fill("123");
  await page.getByLabel("Licence valid until").fill("2024-03-31");
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByText("Enter a 10-digit mobile number").waitFor();
  await shot(page, "01_register_field_validation.png", page.locator("main > div"));
  await page.context().close();
}

// 2. Registration form: the server refuses an email that is already registered (409 EMAIL_TAKEN)
{
  const page = await newPage();
  await page.goto(`${WEB}/register`);
  await page.getByLabel("Full name").fill("Pranjali Test");
  await page.getByLabel("Mobile number").fill(`98${rand}0`.slice(0, 10));
  await page.getByLabel("Email").fill("demo@rental.test");
  await page.getByLabel("Password").fill("Secure@2026");
  await page.getByLabel("Driving licence number").fill(`KA05${rand}12`);
  await page.getByLabel("Licence valid until").fill("2035-06-30");
  await page.getByRole("button", { name: "Create account" }).click();
  await page.locator("form [role=alert]", { hasText: "already registered" }).waitFor();
  await page.getByRole("button", { name: "Create account" }).waitFor();
  await shot(page, "02_register_duplicate_email_server.png", page.locator("main > div"));
  await page.context().close();
}

// 3. Login: wrong password (401 BAD_CREDENTIALS; the message does not say which part was wrong)
{
  const page = await newPage();
  await page.goto(`${WEB}/login`);
  await page.getByLabel("Email").fill("demo@rental.test");
  await page.getByLabel("Password").fill("Guess@1234");
  await page.getByRole("button", { name: "Log in" }).click();
  await page.locator("form [role=alert]", { hasText: "Wrong email or password" }).waitFor();
  await page.getByRole("button", { name: "Log in" }).waitFor();
  await shot(page, "03_login_wrong_password.png", page.locator("main > div"));
  await page.context().close();
}

// 4. Search form: required branch, end before start, distance not positive
{
  const page = await newPage(1280, 1000);
  await page.goto(`${WEB}/`);
  await page.getByLabel("Start (IST)").fill("2026-12-05T10:00");
  await page.getByLabel("End (IST)").fill("2026-12-04T18:00");
  await page.getByLabel("Estimated km").fill("0");
  await page.getByRole("button", { name: "Search vehicles" }).click();
  await page.getByText("End must be after start").waitFor();
  await shot(page, "04_search_form_validation.png", page.getByRole("form", { name: "Vehicle search" }));
  await page.context().close();
}

// 5. Role-based access: branch staff only get their own console; admin pages redirect them away
{
  const page = await newPage();
  await page.goto(`${WEB}/admin/login`);
  await page.getByLabel("Username").fill("staff_bengaluru");
  await page.getByLabel("Password").fill("Staff@1234");
  await page.getByRole("button", { name: "Log in" }).click();
  await page.getByRole("heading", { name: "Bookings & trips" }).waitFor();
  await page.goto(`${WEB}/admin/fleet`); // admin-only page
  await page.getByRole("heading", { name: "Bookings & trips" }).waitFor();
  await page.waitForTimeout(800);
  await shot(page, "05_staff_role_restricted.png");
  await page.context().close();
}

// 6. The API refuses admin data without a login token (401 NOT_AUTHENTICATED)
{
  const page = await newPage(820, 230);
  await page.goto(`${API}/api/admin/vehicles`);
  const pretty = page.getByRole("checkbox"); // Chrome's JSON viewer
  if (await pretty.count()) await pretty.first().check();
  await shot(page, "06_api_requires_login.png");
  await page.context().close();
}

// 7. Database-level validation (MySQL console transcript page made from real mysql output)
if (SQL_PAGE) {
  const page = await newPage(1200, 700);
  await page.goto(SQL_PAGE);
  await shot(page, "07_database_constraints_triggers.png", page.locator("body"));
  await page.context().close();
}

await browser.close();

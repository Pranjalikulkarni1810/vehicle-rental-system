import { localInputToUtc } from "./format";
import type { ZodTypeAny } from "zod";
import cases from "../../../shared/validation-cases.json";
import {
  branchSchema, contactRule, emailRule, licenceRule, phoneRule, profileSchema, registerSchema, searchSchema, suggestKm,
} from "./validation";

const nextYear = `${new Date().getFullYear() + 1}-06-30`;
const good = { name: "Asha Rao", phone: "9876543210", email: "asha@example.in", password: "Secret123",
  licence_no: "ka01 2020 0012345", licence_expiry: nextYear };

describe("register form rules (same as the backend)", () => {
  it("accepts a valid form and normalises the licence number", () => {
    const r = registerSchema.safeParse(good);
    expect(r.success).toBe(true);
    if (r.success) expect(r.data.licence_no).toBe("KA0120200012345");
  });

  it.each([
    ["password", "allletters", "Needs at least one digit"],
    ["password", "12345678", "Needs at least one letter"],
    ["password", "a1", "At least 8 characters"],
    ["phone", "12345", "10-digit"],
    ["phone", "5876543210", "10-digit"],
    ["email", "nope", "valid email"],
    ["licence_expiry", "2020-01-01", "must not be expired"],
  ])("rejects bad %s %s", (field, value, message) => {
    const r = registerSchema.safeParse({ ...good, [field]: value });
    expect(r.success).toBe(false);
    if (!r.success) expect(r.error.issues.map((i) => i.message).join(" ")).toContain(message);
  });
});

describe("search form rules", () => {
  const base = { min_seats: 1, pickup_branch_id: 1, drop_branch_id: 1, start: "2030-01-01T10:00",
    end: "2030-01-02T10:00", est_km: 100, driver_requested: false, max_price: 50000 };

  it("accepts 'Any' vehicle type (null from an unchecked radio group)", () => {
    expect(searchSchema.safeParse({ ...base, vehicle_type: null }).success).toBe(true);
    expect(searchSchema.safeParse({ ...base, vehicle_type: undefined }).success).toBe(true);
  });

  it("needs end after start", () => {
    expect(searchSchema.safeParse(base).success).toBe(true);
    expect(searchSchema.safeParse({ ...base, end: "2030-01-01T09:00" }).success).toBe(false);
  });

  it("does not allow a driver with a two-wheeler", () => {
    expect(searchSchema.safeParse({ ...base, vehicle_type: "Two-Wheeler", driver_requested: true }).success).toBe(false);
    expect(searchSchema.safeParse({ ...base, vehicle_type: "SUV", driver_requested: true }).success).toBe(true);
  });

  it("suggests km from the number of days", () => {
    expect(suggestKm("2030-01-01T10:00", "2030-01-03T10:00", false)).toBe(200);
    expect(suggestKm("2030-01-01T10:00", "2030-01-01T15:00", true)).toBe(70);
  });

  it("converts Bengaluru local time to UTC", () => {
    expect(localInputToUtc("2030-01-01T10:00")).toBe("2030-01-01T04:30:00.000Z");
  });
});

// The same cases are run against pydantic in backend/tests/unit/test_validation_parity.py.
describe("zod rules give the same answers as the server (shared/validation-cases.json)", () => {
  const rules: Record<string, ZodTypeAny> = { email: emailRule, phone: phoneRule, licence: licenceRule, contact: contactRule };
  const table = cases as unknown as Record<string, { valid: [string, string][]; invalid: string[] }>;
  for (const [name, rule] of Object.entries(rules)) {
    it.each(table[name].valid)(`${name}: accepts %j as %j`, (raw, expected) => {
      const r = rule.safeParse(raw);
      expect(r.success).toBe(true);
      if (r.success) expect(r.data).toBe(expected);
    });
    it.each(table[name].invalid.map((v) => [v]))(`${name}: refuses %j`, (raw) => {
      expect(rule.safeParse(raw).success).toBe(false);
    });
  }
});

describe("profile form (PATCH /api/auth/me)", () => {
  it("accepts and normalises name, phone and email", () => {
    const r = profileSchema.safeParse({ name: "  Asha   Rao ", phone: "98765 43210", email: " Asha@Example.IN" });
    expect(r.success).toBe(true);
    if (r.success) expect(r.data).toEqual({ name: "Asha Rao", phone: "9876543210", email: "asha@example.in" });
  });
  it("rejects a one-letter name and an imported +91 phone", () => {
    expect(profileSchema.safeParse({ name: "A", phone: "9876543210", email: "a@b.in" }).success).toBe(false);
    expect(profileSchema.safeParse({ name: "Asha", phone: "+919876543210", email: "a@b.in" }).success).toBe(false);
  });
});

describe("branch form", () => {
  const good = { branch_name: "Goa Central Branch", city: "Panaji", address: "5 MG Road", contact_no: "+91-7000000021",
    latitude: "15.49", longitude: "73.83", capacity_twowheeler: 12, capacity_fourwheeler: 30, capacity_driver: 15 };
  it("accepts a valid branch and turns the coordinates into numbers", () => {
    const r = branchSchema.safeParse(good);
    expect(r.success).toBe(true);
    if (r.success) expect([r.data.latitude, r.data.longitude]).toEqual([15.49, 73.83]);
  });
  it.each([
    ["latitude", "", "Required"],
    ["latitude", "95", "Between -90 and 90"],
    ["longitude", "-181", "Between -180 and 180"],
    ["contact_no", "abc", "Digits and dashes"],
    ["branch_name", "X", "At least 3 characters"],
  ])("rejects bad %s %j", (field, value, message) => {
    const r = branchSchema.safeParse({ ...good, [field]: value });
    expect(r.success).toBe(false);
    if (!r.success) expect(r.error.issues.map((i) => i.message).join(" ")).toContain(message);
  });
});

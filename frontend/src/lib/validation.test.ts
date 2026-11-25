import { localInputToUtc } from "./format";
import { registerSchema, searchSchema, suggestKm } from "./validation";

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

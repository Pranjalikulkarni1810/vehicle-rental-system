// Form rules - the SAME rules as the backend (app/schemas/api.py), so mistakes are caught early.
import { z } from "zod";

export const phoneRule = z
  .string()
  .transform((s) => s.trim().replace(/ /g, ""))
  .pipe(z.string().regex(/^[6-9]\d{9}$/, "Enter a 10-digit mobile number starting with 6-9"));

/** Exactly the server rule (app/schemas/api.py `_email`): trim, lower-case, at most 120, same pattern. */
export const EMAIL_PATTERN = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
export const emailRule = z
  .string()
  .transform((s) => s.trim().toLowerCase())
  .pipe(z.string().max(120, "Enter a valid email address").regex(EMAIL_PATTERN, "Enter a valid email address"));

/** Branch contact number (server `_contact`), e.g. +91-7000000001. */
export const contactRule = z
  .string()
  .transform((s) => s.trim().replace(/ /g, ""))
  .pipe(z.string().regex(/^\+?[0-9][0-9-]{5,13}$/, "Digits and dashes, optionally starting with +, 6-14 characters"));

/** Server `_text`: trim and collapse inner spaces. */
const textRule = (min: number, max: number, msg: string) =>
  z.string().transform((s) => s.trim().split(/\s+/).join(" ")).pipe(z.string().min(min, msg).max(max));

export const passwordRule = z
  .string()
  .min(8, "At least 8 characters")
  .max(72, "At most 72 characters")
  .regex(/[A-Za-z]/, "Needs at least one letter")
  .regex(/\d/, "Needs at least one digit");

export const licenceRule = z
  .string()
  .trim()
  .transform((v) => v.toUpperCase().replace(/\s/g, ""))
  .pipe(z.string().regex(/^[A-Z]{2}[0-9A-Z-]{6,16}$/, "Looks wrong, e.g. KA0120200012345"));

export const futureDateRule = z
  .string()
  .min(1, "Required")
  .refine((v) => new Date(v + "T00:00:00") > new Date(), "Licence must not be expired");

export const registerSchema = z.object({
  name: textRule(2, 80, "Enter your full name"),
  phone: phoneRule,
  email: emailRule,
  password: passwordRule,
  licence_no: licenceRule,
  licence_expiry: futureDateRule,
});
export type RegisterForm = z.infer<typeof registerSchema>;

export const loginSchema = z.object({
  email: emailRule,
  password: z.string().min(1, "Required"),
});
export type LoginForm = z.infer<typeof loginSchema>;

/** PATCH /api/auth/me - the licence number is read-only. */
export const profileSchema = z.object({
  name: textRule(2, 80, "Enter your full name"),
  phone: phoneRule,
  email: emailRule,
});
export type ProfileForm = z.input<typeof profileSchema>;

/** A required number in [-limit, limit]; an empty field is an error (plain z.coerce would turn "" into 0). */
const coordinate = (limit: number) =>
  z.union([z.string(), z.number()])
    .refine((v) => String(v).trim() !== "", "Required")
    .pipe(z.coerce.number().min(-limit, `Between -${limit} and ${limit}`).max(limit, `Between -${limit} and ${limit}`));

/** POST /api/admin/branches and PATCH /api/admin/branches/{id} (server BranchCreateIn / BranchPatchIn). */
export const branchSchema = z.object({
  branch_name: textRule(3, 60, "At least 3 characters"),
  city: textRule(2, 40, "Enter the city"),
  address: textRule(3, 200, "Enter the street address (the city goes in City)"),
  contact_no: contactRule,
  latitude: coordinate(90),
  longitude: coordinate(180),
  capacity_twowheeler: z.coerce.number().int().min(0),
  capacity_fourwheeler: z.coerce.number().int().min(0),
  capacity_driver: z.coerce.number().int().min(0),
});
export type BranchForm = z.input<typeof branchSchema>;

export const adminLoginSchema = z.object({
  username: z.string().trim().min(3, "Enter your staff username").max(40),
  password: z.string().min(1, "Required"),
});
export type AdminLoginForm = z.infer<typeof adminLoginSchema>;

/** Search rules. Vehicle types come from the API, so the two-wheeler types are passed in. */
export const searchSchemaFor = (twoWheelerTypes: ReadonlySet<string>) => z
  .object({
    // "Any" = no radio checked; react-hook-form then gives null, so allow null as well as undefined.
    vehicle_type: z.string().nullish(),
    min_seats: z.coerce.number().int().min(1).max(12),
    pickup_branch_id: z.coerce.number().int().positive("Choose a pickup branch"),
    drop_branch_id: z.coerce.number().int().positive("Choose a drop branch"),
    start: z.string().min(1, "Choose a start time"),
    end: z.string().min(1, "Choose an end time"),
    est_km: z.coerce.number().positive("Must be more than 0").max(10000),
    driver_requested: z.boolean(),
    max_price: z.coerce.number().min(0),
  })
  .refine((v) => new Date(v.end) > new Date(v.start), { message: "End must be after start", path: ["end"] })
  .refine((v) => !(v.driver_requested && v.vehicle_type && twoWheelerTypes.has(v.vehicle_type)), {
    message: "Drivers are only offered with four-wheelers",
    path: ["driver_requested"],
  });
export const searchSchema = searchSchemaFor(new Set(["Two-Wheeler"]));
export type SearchForm = z.infer<typeof searchSchema>;

/** Rough km suggestion: 100 km per day for cars, 70 for two-wheelers. */
export function suggestKm(startLocal: string, endLocal: string, twoWheeler: boolean): number {
  const ms = new Date(endLocal).getTime() - new Date(startLocal).getTime();
  const days = Math.max(1, Math.ceil(ms / 86_400_000));
  return days * (twoWheeler ? 70 : 100);
}

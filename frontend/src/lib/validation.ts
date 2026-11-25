// Form rules - the SAME rules as the backend (app/schemas/api.py), so mistakes are caught early.
import { z } from "zod";

export const phoneRule = z
  .string()
  .trim()
  .regex(/^[6-9]\d{9}$/, "Enter a 10-digit mobile number starting with 6-9");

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
  name: z.string().trim().min(2, "Enter your full name").max(80),
  phone: phoneRule,
  email: z.string().trim().email("Enter a valid email"),
  password: passwordRule,
  licence_no: licenceRule,
  licence_expiry: futureDateRule,
});
export type RegisterForm = z.infer<typeof registerSchema>;

export const loginSchema = z.object({
  email: z.string().trim().email("Enter a valid email"),
  password: z.string().min(1, "Required"),
});
export type LoginForm = z.infer<typeof loginSchema>;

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

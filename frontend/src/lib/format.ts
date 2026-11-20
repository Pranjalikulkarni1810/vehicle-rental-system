// Formatting helpers. The API speaks UTC; people in Bengaluru read Asia/Kolkata time.
import { formatInTimeZone, fromZonedTime } from "date-fns-tz";

export const TZ = "Asia/Kolkata";

const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const inr2 = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });

export function rupees(value: number | null | undefined, decimals = false): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "-";
  return (decimals ? inr2 : inr).format(value);
}

export function compactRupees(value: number): string {
  if (Math.abs(value) >= 1e7) return `₹${(value / 1e7).toFixed(2)} Cr`;
  if (Math.abs(value) >= 1e5) return `₹${(value / 1e5).toFixed(1)} L`;
  return rupees(value);
}

/** "2026-11-21T04:30:00Z" -> "21 Nov 2026, 10:00" (Bengaluru time). */
export function istDateTime(iso: string | null | undefined): string {
  if (!iso) return "-";
  return formatInTimeZone(new Date(iso), TZ, "d MMM yyyy, HH:mm");
}

export function istDate(iso: string | null | undefined): string {
  if (!iso) return "-";
  return formatInTimeZone(new Date(iso.length === 10 ? iso + "T00:00:00Z" : iso), TZ, "d MMM yyyy");
}

/** Value of an <input type="datetime-local"> (Bengaluru time) -> ISO UTC string for the API. */
export function localInputToUtc(value: string): string {
  return fromZonedTime(value, TZ).toISOString();
}

/** Date -> "yyyy-MM-ddTHH:mm" in Bengaluru time, for <input type="datetime-local">. */
export function toLocalInput(date: Date): string {
  return formatInTimeZone(date, TZ, "yyyy-MM-dd'T'HH:mm");
}

export function pct(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined) return "-";
  return `${(value * 100).toFixed(digits)}%`;
}

export function maskCard(value: string): string {
  return value.replace(/\D/g, "").slice(0, 16).replace(/(\d{4})(?=\d)/g, "$1 ");
}

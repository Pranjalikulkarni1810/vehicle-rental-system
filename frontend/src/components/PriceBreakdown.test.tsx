import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { breakdownLines, PriceBreakdown, WhyThisPrice } from "./PriceBreakdown";

// The hand-calculated example from backend/tests/unit/test_pricing.py
const breakdown = {
  days: 2, billed_km: 160, per_km_price: 11, base: 1760, duration_factor: 0.97, condition_factor: 1, age_factor: 1,
  rating_factor: 1, oneway_factor: 1, demand_multiplier: 1.15, loyalty_rate: 0.03, loyalty_discount: 58.9,
  driver_charge: 0, floor_applied: false, price_floor: 1036.36, final_price: 1910,
};

describe("PriceBreakdown", () => {
  it("lists base, duration, demand, loyalty and total", () => {
    const lines = breakdownLines(breakdown);
    const labels = lines.map((l) => l.label);
    expect(labels[0]).toContain("160 km");
    expect(labels).toContain("Duration (2 days)");
    expect(labels).toContain("Returning customer (3%)");
    expect(lines.find((l) => l.label === "Demand on that date")?.value).toBe("×1.15 (+15%)");
    expect(lines.at(-1)?.value).toMatch(/1,910/);
    // unchanged factors are not shown, to keep the list short
    expect(labels).not.toContain("Vehicle condition");
    expect(labels).not.toContain("Driver");
  });

  it("shows the explanation sentence and the floor line when it applies", () => {
    render(<PriceBreakdown breakdown={{ ...breakdown, floor_applied: true }} explanation="Price is 15% higher because Airport is busy." />);
    expect(screen.getByText(/Airport is busy/)).toBeInTheDocument();
    expect(screen.getByText(/Minimum price to cover our costs applied/)).toBeInTheDocument();
  });

  it("opens and closes the 'Why this price?' popover", async () => {
    render(<WhyThisPrice breakdown={breakdown} explanation="Because." />);
    const button = screen.getByRole("button", { name: /why this price/i });
    expect(button).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(button);
    expect(screen.getByText("Because.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByText("Because.")).not.toBeInTheDocument();
  });
});

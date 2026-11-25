/** @type {import('tailwindcss').Config} */
// ROVE design system (from the team's Stitch design): warm ivory canvas, deep forest green actions,
// charcoal text, terracotta and sand accents. The pages use Tailwind's standard colour names
// (indigo = brand, slate = neutrals, emerald/amber/rose = status), so remapping those scales here
// re-themes every page from one place.
const forest = {
  50: "#EEF5F1", 100: "#CFFAEB", 200: "#A9D5C4", 300: "#7FB3A0", 400: "#4F8A75",
  500: "#2C6352", 600: "#173F35", 700: "#12332B", 800: "#0E2821", 900: "#0A1D18", 950: "#051210",
};
const warm = {
  50: "#FAF7F1", 100: "#F5F0E6", 200: "#E2DACB", 300: "#C9C1B1", 400: "#9A968C",
  500: "#717975", 600: "#5A615E", 700: "#414845", 800: "#2F3533", 900: "#252B2A", 950: "#161A19",
};
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        indigo: forest,
        slate: warm,
        emerald: { 50: "#EAF6F0", 100: "#CFFAEB", 500: "#3E7A64", 600: "#274E43", 700: "#274E43", 800: "#1D3D34" },
        amber: { 50: "#FFF7E8", 100: "#FFEFCF", 400: "#C9A15A", 500: "#B9A77D", 700: "#8F4C2E", 800: "#6E3A22" },
        rose: { 50: "#FFF1EE", 100: "#FFDAD6", 500: "#BA1A1A", 600: "#BA1A1A", 700: "#93000A", 800: "#410002" },
        ivory: "#F5F0E6",
        paper: "#FFFEFB",
        terracotta: "#C47755",
        sand: "#B9A77D",
      },
      fontFamily: {
        sans: ['"Commissioner"', "system-ui", "sans-serif"],
        headline: ['"Crimson Pro"', "Georgia", "serif"],
        mono: ['"Spline Sans Mono"', "ui-monospace", "monospace"],
      },
      borderRadius: { lg: "8px", xl: "12px", "2xl": "16px" },
    },
  },
  plugins: [],
};

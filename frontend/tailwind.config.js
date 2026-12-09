/** @type {import('tailwindcss').Config} */
// ROVE design system, "dusk drive": a night-road violet for actions and dark panels, marigold (headlights,
// Indian number plates) and coral (tail-lights) as accents, on a cool violet-white canvas.
// The pages use Tailwind's standard colour names (indigo = brand, slate = neutrals, emerald/amber/rose =
// status), so remapping those scales here re-themes every page from one place.
const dusk = {
  50: "#F5F2FC", 100: "#EAE3F8", 200: "#D3C6F0", 300: "#B39DE3", 400: "#8C6CD0", 500: "#6A47B8",
  600: "#432882", 700: "#351F69", 800: "#281751", 900: "#1C103A", 950: "#120A26",
};
const graphite = {
  50: "#FAF9FC", 100: "#F2F0F7", 200: "#E4E0EC", 300: "#CCC6D8", 400: "#9F98AF", 500: "#736C82",
  600: "#5A5368", 700: "#433D50", 800: "#2E2938", 900: "#1E1A26", 950: "#121017",
};
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        indigo: dusk,
        slate: graphite,
        // success is a sea teal, not a "green company" green
        emerald: { 50: "#E7F8F6", 100: "#CCF0EB", 500: "#14A08A", 600: "#0E8774", 700: "#0B6E5F", 800: "#095A4E" },
        amber: { 50: "#FFF7E5", 100: "#FFEBBF", 400: "#FFB31F", 500: "#F59E0B", 700: "#B45309", 800: "#8A3F06" },
        rose: { 50: "#FFF1F0", 100: "#FFDCD8", 500: "#E5383B", 600: "#D62828", 700: "#A4161A", 800: "#5C0A0D" },
        ivory: "#F4F1F9",
        paper: "#FFFFFF",
        marigold: "#FFB31F",
        coral: "#FF5A3C",
        // old accent names kept so nothing breaks
        terracotta: "#FF5A3C",
        sand: "#FFB31F",
      },
      fontFamily: {
        sans: ['"Manrope"', "system-ui", "sans-serif"],
        headline: ['"Bricolage Grotesque"', '"Manrope"', "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "monospace"],
      },
      borderRadius: { lg: "10px", xl: "16px", "2xl": "22px", "3xl": "30px" },
      keyframes: {
        drive: { "0%": { transform: "translateX(-140px)" }, "100%": { transform: "translateX(calc(100vw + 40px))" } },
        cross: { "0%": { left: "-35%" }, "100%": { left: "110%" } },
        lane: { "0%": { backgroundPosition: "0 0" }, "100%": { backgroundPosition: "-64px 0" } },
        bob: { "0%,100%": { transform: "translateY(0)" }, "50%": { transform: "translateY(-1.5px)" } },
        spin: { to: { transform: "rotate(360deg)" } },
        rise: { "0%": { opacity: "0", transform: "translateY(14px)" }, "100%": { opacity: "1", transform: "none" } },
        pop: { "0%": { transform: "scale(.85)", opacity: "0" }, "60%": { transform: "scale(1.06)" }, "100%": { transform: "scale(1)", opacity: "1" } },
        ping2: { "0%": { transform: "scale(1)", opacity: ".6" }, "100%": { transform: "scale(2.6)", opacity: "0" } },
        dash: { to: { strokeDashoffset: "-24" } },
        glow: { "0%,100%": { opacity: ".55" }, "50%": { opacity: "1" } },
        twinkle: { "0%,100%": { opacity: ".2" }, "50%": { opacity: "1" } },
      },
      animation: {
        drive: "drive 9s linear infinite",
        "drive-slow": "drive 16s linear infinite",
        cross: "cross 5s linear infinite",
        lane: "lane .6s linear infinite",
        bob: "bob .5s ease-in-out infinite",
        wheel: "spin .5s linear infinite",
        rise: "rise .5s cubic-bezier(.2,.8,.2,1) both",
        pop: "pop .35s cubic-bezier(.2,.8,.2,1) both",
        ping2: "ping2 1.6s cubic-bezier(0,0,.2,1) infinite",
        dash: "dash 1s linear infinite",
        glow: "glow 2.4s ease-in-out infinite",
        twinkle: "twinkle 3s ease-in-out infinite",
      },
    },
  },
  plugins: [],
};

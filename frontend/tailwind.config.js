/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        mist: "#EEF1F4", // page background
        ink: "#17212B", // main text
        muted: "#5A6978", // secondary text
        line: "#D6DDE4", // borders and dividers
        brand: { DEFAULT: "#0E6F68", dark: "#0A524D", tint: "#DCEFEC" },
        danger: { DEFAULT: "#B42318", tint: "#FDECEA" },
        warn: { DEFAULT: "#8A4B00", tint: "#FDF1DC" },
      },
      fontFamily: {
        display: ['"Bricolage Grotesque"', "system-ui", "sans-serif"],
        sans: ['"Source Sans 3"', "system-ui", "sans-serif"],
      },
    },
  },
  plugins: [],
};

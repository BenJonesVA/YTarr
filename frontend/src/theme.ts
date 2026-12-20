import { createTheme, type MantineColorsTuple } from "@mantine/core";

// Coral accent: shade 5 (#F2545B) is the brand colour, used for buttons and highlights.
const coral: MantineColorsTuple = [
  "#FFF0F0",
  "#FFDCDD",
  "#FFB3B6",
  "#FF8A8F",
  "#F86A70",
  "#F2545B",
  "#DD4148",
  "#C0343A",
  "#A0282E",
  "#7F1D22",
];

// Mantine reads dark[0] as text, [2] dimmed text, [4] borders, [6] cards and inputs, [7] the page.
const dark: MantineColorsTuple = [
  "#E6E8EC",
  "#C9CDD4",
  "#9CA3AF",
  "#8B919C",
  "#2A2E37",
  "#23262E",
  "#15171C",
  "#0B0C0F",
  "#08090B",
  "#050506",
];

export const surfaces = {
  page: "#0B0C0F",
  sidebar: "#111318",
  card: "#15171C",
  raised: "#1A1D23",
  chip: "#1D2027",
  border: "#23262E",
};

export const theme = createTheme({
  primaryColor: "coral",
  primaryShade: { light: 6, dark: 5 },
  colors: { coral, dark },
  defaultRadius: "md",
  radius: { xs: "4px", sm: "6px", md: "10px", lg: "14px", xl: "20px" },
  fontFamily: "'Inter Variable', Inter, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif",
  headings: {
    fontWeight: "700",
    sizes: {
      h1: { fontSize: "30px", lineHeight: "1.2", fontWeight: "800" },
      h2: { fontSize: "26px", lineHeight: "1.25", fontWeight: "800" },
      h3: { fontSize: "20px", lineHeight: "1.3" },
      h4: { fontSize: "18px", lineHeight: "1.35" },
    },
  },
  components: {
    Card: { defaultProps: { radius: "lg", withBorder: true } },
    Paper: { defaultProps: { radius: "lg" } },
    Badge: { defaultProps: { radius: "sm" } },
    Title: { styles: { root: { letterSpacing: "-0.015em" } } },
  },
});

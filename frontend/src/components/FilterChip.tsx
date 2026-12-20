import { UnstyledButton } from "@mantine/core";
import type { ReactNode } from "react";
import { surfaces } from "../theme";

/** The pill used for filters on the Overview and Channels pages. */
export const chipStyle = (active = false) => ({
  flex: "none",
  display: "flex",
  alignItems: "center",
  gap: 8,
  borderRadius: 10,
  whiteSpace: "nowrap" as const,
  background: active ? "#E6E8EC" : surfaces.chip,
  color: active ? "#0B0C0F" : "#D3D7DE",
});

export const chipProps = { h: 36, px: 14, fw: 600, fz: 14 } as const;

export function FilterChip({
  active = false,
  count,
  onClick,
  children,
}: Readonly<{ active?: boolean; count?: number; onClick: () => void; children: ReactNode }>) {
  return (
    <UnstyledButton
      {...chipProps}
      style={chipStyle(active)}
      onClick={onClick}
      aria-pressed={active}
    >
      {children}
      {count !== undefined && <span style={{ opacity: 0.6, fontWeight: 500 }}>{count}</span>}
    </UnstyledButton>
  );
}

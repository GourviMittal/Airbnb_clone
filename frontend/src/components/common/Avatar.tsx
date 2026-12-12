import type { User } from "@/lib/types";

export interface AvatarTone {
  bg: string;
  fg: string;
  border: string;
}

const AVATAR_PALETTE: readonly AvatarTone[] = [
  { bg: "#FFE4E6", fg: "#9F1239", border: "rgba(159, 18, 57, 0.16)" },  // Coral Rose
  { bg: "#FFEDD5", fg: "#9A3412", border: "rgba(154, 52, 18, 0.16)" },  // Apricot
  { bg: "#FEF3C7", fg: "#92400E", border: "rgba(146, 64, 14, 0.16)" },  // Warm Amber
  { bg: "#ECFCCB", fg: "#3F6212", border: "rgba(63, 98, 18, 0.16)" },   // Sage Olive
  { bg: "#DCFCE7", fg: "#166534", border: "rgba(22, 101, 52, 0.16)" },  // Soft Green
  { bg: "#D1FAE5", fg: "#065F46", border: "rgba(6, 95, 70, 0.16)" },    // Mint
  { bg: "#CCFBF1", fg: "#115E59", border: "rgba(17, 94, 89, 0.16)" },   // Seafoam Teal
  { bg: "#CFFAFE", fg: "#155E75", border: "rgba(21, 94, 117, 0.16)" },  // Cyan Mist
  { bg: "#E0F2FE", fg: "#075985", border: "rgba(7, 89, 133, 0.16)" },   // Sky Blue
  { bg: "#DBEAFE", fg: "#1E40AF", border: "rgba(30, 64, 175, 0.16)" },  // Periwinkle
  { bg: "#E0E7FF", fg: "#3730A3", border: "rgba(55, 48, 163, 0.16)" },  // Indigo
  { bg: "#EDE9FE", fg: "#5B21B6", border: "rgba(91, 33, 182, 0.16)" },  // Soft Violet
  { bg: "#F3E8FF", fg: "#6B21A8", border: "rgba(107, 33, 168, 0.16)" }, // Lavender
  { bg: "#FAE8FF", fg: "#86198F", border: "rgba(134, 25, 143, 0.16)" }, // Plum
  { bg: "#FCE7F3", fg: "#9D174D", border: "rgba(157, 23, 77, 0.16)" },  // Berry Blush
  { bg: "#F1F5F9", fg: "#334155", border: "rgba(51, 65, 85, 0.16)" },   // Cool Slate
];

/** Compute up to two uppercase initials from a user's display name. */
export function getInitials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

/** Deterministic palette tone derived from the user's normalized name. */
export function getAvatarTone(name: string): AvatarTone {
  const normalized = name.trim().toLowerCase();
  let hash = 5381;
  for (let i = 0; i < normalized.length; i++) {
    hash = ((hash * 33) ^ normalized.charCodeAt(i)) >>> 0;
  }
  return AVATAR_PALETTE[hash % AVATAR_PALETTE.length];
}

export interface AvatarProps {
  name?: string;
  user?: Pick<User, "name"> & { avatar_url?: string | null };
  size?: number;
  className?: string;
}

/** Circular initials avatar with deterministic Airbnb-inspired pastel background. */
export function Avatar({ name, user, size = 40, className = "" }: AvatarProps) {
  const displayName = (name ?? user?.name ?? "").trim();
  const initials = getInitials(displayName);
  const tone = getAvatarTone(displayName);
  const fontSize = Math.max(10, Math.round(size * 0.38));

  return (
    <span
      role="img"
      aria-label={displayName || "User avatar"}
      title={displayName || undefined}
      style={{
        width: size,
        height: size,
        minWidth: size,
        minHeight: size,
        fontSize,
        lineHeight: 1,
        backgroundColor: tone.bg,
        color: tone.fg,
        borderColor: tone.border,
      }}
      className={`inline-flex shrink-0 select-none items-center justify-center rounded-full border font-semibold uppercase tracking-tight ${className}`}
    >
      {initials}
    </span>
  );
}

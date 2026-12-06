import { LockIcon } from "./icons";

/**
 * Access-level chip, as in the landing page demo. The tone follows the
 * level's rank (0 = least sensitive); from rank 2 up it carries a lock.
 */
const tones = [
  "text-[#c4c9d1] bg-[rgba(154,164,178,0.14)]",
  "text-[#9fd2ff] bg-[rgba(124,196,255,0.13)]",
  "text-[#d6c0ff] bg-[rgba(199,166,255,0.14)]",
  "text-[#ffc9a3] bg-[rgba(255,170,110,0.14)]",
];

const fallbackTone = "text-[#f0a3a3] bg-[rgba(240,163,163,0.14)]";

export function LevelBadge({ level, name, small }: { level?: number | null; name: string; small?: boolean }) {
  const ranked = typeof level === "number" && level >= 0;
  const tone = ranked ? (tones[level] ?? fallbackTone) : fallbackTone;
  return (
    <span
      className={`inline-flex flex-none items-center gap-1 rounded-full font-medium whitespace-nowrap ${
        small ? "px-1.5 py-px text-[0.7rem]" : "px-2 py-0.5 text-xs"
      } ${tone}`}
    >
      {ranked && level >= 2 ? <LockIcon className="size-3" /> : null}
      {name}
    </span>
  );
}

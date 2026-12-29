export function BrandMark() {
  return (
    <div className="flex items-center gap-2.5">
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-brand-600 text-white shadow-sm">
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          className="h-4.5 w-4.5"
          aria-hidden="true"
        >
          <path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H19a1 1 0 0 1 1 1v18a1 1 0 0 1-1 1H6.5a1 1 0 0 1 0-5H20" />
          <path d="M9 10h6" />
          <path d="M9 7h4" />
        </svg>
      </div>
      <div className="flex flex-col leading-none">
        <span className="text-sm font-bold tracking-tight text-ink">StudyMind AI</span>
        <span className="mt-0.5 text-[11px] font-medium text-ink-muted">
          Grounded Study Studio
        </span>
      </div>
    </div>
  );
}

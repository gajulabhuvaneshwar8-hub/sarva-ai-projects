import { Bookmark, Search } from "lucide-react";
import { useState } from "react";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import { ModuleHeader } from "../components/common/ModuleHeader";
import { EmptyState } from "../components/common/StateViews";

export default function SavedAnswers() {
  useDocumentTitle("Saved Answers");
  const [query, setQuery] = useState("");

  return (
    <div className="space-y-6 pb-8">
      <ModuleHeader
        icon={Bookmark}
        title="Saved Answers"
        teluguTitle="సేవ్ చేసిన సమాధానాలు"
        badge="Phase 5"
        subtitle="Bookmark helpful English and Telugu explanations for fast revision and reference."
      />

      <div className="relative max-w-md">
        <label htmlFor="saved-search" className="visually-hidden">
          Search saved answers
        </label>
        <Search
          className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-secondary"
          aria-hidden="true"
        />
        <input
          id="saved-search"
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search saved answers…"
          className="h-10 w-full rounded-xl border border-surface-border bg-surface-card pl-9 pr-3 text-sm text-ink-primary placeholder:text-ink-secondary"
        />
      </div>

      <EmptyState
        icon={Bookmark}
        title="No saved answers yet"
        badge="Persistence connects in Phase 5"
        description="Once authentication and database persistence are enabled (Phases 3–5), bookmarked AI responses will appear here securely under your account."
      />
    </div>
  );
}

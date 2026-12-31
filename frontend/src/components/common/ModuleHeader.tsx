import type { LucideIcon } from "lucide-react";

interface ModuleHeaderProps {
  icon: LucideIcon;
  title: string;
  subtitle: string;
  teluguTitle?: string;
  badge?: string;
}

export function ModuleHeader({
  icon: Icon,
  title,
  subtitle,
  teluguTitle,
  badge,
}: ModuleHeaderProps) {
  return (
    <header className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
      <div className="flex items-start gap-3.5">
        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand-soft text-brand-primary">
          <Icon className="h-5 w-5" aria-hidden="true" />
        </div>
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-bold tracking-tight text-ink-primary">{title}</h1>
            {badge && (
              <span className="inline-flex items-center rounded-full border border-surface-border bg-surface-subtle px-2.5 py-0.5 text-xs font-medium text-ink-secondary">
                {badge}
              </span>
            )}
          </div>
          {teluguTitle && (
            <p lang="te" className="mt-0.5 text-sm font-medium text-brand-primary">
              {teluguTitle}
            </p>
          )}
          <p className="mt-1 max-w-2xl text-sm text-ink-secondary">{subtitle}</p>
        </div>
      </div>
    </header>
  );
}

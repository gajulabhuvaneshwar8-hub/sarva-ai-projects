import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("Unhandled UI error:", error.message, info.componentStack);
  }

  render(): ReactNode {
    if (this.state.hasError) {
      return (
        <div className="min-h-screen flex items-center justify-center bg-surface-bg p-6">
          <div className="max-w-md w-full rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
            <h1 className="text-lg font-semibold text-ink-primary">Something went wrong</h1>
            <p className="mt-2 text-sm text-ink-secondary">
              An unexpected interface error occurred. Reload the page to continue.
            </p>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="mt-4 rounded-lg bg-brand-primary px-4 py-2 text-sm font-medium text-white hover:bg-brand-hover transition-colors"
            >
              Reload SarvaAI
            </button>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}

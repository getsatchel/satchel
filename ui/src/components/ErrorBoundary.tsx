import { Component, type ErrorInfo, type ReactNode } from "react";

type Props = {
  children: ReactNode;
  /** Changing this key clears a caught error (e.g. on route navigation). */
  resetKey?: string;
  /** True when rendered at the root outside the Shell frame. */
  fullScreen?: boolean;
};

type State = {
  error: Error | null;
};

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("Uncaught UI error:", error, info.componentStack);
  }

  componentDidUpdate(prevProps: Props): void {
    if (this.state.error && prevProps.resetKey !== this.props.resetKey) {
      this.setState({ error: null });
    }
  }

  private reset = () => {
    this.setState({ error: null });
  };

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;

    const card = (
      <div
        role="alert"
        className="card w-full max-w-lg space-y-4 border-bad/30 p-6"
      >
        <div className="space-y-1.5">
          <h1 className="text-base font-semibold tracking-tight text-ink">
            Something went wrong
          </h1>
          <p className="text-sm text-muted">
            This view hit an unexpected error. Your work in Satchel is safe — try rendering the view again or reload the page.
          </p>
        </div>
        {error.message && (
          <pre className="mono max-h-32 overflow-auto rounded-md border border-line bg-bg px-3 py-2 text-xs text-ink-2 whitespace-pre-wrap break-words">
            {error.message}
          </pre>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className="btn btn-primary" onClick={this.reset}>
            Try again
          </button>
          <button type="button" className="btn" onClick={() => location.reload()}>
            Reload page
          </button>
          <a href="/dashboard" className="btn">
            Go to dashboard
          </a>
        </div>
      </div>
    );

    if (this.props.fullScreen) {
      return (
        <div className="grid min-h-dvh place-items-center bg-bg p-6">
          {card}
        </div>
      );
    }

    return (
      <div className="mx-auto flex w-full max-w-[1160px] justify-center px-4 py-12 sm:px-7 md:px-10">
        {card}
      </div>
    );
  }
}

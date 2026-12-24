import { Component, type ReactNode } from "react";

/** A bug in one component must not leave people staring at a blank page. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <main className="grid min-h-dvh place-items-center bg-[#f7f8f3] p-6 text-center">
        <div>
          <h1 className="text-2xl font-bold">Something went wrong</h1>
          <p className="mt-2 text-slate-600">Your data is safe. Reload the page to carry on.</p>
          <button className="mt-4 rounded-xl bg-[#1d5a2b] px-5 py-2.5 font-bold text-white" onClick={() => window.location.reload()}>Reload</button>
        </div>
      </main>
    );
  }
}

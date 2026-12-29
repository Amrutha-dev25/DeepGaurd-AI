import { Component } from 'react';
import type { ErrorInfo, ReactNode } from 'react';

interface ErrorBoundaryProps {
  children: ReactNode;
}

/** Shows a message instead of a blank page when a component crashes. */
export default class ErrorBoundary extends Component<ErrorBoundaryProps, { hasError: boolean }> {
  state = { hasError: false };

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('The page crashed:', error, info.componentStack);
  }

  render() {
    if (!this.state.hasError) return this.props.children;
    return (
      <div role="alert" className="min-h-screen bg-gray-950 text-gray-100 flex flex-col items-center justify-center gap-4 p-6 text-center">
        <h1 className="text-xl font-black text-white">Something went wrong</h1>
        <p className="text-xs text-gray-400">The page could not be displayed. Reload it to continue.</p>
        <button
          onClick={() => window.location.reload()}
          className="px-5 py-2.5 bg-cyan-600 hover:bg-cyan-500 text-white rounded-xl text-xs font-bold uppercase transition duration-200"
        >
          Reload
        </button>
      </div>
    );
  }
}

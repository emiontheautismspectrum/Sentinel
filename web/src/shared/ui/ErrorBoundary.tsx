import { Component, type ErrorInfo, type ReactNode } from 'react';

interface Props { fallback: (reset: () => void, error: Error) => ReactNode; children: ReactNode; onError?: (e: Error) => void }

/** Падение тяжёлого модуля (карта, 3D) не должно ронять всё приложение. */
export class ErrorBoundary extends Component<Props, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  componentDidCatch(error: Error, _info: ErrorInfo) { this.props.onError?.(error); }
  reset = () => this.setState({ error: null });
  render() { return this.state.error ? this.props.fallback(this.reset, this.state.error) : this.props.children; }
}

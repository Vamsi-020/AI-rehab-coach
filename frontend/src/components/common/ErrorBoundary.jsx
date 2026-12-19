import React from 'react';
import { AlertCircleIcon } from './Icons';

/**
 * React Error Boundary preventing unhandled runtime errors in any route or
 * component from collapsing the application into a blank white screen.
 */
class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, errorMessage: '' };
  }

  static getDerivedStateFromError(error) {
    return {
      hasError: true,
      errorMessage: error?.message || 'An unexpected display error occurred.',
    };
  }

  componentDidCatch(error, info) {
    if (typeof console !== 'undefined' && typeof console.error === 'function') {
      console.error('UI ErrorBoundary caught an error:', error, info?.componentStack || '');
    }
  }

  handleRetry = () => {
    this.setState({ hasError: false, errorMessage: '' });
    if (typeof this.props.onRetry === 'function') {
      this.props.onRetry();
    }
  };

  handleFallbackNavigate = () => {
    this.setState({ hasError: false, errorMessage: '' });
    if (typeof this.props.onFallbackNavigate === 'function') {
      this.props.onFallbackNavigate();
    } else if (typeof window !== 'undefined') {
      window.location.hash = 'landing';
      window.location.reload();
    }
  };

  render() {
    if (!this.state.hasError) {
      return this.props.children;
    }

    const {
      title = 'Unable to Display This View',
      fallbackLabel = 'Return to Safe Page',
    } = this.props;

    return (
      <div
        role="alert"
        style={{
          minHeight: '55vh',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          padding: '24px 16px',
        }}
      >
        <div
          style={{
            maxWidth: 520,
            width: '100%',
            background: 'var(--bg-surface, #ffffff)',
            border: '1px solid var(--border-light, #e2e8f0)',
            borderRadius: '14px',
            padding: '28px 24px',
            textAlign: 'center',
            boxShadow: '0 8px 24px rgba(15, 23, 42, 0.08)',
          }}
        >
          <div style={{ display: 'inline-flex', color: '#dc2626', marginBottom: 12 }}>
            <AlertCircleIcon size={36} />
          </div>
          <h2 style={{ margin: '0 0 8px', fontSize: '1.25rem', color: 'var(--text-main, #0f172a)' }}>
            {title}
          </h2>
          <p style={{ margin: '0 0 18px', fontSize: '0.92rem', color: 'var(--text-muted, #475569)', lineHeight: 1.5 }}>
            Something interrupted rendering this screen cleanly. Your clinic records and session history remain safe.
          </p>
          {this.state.errorMessage && (
            <div
              style={{
                marginBottom: 18,
                padding: '8px 12px',
                borderRadius: '8px',
                background: 'var(--bg-subtle, #f8fafc)',
                border: '1px solid var(--border-subtle, #e2e8f0)',
                fontSize: '0.78rem',
                color: '#64748b',
                wordBreak: 'break-word',
              }}
            >
              {this.state.errorMessage}
            </div>
          )}
          <div style={{ display: 'flex', gap: 10, justifyContent: 'center', flexWrap: 'wrap' }}>
            <button
              type="button"
              onClick={this.handleRetry}
              style={{
                padding: '9px 16px',
                borderRadius: '8px',
                border: '1px solid var(--border-light, #cbd5e1)',
                background: 'var(--bg-card, #ffffff)',
                color: 'var(--text-main, #0f172a)',
                fontWeight: 600,
                fontSize: '0.88rem',
                cursor: 'pointer',
              }}
            >
              Try Again
            </button>
            <button
              type="button"
              onClick={this.handleFallbackNavigate}
              style={{
                padding: '9px 16px',
                borderRadius: '8px',
                border: 'none',
                background: 'var(--primary-600, #2563eb)',
                color: '#ffffff',
                fontWeight: 600,
                fontSize: '0.88rem',
                cursor: 'pointer',
              }}
            >
              {fallbackLabel}
            </button>
          </div>
        </div>
      </div>
    );
  }
}

export default ErrorBoundary;

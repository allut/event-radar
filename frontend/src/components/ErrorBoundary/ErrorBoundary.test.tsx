import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ErrorBoundary from './ErrorBoundary';

function BrokenChild(): never {
  throw new Error('Test error from child');
}

// jsdom prints an unhandled window error to its own console, which vitest can't silence.
const markHandled = (event: ErrorEvent) => event.preventDefault();

describe('ErrorBoundary', () => {
  beforeEach(() => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    window.addEventListener('error', markHandled);
  });

  afterEach(() => window.removeEventListener('error', markHandled));

  it('renders children when no error', () => {
    render(
      <ErrorBoundary>
        <div>Safe content</div>
      </ErrorBoundary>,
    );
    expect(screen.getByText('Safe content')).toBeInTheDocument();
  });

  it('shows fallback UI when child throws', () => {
    render(
      <ErrorBoundary>
        <BrokenChild />
      </ErrorBoundary>,
    );
    expect(screen.getByRole('button')).toBeInTheDocument();
  });

  it('reload button calls window.location.reload', async () => {
    const reload = vi.fn();
    vi.stubGlobal('location', { ...window.location, reload });
    render(
      <ErrorBoundary>
        <BrokenChild />
      </ErrorBoundary>,
    );
    await userEvent.click(screen.getByRole('button'));
    expect(reload).toHaveBeenCalled();
    vi.unstubAllGlobals();
  });
});

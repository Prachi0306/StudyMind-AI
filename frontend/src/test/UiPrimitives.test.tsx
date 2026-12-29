import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { FileText } from 'lucide-react';
import { describe, expect, it, vi } from 'vitest';
import { Dialog } from '@/components/ui/Dialog';
import { DropdownMenu } from '@/components/ui/DropdownMenu';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { LoadingState } from '@/components/ui/LoadingState';
import { ToastProvider } from '@/components/ui/Toast';
import { useToast } from '@/components/ui/useToast';

function ToastTester() {
  const { pushToast } = useToast();
  return (
    <button
      type="button"
      onClick={() =>
        pushToast({ title: 'Saved', description: 'Check complete', tone: 'success' })
      }
    >
      Trigger Toast
    </button>
  );
}

describe('Reusable UI primitives', () => {
  it('renders EmptyState with action', () => {
    render(
      <EmptyState
        icon={<FileText />}
        title="Nothing here"
        description="Upload a PDF to begin."
        action={<button type="button">Upload</button>}
      />
    );
    expect(screen.getByText('Nothing here')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Upload' })).toBeInTheDocument();
  });

  it('renders ErrorState and invokes retry callback', async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();

    render(<ErrorState message="Backend offline" onRetry={onRetry} />);
    await user.click(screen.getByRole('button', { name: 'Try again' }));

    expect(screen.getByRole('alert')).toHaveTextContent('Backend offline');
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it('renders LoadingState with cold-start notice when waking up', () => {
    render(<LoadingState label="Loading..." isWakingUp />);
    expect(screen.getByRole('status')).toHaveTextContent('Server is waking up');
  });

  it('closes Dialog on Escape key', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(
      <Dialog open onClose={onClose} title="Test Dialog">
        <p>Dialog content</p>
      </Dialog>
    );

    expect(screen.getByRole('dialog')).toBeInTheDocument();
    await user.keyboard('{Escape}');
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('opens DropdownMenu and handles item selection', async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(
      <DropdownMenu
        label="Menu"
        trigger={({ toggle }) => (
          <button type="button" onClick={toggle}>
            Open Menu
          </button>
        )}
        items={[{ id: 'one', label: 'Action One', onSelect }]}
      />
    );

    await user.click(screen.getByRole('button', { name: 'Open Menu' }));
    await user.click(screen.getByRole('menuitem', { name: 'Action One' }));
    expect(onSelect).toHaveBeenCalledTimes(1);
  });

  it('displays and dismisses Toast notifications', async () => {
    const user = userEvent.setup();
    render(
      <ToastProvider>
        <ToastTester />
      </ToastProvider>
    );

    await user.click(screen.getByRole('button', { name: 'Trigger Toast' }));
    expect(screen.getByRole('status')).toHaveTextContent('Saved');
    await user.click(screen.getByRole('button', { name: 'Dismiss notification' }));
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });
});

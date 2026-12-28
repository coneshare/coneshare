import { render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import { AutomationBuilder } from '../../../components/automations/AutomationBuilder';
import '../../../i18n';

describe('AutomationBuilder', () => {
  const mockDestinations = [
    { id: 'dest-1', name: 'Slack Channel', destination_type: 'slack' },
    { id: 'dest-2', name: 'Webhook Server', destination_type: 'webhook' },
  ];

  it('renders form and disables submit button when required fields are missing', () => {
    render(
      <AutomationBuilder
        destinations={mockDestinations}
        shareLinks={[]}
        datarooms={[]}
        onSubmit={vi.fn()}
      />
    );

    expect(screen.getByLabelText(/Name/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Create Automation/i })).toBeDisabled();
  });

  it('enables submit button when valid and submits payload', () => {
    const handleSubmit = vi.fn();
    render(
      <AutomationBuilder
        destinations={mockDestinations}
        shareLinks={[]}
        datarooms={[]}
        onSubmit={handleSubmit}
      />
    );

    fireEvent.change(screen.getByLabelText(/Name/i), { target: { value: 'My Rule' } });
    fireEvent.click(screen.getByLabelText(/Slack Channel/i));

    const submitBtn = screen.getByRole('button', { name: /Create Automation/i });
    expect(submitBtn).toBeEnabled();

    fireEvent.click(submitBtn);

    expect(handleSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        name: 'My Rule',
        scope_type: 'global',
        destinations: ['dest-1'],
        subscribed_events: ['document_viewed'],
      })
    );
  });

  it('disables inputs and buttons when loading', () => {
    const handleCancel = vi.fn();
    render(
      <AutomationBuilder
        destinations={mockDestinations}
        shareLinks={[]}
        datarooms={[]}
        onSubmit={vi.fn()}
        onCancel={handleCancel}
        loading={true}
      />
    );

    expect(screen.getByLabelText(/Name/i)).toBeDisabled();
    expect(screen.getByLabelText(/Scope/i)).toBeDisabled();
    expect(screen.getByRole('button', { name: /Saving\.\.\./i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /Cancel/i })).toBeDisabled();
  });

  it('disables and unchecks external signature events when scope switches to dataroom', () => {
    render(
      <AutomationBuilder
        destinations={mockDestinations}
        shareLinks={[{ id: 'link-1', name: 'Contract Link' }]}
        datarooms={[{ id: 'room-1', name: 'Deal Room' }]}
        onSubmit={vi.fn()}
      />
    );

    const submittedCb = screen.getByLabelText(/External signature submitted/i);
    const acceptedCb = screen.getByLabelText(/External signature accepted/i);
    expect(submittedCb).toBeEnabled();
    expect(acceptedCb).toBeEnabled();

    fireEvent.click(submittedCb);
    fireEvent.click(acceptedCb);
    expect(submittedCb).toBeChecked();
    expect(acceptedCb).toBeChecked();

    // Switching to share_link keeps external signature events enabled and checked
    fireEvent.change(screen.getByLabelText(/Scope/i), { target: { value: 'share_link' } });
    expect(submittedCb).toBeEnabled();
    expect(acceptedCb).toBeEnabled();
    expect(submittedCb).toBeChecked();
    expect(acceptedCb).toBeChecked();

    // Switching to dataroom unchecks and disables both external signature events
    fireEvent.change(screen.getByLabelText(/Scope/i), { target: { value: 'dataroom' } });
    expect(submittedCb).toBeDisabled();
    expect(acceptedCb).toBeDisabled();
    expect(submittedCb).not.toBeChecked();
    expect(acceptedCb).not.toBeChecked();
  });
});

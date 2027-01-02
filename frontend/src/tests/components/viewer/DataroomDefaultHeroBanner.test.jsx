import { render, screen } from '@testing-library/react';
import { describe, it, expect } from 'vitest';
import { DataroomDefaultHeroBanner } from '../../../components/viewer/DataroomDefaultHeroBanner';
import '../../../i18n';

describe('DataroomDefaultHeroBanner', () => {
  it('renders dataroom title and description without redundant security badges', () => {
    render(
      <DataroomDefaultHeroBanner
        dataroomName="Acme Enterprise Dataroom"
        description="Public materials"
      />
    );

    expect(screen.getByText('Acme Enterprise Dataroom')).toBeInTheDocument();
    expect(screen.getByText('Public materials')).toBeInTheDocument();
    expect(screen.queryByTestId('hero-public-access-badge')).not.toBeInTheDocument();
    expect(screen.queryByTestId('hero-restricted-badge')).not.toBeInTheDocument();
    expect(screen.queryByTestId('hero-watermark-badge')).not.toBeInTheDocument();
    expect(screen.queryByTestId('hero-nda-badge')).not.toBeInTheDocument();
    expect(screen.queryByText(/PUBLIC ACCESS/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/RESTRICTED CONFIDENTIAL/i)).not.toBeInTheDocument();
  });

  it('renders updated timestamp when provided', () => {
    render(
      <DataroomDefaultHeroBanner
        dataroomName="Acme Dataroom"
        updatedAt="2026-10-20T10:00:00Z"
      />
    );

    expect(screen.getByText(/Updated/i)).toBeInTheDocument();
  });
});
